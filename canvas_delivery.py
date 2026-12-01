"""DaVinci delivery package export built on the shot edit list (ticket C2)."""

import csv
import importlib
import os
import re
import shutil
import stat
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

import canvas_shots
from canvas_project import (
    CanvasError,
    Project,
    _open_db,
    open_project,
    resolve_asset,
)

DELIVERY_DIR_NAME = "04_交付"
MANIFEST_FILENAME = "manifest.csv"
CHECKLIST_FILENAME = "交付清单.md"

_EPISODE_RE = re.compile(r"\AEP[0-9]{2,4}\Z")
_REPARSE_FLAG = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\n")
_ILLEGAL_PATH_CHARS = '<>:"|?*'


class DeliveryError(CanvasError):
    """Raised when a delivery package cannot be produced safely and completely."""


def _as_project(project):
    if isinstance(project, Project):
        return project
    return open_project(project)


def _reject_link(path, label):
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise DeliveryError(f"无法检查{label}: {path}") from exc
    reparse = getattr(info, "st_file_attributes", 0) & _REPARSE_FLAG
    if stat.S_ISLNK(info.st_mode) or reparse:
        raise DeliveryError(f"{label}不能是链接或重解析点: {path}")
    return info


def _safe_parts(relative_path):
    if isinstance(relative_path, os.PathLike):
        relative_path = os.fspath(relative_path)
    if not isinstance(relative_path, str):
        raise DeliveryError("相对路径必须是文本")
    if not relative_path or relative_path != relative_path.strip():
        raise DeliveryError("相对路径不能为空或包含首尾空白")
    if "\x00" in relative_path or any(ord(char) < 32 for char in relative_path):
        raise DeliveryError("相对路径包含控制字符")
    if any(char in _ILLEGAL_PATH_CHARS for char in relative_path):
        raise DeliveryError("相对路径包含非法字符")
    if PureWindowsPath(relative_path).drive or PureWindowsPath(relative_path).is_absolute():
        raise DeliveryError("相对路径必须是项目内相对路径")
    pure = PurePosixPath(relative_path.replace("\\", "/"))
    if pure.is_absolute():
        raise DeliveryError("相对路径必须是项目内相对路径")
    parts = pure.parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise DeliveryError("相对路径包含不明确的部分")
    for part in parts:
        if part != part.rstrip(" ."):
            raise DeliveryError("相对路径包含 Windows 不允许的名称")
    if parts[0] == ".canvas":
        raise DeliveryError("相对路径不能指向索引目录")
    return parts


def _reject_source_chain(project, relative_path):
    current = project.root
    for part in _safe_parts(relative_path):
        current = current / part
        if os.path.lexists(current):
            _reject_link(current, "素材路径")


def _shot_details(project, episode_id):
    with _open_db(project) as conn:
        table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'shots'"
        ).fetchone()
        if table is None:
            return {}
        rows = conn.execute(
            "SELECT id, description, planned_duration FROM shots WHERE episode_id = ?",
            (episode_id,),
        ).fetchall()
    return {
        row["id"]: {
            "description": row["description"] or "",
            "planned_duration": row["planned_duration"],
        }
        for row in rows
    }


