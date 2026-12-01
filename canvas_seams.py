"""Isolated seam model: selected-take bindings and boundary frame extraction."""

import hashlib
import os
import shutil
import stat
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from canvas_project import (
    CanvasError,
    INDEX_DIR_NAME,
    _ensure_index_dir,
    _is_within,
    _open_db,
    _resolve_registered,
    open_project,
)
from canvas_shots import _ensure_tables

FFMPEG_TIMEOUT_SECONDS = 30
CACHE_DIR_PARTS = ("seams", "boundaries")


class SeamError(CanvasError):
    """Base error for seam operations."""


class InvalidSeamError(SeamError, ValueError):
    pass


class SeamSelectionError(SeamError):
    pass


class SeamVideoUnavailableError(SeamError):
    pass


class SeamCacheError(SeamError):
    pass


class SeamExtractionError(SeamError):
    pass


class SeamFFmpegUnavailableError(SeamError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _as_project(project):
    return project if hasattr(project, "index_path") else open_project(project)


def _ensure_seam_tables(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS seam_bridges ("
        "left_shot_id TEXT NOT NULL, "
        "right_shot_id TEXT NOT NULL, "
        "left_take_id TEXT NOT NULL, "
        "right_take_id TEXT NOT NULL, "
        "left_video_asset_id TEXT NOT NULL, "
        "right_video_asset_id TEXT NOT NULL, "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL, "
        "PRIMARY KEY (left_shot_id, right_shot_id))"
    )
    conn.commit()


def _shot_row(conn, shot_id):
    row = conn.execute(
        "SELECT id, episode_id, title, order_index FROM shots "
        "WHERE id = ? AND is_deleted = 0",
        (str(shot_id),),
    ).fetchone()
    if row is None:
        raise SeamSelectionError(f"镜头不存在: {shot_id}")
    return row


def _current_choice(conn, shot):
    state = conn.execute(
        "SELECT edit_take_id FROM shot_edit_state WHERE shot_id = ?", (shot["id"],)
    ).fetchone()
    if state is None:
        raise SeamSelectionError(f"镜头未选择剪辑版本: {shot['id']}")
    take = conn.execute(
        "SELECT id, shot_id, video_asset_id FROM shot_takes WHERE id = ?",
        (state["edit_take_id"],),
    ).fetchone()
    if take is None or take["shot_id"] != shot["id"]:
        raise SeamSelectionError(f"剪辑版本记录无效: {state['edit_take_id']}")
    if take["video_asset_id"] is None:
        raise SeamSelectionError(f"所选版本没有视频: {take['id']}")
    return {
        "take_id": take["id"],
        "video_asset_id": take["video_asset_id"],
    }


def _adjacent_selections(conn, left_shot_id, right_shot_id):
    left = _shot_row(conn, left_shot_id)
    right = _shot_row(conn, right_shot_id)
    if left["episode_id"] != right["episode_id"]:
        raise InvalidSeamError("接缝不能跨分集组合镜头")
    neighbor = conn.execute(
        "SELECT id FROM shots WHERE episode_id = ? AND is_deleted = 0 "
        "AND order_index > ? ORDER BY order_index LIMIT 1",
        (left["episode_id"], left["order_index"]),
    ).fetchone()
    if neighbor is None or neighbor["id"] != right["id"]:
        raise InvalidSeamError("接缝只能连接相邻且按顺序的镜头")
    return left, right, _current_choice(conn, left), _current_choice(conn, right)


def _seam_payload(left, right, left_choice, right_choice, binding):
    if binding is None:
        status = "none"
    elif (
        binding["left_take_id"] == left_choice["take_id"]
        and binding["right_take_id"] == right_choice["take_id"]
        and binding["left_video_asset_id"] == left_choice["video_asset_id"]
        and binding["right_video_asset_id"] == right_choice["video_asset_id"]
    ):
        status = "active"
    else:
        status = "stale"
    return {
        "left_shot_id": left["id"],
        "right_shot_id": right["id"],
        "left_title": left["title"],
        "right_title": right["title"],
        "left_order": left["order_index"],
        "right_order": right["order_index"],
        "left_take_id": left_choice["take_id"],
        "right_take_id": right_choice["take_id"],
        "left_video_asset_id": left_choice["video_asset_id"],
        "right_video_asset_id": right_choice["video_asset_id"],
        "bridge_status": status,
        "binding": dict(binding) if binding is not None else None,
    }


def get_seam(project, left_shot_id, right_shot_id):
    """Return the current ordered selections and whether their bridge is live."""
    project = _as_project(project)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _ensure_seam_tables(conn)
        left, right, left_choice, right_choice = _adjacent_selections(
            conn, left_shot_id, right_shot_id
        )
        binding = conn.execute(
            "SELECT * FROM seam_bridges WHERE left_shot_id = ? AND right_shot_id = ?",
            (left["id"], right["id"]),
        ).fetchone()
        return _seam_payload(left, right, left_choice, right_choice, binding)


def record_bridge(project, left_shot_id, right_shot_id):
    """Persist the current selected takes as this pair's seam binding."""
    project = _as_project(project)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _ensure_seam_tables(conn)
        left, right, left_choice, right_choice = _adjacent_selections(
            conn, left_shot_id, right_shot_id
        )
        now = _now()
        with conn:
            conn.execute(
                "INSERT INTO seam_bridges(left_shot_id, right_shot_id, left_take_id, "
                "right_take_id, left_video_asset_id, right_video_asset_id, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(left_shot_id, right_shot_id) DO UPDATE SET "
                "left_take_id = excluded.left_take_id, "
                "right_take_id = excluded.right_take_id, "
                "left_video_asset_id = excluded.left_video_asset_id, "
                "right_video_asset_id = excluded.right_video_asset_id, "
                "updated_at = excluded.updated_at",
                (
                    left["id"],
                    right["id"],
                    left_choice["take_id"],
                    right_choice["take_id"],
                    left_choice["video_asset_id"],
                    right_choice["video_asset_id"],
                    now,
                    now,
                ),
            )
    return get_seam(project, left_shot_id, right_shot_id)


def _reject_link(path, label):
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    ):
        raise SeamCacheError(f"{label}不能是链接或重解析点: {path}")
    if not stat.S_ISDIR(info.st_mode):
        raise SeamCacheError(f"{label}不是文件夹: {path}")
    return info


def _cache_dir(project):
    _ensure_index_dir(project)
    canvas_root = project.index_dir.resolve(strict=True)
    current = project.index_dir
    for part in CACHE_DIR_PARTS:
        current = current / part
        if os.path.lexists(str(current)):
            _reject_link(current, "接缝缓存目录")
        else:
            try:
                current.mkdir()
            except OSError as exc:
                raise SeamCacheError(f"无法创建接缝缓存目录: {current}") from exc
            _reject_link(current, "接缝缓存目录")
        resolved = current.resolve(strict=True)
        if not _is_within(canvas_root, resolved):
            raise SeamCacheError("接缝缓存目录超出项目索引目录")
    return current.resolve(strict=True)


def _video_source(project, video_asset_id):
    if not isinstance(video_asset_id, str) or not video_asset_id.strip():
        raise SeamVideoUnavailableError(f"视频素材 ID 无效: {video_asset_id}")
    with _open_db(project) as conn:
        row = conn.execute(
            "SELECT relative_path, asset_type FROM assets WHERE id = ?",
            (video_asset_id,),
        ).fetchone()
    if row is None or row["asset_type"] != "video":
        raise SeamVideoUnavailableError(f"视频素材未登记: {video_asset_id}")
    try:
        return _resolve_registered(project, row["relative_path"])
    except CanvasError as exc:
        raise SeamVideoUnavailableError(f"视频素材不可用: {video_asset_id}") from exc


def _ffmpeg_path():
    executable = shutil.which("ffmpeg")
    if not executable:
        raise SeamFFmpegUnavailableError(
            "未找到本地 ffmpeg；提取接缝边界需要已安装的 ffmpeg（不会自动安装）"
        )
    return executable


def _extract(ffmpeg, source, side, destination):
    video_filter = "select=eq(n\\,0)" if side == "left" else "reverse"
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-an",
        "-sn",
        "-dn",
        "-vf",
        video_filter,
        "-frames:v",
        "1",
        "-update",
        "1",
        "-c:v",
        "png",
        "-f",
        "image2",
        str(destination),
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=FFMPEG_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SeamExtractionError("ffmpeg 提取边界帧超时") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or b"").decode("utf-8", "replace").strip()
        raise SeamExtractionError(f"ffmpeg 提取边界帧失败: {detail[-500:]}")
    try:
        size = destination.stat().st_size
    except OSError as exc:
        raise SeamExtractionError("ffmpeg 未生成边界帧") from exc
    if size <= 0:
        raise SeamExtractionError("ffmpeg 生成了空的边界帧")