def _format_seconds(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return format(value, ".15g")
    return str(value)


def _csv_safe(value):
    text = "" if value is None else str(value)
    stripped = text.lstrip(" \t\r\n")
    if stripped[:1] in _FORMULA_STARTS or text[:1] in _FORMULA_STARTS:
        return "'" + text
    return text


def _md_escape(value):
    text = "" if value is None else str(value)
    text = text.replace("\\", "\\\\")
    text = text.replace("|", "\\|")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\n", "<br>")


def _metadata_value(data, names):
    for name in names:
        if isinstance(data, dict):
            value = data.get(name)
        else:
            value = getattr(data, name, None)
        if value not in (None, ""):
            return value
    return None


def _archive_info(project, asset_id):
    if not asset_id:
        return "", None
    try:
        module = importlib.import_module("canvas_archive")
    except Exception:
        return "", None
    getter = getattr(module, "get_archive_metadata", None)
    if not callable(getter):
        return "", None
    try:
        data = getter(project, asset_id)
    except Exception:
        return "", None
    if data is None:
        return "", None
    if isinstance(data, str):
        return data, None
    source_tool = _metadata_value(
        data, ("source_tool", "tool", "tool_name", "source", "source_name", "generator")
    )
    archive_path = _metadata_value(
        data,
        (
            "original_relative_path",
            "original_archive_relative_path",
            "archive_relative_path",
            "original_path",
            "source_relative_path",
            "archive_path",
        ),
    )
    if archive_path is not None:
        try:
            _safe_parts(archive_path)
        except DeliveryError:
            archive_path = None
        else:
            archive_path = str(archive_path)
    return ("" if source_tool is None else str(source_tool)), archive_path


def _shot_token(shot_number, sequence):
    text = str(shot_number or "").strip()
    match = re.fullmatch(r"(\d+)([A-Za-z]*)", text)
    if match is not None:
        return f"{int(match.group(1)):03d}{match.group(2)}"
    if text:
        safe = re.sub(r"[^0-9A-Za-z_-]+", "_", text).strip("_")
        if safe:
            return safe
    return f"{sequence:03d}"


def _order_key(item):
    value = item.get("order")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return 0


def _create_package_dir(delivery_root, episode_id):
    for _attempt in range(20):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        package_dir = delivery_root / f"{episode_id}_交付包_{stamp}"
        try:
            package_dir.mkdir()
        except FileExistsError:
            time.sleep(0.001)
            continue
        except OSError as exc:
            raise DeliveryError(f"无法创建交付包目录: {package_dir}") from exc
        return package_dir
    raise DeliveryError("无法创建唯一的交付包目录")


def _copy_exact(source, destination):
    try:
        with open(source, "rb") as source_file, open(destination, "xb") as target_file:
            expected = os.fstat(source_file.fileno()).st_size
            shutil.copyfileobj(source_file, target_file, length=1024 * 1024)
            target_file.flush()
            try:
                os.fsync(target_file.fileno())
            except OSError:
                pass
            written = os.fstat(target_file.fileno()).st_size
    except OSError as exc:
        raise DeliveryError(f"复制片段失败: {source}") from exc
    if written != expected:
        raise DeliveryError(f"片段复制不完整: {destination}")


def _write_manifest(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            (
                "序号",
                "镜号",
                "描述",
                "计划秒数",
                "片段输出名",
                "来源工具",
                "原始归档相对路径",
            )
        )
        for row in rows:
            writer.writerow(
                (
                    row["sequence"],
                    _csv_safe(row["shot_number"]),
                    _csv_safe(row["description"]),
                    row["planned_seconds"],
                    _csv_safe(row["clip_name"]),
                    _csv_safe(row["source_tool"]),
                    _csv_safe(row["archive_relative_path"]),
                )
            )


def _write_checklist(path, episode_id, packaged_count, missing_count, rows):
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    lines = [
        f"# {episode_id} 交付包",
        "",
        f"- 生成时间：{generated}",
        f"- 已交付片段：{packaged_count}",
        f"- 缺片：{missing_count}",
        "",
        "| 序号 | 镜号 | 描述 | 计划秒数 | 片段输出名 | 来源工具 | 原始归档相对路径 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            "| "
            + " | ".join(
                _md_escape(value)
                for value in (
                    row["sequence"],
                    row["shot_number"],
                    row["description"],
                    row["planned_seconds"],
                    row["clip_name"],
                    row["source_tool"],
                    row["archive_relative_path"],
                )
            )
            + " |"
        )
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def export_davinci(project, episode=None):
    """Build an immutable delivery package and return its location and totals."""
    project = _as_project(project)
    listing = canvas_shots.export_edit_list(project, episode=episode)
    episode_id = listing.get("episode_id")
    if not isinstance(episode_id, str) or _EPISODE_RE.fullmatch(episode_id) is None:
        raise DeliveryError(f"无效的分集 ID: {episode_id}")

    delivery_root = project.root / DELIVERY_DIR_NAME
    if not os.path.lexists(delivery_root):
        raise DeliveryError(f"交付目录不存在: {delivery_root}")
    root_info = _reject_link(delivery_root, "交付目录")
    if not stat.S_ISDIR(root_info.st_mode):
        raise DeliveryError(f"交付路径不是文件夹: {delivery_root}")

    items = sorted(listing.get("shots") or [], key=_order_key)
    details = _shot_details(project, episode_id)
    plans = []
    for sequence, item in enumerate(items, start=1):
        relative_text = item.get("video_relative_path")
        if relative_text is not None:
            _safe_parts(relative_text)
        asset_id = item.get("video_asset_id")
        available = bool(item.get("available")) and not bool(item.get("missing"))
        detail = details.get(item.get("shot_id"), {})
        description = detail.get("description") or item.get("title") or ""
        planned_seconds = _format_seconds(detail.get("planned_duration"))
        source_tool, archive_path = _archive_info(project, asset_id)
        source = None
        clip_name = None
        suffix = ""
        if available:
            if not asset_id:
                raise DeliveryError("可用镜头缺少视频素材 ID")
            if relative_text is not None:
                _reject_source_chain(project, relative_text)
            try:
                source = resolve_asset(project, asset_id)
                source_relative = source.relative_to(project.root).as_posix()
            except Exception as exc:
                raise DeliveryError(f"无法解析视频素材: {asset_id}") from exc
            _safe_parts(source_relative)
            suffix = Path(source_relative).suffix
            if not suffix:
                raise DeliveryError(f"视频素材缺少扩展名: {source_relative}")
            token = _shot_token(item.get("shot_number"), sequence)
            clip_name = f"{sequence:03d}_{episode_id}_{token}{suffix}"
            if archive_path is None:
                archive_path = source_relative
        else:
            clip_name = "[缺片]"
            if archive_path is None:
                archive_path = relative_text or ""
        plans.append(
            {
                "sequence": f"{sequence:03d}",
                "shot_number": "" if item.get("shot_number") is None else str(item.get("shot_number")),
                "description": str(description),
                "planned_seconds": planned_seconds,
                "clip_name": clip_name,
                "source_tool": source_tool,
                "archive_relative_path": archive_path,
                "source": source,
            }
        )

    packaged_count = sum(1 for plan in plans if plan["source"] is not None)
    missing_count = len(plans) - packaged_count
    package_dir = _create_package_dir(delivery_root, episode_id)
    try:
        for plan in plans:
            if plan["source"] is None:
                continue
            _copy_exact(plan["source"], package_dir / plan["clip_name"])
        _write_manifest(package_dir / MANIFEST_FILENAME, plans)
        _write_checklist(
            package_dir / CHECKLIST_FILENAME,
            episode_id,
            packaged_count,
            missing_count,
            plans,
        )
    except BaseException as exc:
        shutil.rmtree(package_dir, ignore_errors=True)
        if isinstance(exc, DeliveryError) or not isinstance(exc, Exception):
            raise
        raise DeliveryError("交付包生成失败") from exc

    return {
        "relative_path": package_dir.relative_to(project.root).as_posix(),
        "output_path": str(package_dir),
        "packaged_count": packaged_count,
        "missing_count": missing_count,
    }