def extract_boundary(project, video_asset_id, side):
    """Extract the true first or last decoded video frame into the .canvas cache."""
    project = _as_project(project)
    if side not in ("left", "right"):
        raise InvalidSeamError("接缝边界方向必须是 left 或 right")
    source = _video_source(project, video_asset_id)
    try:
        info = source.stat()
    except OSError as exc:
        raise SeamVideoUnavailableError(f"视频素材不可用: {video_asset_id}") from exc
    cache_dir = _cache_dir(project)
    key = hashlib.sha256(
        f"{video_asset_id}|{side}|{info.st_mtime_ns}|{info.st_size}".encode("utf-8")
    ).hexdigest()[:32]
    destination = cache_dir / f"{key}-{side}.png"
    if destination.is_file() and destination.stat().st_size > 0:
        return {
            "video_asset_id": video_asset_id,
            "side": side,
            "frame": "first" if side == "left" else "last",
            "path": str(destination),
            "relative_path": destination.relative_to(project.root).as_posix(),
            "cached": True,
        }

    ffmpeg = _ffmpeg_path()
    temporary = cache_dir / f".{key}-{side}.{uuid.uuid4().hex}.tmp.png"
    try:
        _extract(ffmpeg, source, side, temporary)
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return {
        "video_asset_id": video_asset_id,
        "side": side,
        "frame": "first" if side == "left" else "last",
        "path": str(destination),
        "relative_path": destination.relative_to(project.root).as_posix(),
        "cached": False,
    }
