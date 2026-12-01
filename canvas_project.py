"""Project creation and local media registry for Drama Canvas (ticket A)."""

import os
import re
import shutil
import sqlite3
import stat
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

SCHEMA_VERSION = 1
INDEX_DIR_NAME = ".canvas"
INDEX_FILENAME = "index.sqlite3"
GUIDE_FILENAME = "00_项目说明.md"
PENDING_DIR_NAME = "03_待归类"

TEMPLATE_DIRS = (
    "01_共享素材",
    "02_镜头图片",
    PENDING_DIR_NAME,
    "04_交付",
    "05_镜头视频",
    "06_制作说明",
)

IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"})
VIDEO_SUFFIXES = frozenset({".mp4", ".webm", ".mov", ".m4v", ".mkv"})
RESERVED_WINDOWS_NAMES = frozenset({"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"})


class CanvasError(Exception):
    """Base error for project and registry operations."""


class InvalidProjectNameError(CanvasError, ValueError):
    pass


class ProjectExistsError(CanvasError):
    pass


class LibraryUnavailableError(CanvasError):
    pass


class ProjectNotFoundError(CanvasError):
    pass


class InvalidAssetPathError(CanvasError, ValueError):
    pass


class UnsupportedAssetTypeError(CanvasError, ValueError):
    pass


class AssetNotFoundError(CanvasError):
    pass


class AssetMissingError(CanvasError):
    pass


@dataclass(frozen=True)
class Project:
    root: Path
    name: str

    @property
    def index_dir(self):
        return self.root / INDEX_DIR_NAME

    @property
    def index_path(self):
        return self.index_dir / INDEX_FILENAME

    @property
    def guide_path(self):
        return self.root / GUIDE_FILENAME


def _guide_text(name):
    return f"""# {name} — 项目说明

## 项目规则（固定）

- 镜头图片放在 `02_镜头图片/<shot-id>_<title>/`。
- 镜头视频放在 `05_镜头视频/<shot-id>_<title>/`。
- 尚待归类的媒体放在 `03_待归类/`，交付物放在 `04_交付/`。
- 正式制作说明仅写在 `06_制作说明/<shot-id>.md`，且只在明确要求时创建。
- 提示词、审阅意见和驳回原因记录在索引中，不写入素材目录。
- 素材目录不放置临时文件、日志、草稿或导出文件。

## 项目专属说明

（待确认；仅在本项目明确确认后填写，不沿用其他项目说明。）
"""


def _validate_project_name(name):
    if not isinstance(name, str):
        raise InvalidProjectNameError("项目名称必须是文本")
    if not name or name != name.strip():
        raise InvalidProjectNameError("项目名称不能为空或包含首尾空白")
    if len(name) > 255:
        raise InvalidProjectNameError("项目名称过长")
    if name in (".", ".."):
        raise InvalidProjectNameError("项目名称不能是 . 或 ..")
    if name[-1] in ". ":
        raise InvalidProjectNameError("项目名称不能以点或空格结尾")
    if any(ord(char) < 32 for char in name):
        raise InvalidProjectNameError("项目名称包含控制字符")
    if any(char in '<>:"/\\|?*' for char in name):
        raise InvalidProjectNameError("项目名称包含非法字符")
    if PureWindowsPath(name).drive or PureWindowsPath(name).is_absolute():
        raise InvalidProjectNameError("项目名称必须是单个文件夹名")
    base = name.split(".", 1)[0].rstrip(" .").upper()
    if base in RESERVED_WINDOWS_NAMES or re.fullmatch(r"(?:COM|LPT)[1-9]", base):
        raise InvalidProjectNameError("项目名称是 Windows 保留名称")


def _library_parent(library_parent):
    try:
        parent = Path(library_parent).resolve(strict=True)
    except (OSError, RuntimeError, TypeError) as exc:
        raise LibraryUnavailableError(f"项目库路径不可用: {library_parent}") from exc
    if not parent.is_dir():
        raise LibraryUnavailableError(f"项目库路径不是文件夹: {library_parent}")
    return parent


def _ensure_index_dir(project):
    if not project.root.is_dir():
        raise ProjectNotFoundError(f"项目根目录不存在: {project.root}")

    def reject_link(path, label):
        try:
            info = os.lstat(path)
        except OSError as exc:
            raise CanvasError(f"无法检查{label}: {path}") from exc
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        ):
            raise CanvasError(f"{label}不能是链接或重解析点: {path}")
        return info

    index_dir = project.index_dir
    if os.path.lexists(str(index_dir)):
        info = reject_link(index_dir, "索引目录")
        if not stat.S_ISDIR(info.st_mode):
            raise CanvasError(f"索引路径不是文件夹: {index_dir}")
    else:
        try:
            index_dir.mkdir(exist_ok=True)
        except OSError as exc:
            raise CanvasError(f"无法创建索引目录: {index_dir}") from exc
        reject_link(index_dir, "索引目录")

    index_path = project.index_path
    if os.path.lexists(str(index_path)):
        info = reject_link(index_path, "索引文件")
        if not stat.S_ISREG(info.st_mode):
            raise CanvasError(f"索引路径不是普通文件: {index_path}")


def _ensure_schema(conn):
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION or 0 < version < SCHEMA_VERSION:
        raise CanvasError(f"不支持的索引版本: {version}")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS assets ("
        "id TEXT PRIMARY KEY, "
        "relative_path TEXT NOT NULL, "
        "path_key TEXT NOT NULL UNIQUE, "
        "asset_type TEXT NOT NULL CHECK (asset_type IN ('image', 'video')), "
        "suffix TEXT NOT NULL, "
        "created_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS public_assets ("
        "id TEXT PRIMARY KEY, "
        "category TEXT NOT NULL "
        "CHECK (category IN ('character', 'scene', 'prop')), "
        "name TEXT NOT NULL, "
        "description TEXT NOT NULL DEFAULT '', "
        "template_json TEXT NOT NULL DEFAULT '', "
        "legacy_description TEXT NOT NULL DEFAULT '', "
        "selected_asset_id TEXT, "
        "created_at TEXT NOT NULL)"
    )
    public_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(public_assets)")
    }
    public_additions = (
        ("template_json",
         "ALTER TABLE public_assets ADD COLUMN template_json TEXT NOT NULL "
         "DEFAULT ''"),
        ("legacy_description",
         "ALTER TABLE public_assets ADD COLUMN legacy_description TEXT NOT NULL "
         "DEFAULT ''"),
    )
    for name, statement in public_additions:
        if name not in public_columns:
            conn.execute(statement)
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS public_assets_category_name "
        "ON public_assets(category, name COLLATE NOCASE)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS public_asset_images ("
        "asset_id TEXT PRIMARY KEY, "
        "public_asset_id TEXT NOT NULL, "
        "prompt TEXT NOT NULL DEFAULT '', "
        "revision_note TEXT NOT NULL DEFAULT '', "
        "source_tool TEXT NOT NULL DEFAULT '', "
        "created_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS public_asset_images_owner "
        "ON public_asset_images(public_asset_id)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS shot_public_assets ("
        "shot_id TEXT NOT NULL, "
        "public_asset_id TEXT NOT NULL, "
        "position INTEGER NOT NULL, "
        "created_at TEXT NOT NULL, "
        "PRIMARY KEY (shot_id, public_asset_id), "
        "FOREIGN KEY (public_asset_id) REFERENCES public_assets(id) "
        "ON DELETE CASCADE)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS shot_public_assets_shot "
        "ON shot_public_assets(shot_id, position)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS shot_public_assets_owner "
        "ON shot_public_assets(public_asset_id)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS shot_image_metadata ("
        "shot_id TEXT PRIMARY KEY, "
        "asset_id TEXT NOT NULL, "
        "episode_id TEXT NOT NULL DEFAULT 'EP01', "
        "prompt TEXT NOT NULL DEFAULT '', "
        "revision_note TEXT NOT NULL DEFAULT '', "
        "source_tool TEXT NOT NULL DEFAULT '', "
        "created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS shot_image_metadata_asset "
        "ON shot_image_metadata(asset_id)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS shot_candidate_generation_metadata ("
        "asset_id TEXT PRIMARY KEY, "
        "shot_id TEXT NOT NULL, "
        "prompt TEXT NOT NULL DEFAULT '', "
        "revision_note TEXT NOT NULL DEFAULT '')"
    )
    conn.execute(
        "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    stored = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    if stored is not None and int(stored[0]) > SCHEMA_VERSION:
        raise CanvasError(f"索引版本高于当前程序: {stored[0]}")
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()


def _initialize_index(project):
    _ensure_index_dir(project)
    conn = sqlite3.connect(str(project.index_path))
    try:
        _ensure_schema(conn)
    finally:
        conn.close()


@contextmanager
def _open_db(project):
    _ensure_index_dir(project)
    conn = sqlite3.connect(str(project.index_path))
    conn.row_factory = sqlite3.Row
    try:
        _ensure_schema(conn)
        yield conn
    finally:
        conn.close()


def new_project(library_parent, name):
    _validate_project_name(name)
    parent = _library_parent(library_parent)
    target = parent / name
    if os.path.lexists(str(target)):
        raise ProjectExistsError(f"项目已存在: {target}")
    try:
        target.mkdir()
    except FileExistsError as exc:
        raise ProjectExistsError(f"项目已存在: {target}") from exc
    try:
        for directory in TEMPLATE_DIRS:
            (target / directory).mkdir()
        (target / GUIDE_FILENAME).write_text(_guide_text(name), encoding="utf-8", newline="\n")
        project = Project(root=target.resolve(strict=True), name=name)
        _initialize_index(project)
        return project
    except CanvasError:
        shutil.rmtree(target, ignore_errors=True)
        raise
    except OSError as exc:
        shutil.rmtree(target, ignore_errors=True)
        raise CanvasError(f"无法创建项目: {target}") from exc


def open_project(root):
    try:
        resolved = Path(root).resolve(strict=True)
    except (OSError, RuntimeError, TypeError) as exc:
        raise ProjectNotFoundError(f"项目不存在: {root}") from exc
    if not resolved.is_dir():
        raise ProjectNotFoundError(f"项目路径不是文件夹: {root}")
    project = Project(root=resolved, name=resolved.name)
    _initialize_index(project)
    return project


def _coerce_project(project):
    if isinstance(project, Project):
        return project
    return open_project(project)


def _path_key(relative_text):
    return os.path.normcase(relative_text.replace("/", "\\"))


def _is_within(root, candidate):
    try:
        root_text = os.path.normcase(os.path.abspath(str(root)))
        candidate_text = os.path.normcase(os.path.abspath(str(candidate)))
        return os.path.commonpath([root_text, candidate_text]) == root_text
    except ValueError:
        return False


def _normalize_asset_parts(relative_path):
    if isinstance(relative_path, os.PathLike):
        relative_path = os.fspath(relative_path)
    if not isinstance(relative_path, str):
        raise InvalidAssetPathError("素材路径必须是文本")
    if not relative_path or relative_path != relative_path.strip():
        raise InvalidAssetPathError("素材路径不能为空或包含首尾空白")
    if "\x00" in relative_path:
        raise InvalidAssetPathError("素材路径包含空字符")
    if any(ord(char) < 32 for char in relative_path):
        raise InvalidAssetPathError("素材路径包含控制字符")
    if any(char in '<>:"|?*' for char in relative_path):
        raise InvalidAssetPathError("素材路径包含非法字符")
    if PureWindowsPath(relative_path).drive or PureWindowsPath(relative_path).is_absolute():
        raise InvalidAssetPathError("素材路径必须是项目内相对路径")
    pure = PurePosixPath(relative_path.replace("\\", "/"))
    if pure.is_absolute():
        raise InvalidAssetPathError("素材路径必须是项目内相对路径")
    parts = pure.parts
    if not parts:
        raise InvalidAssetPathError("素材路径不能为空")
    for part in parts:
        if part in ("", ".", ".."):
            raise InvalidAssetPathError("素材路径包含不明确的部分")
        if part != part.rstrip(" ."):
            raise InvalidAssetPathError("素材路径包含 Windows 不允许的名称")
    return parts


def _asset_type_for(name):
    suffix = Path(name).suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return "image", suffix
    if suffix in VIDEO_SUFFIXES:
        return "video", suffix
    raise UnsupportedAssetTypeError(f"不支持的媒体类型: {suffix or '(无扩展名)'}")


def _canonical_asset(project, parts):
    candidate = project.root.joinpath(*parts)
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise InvalidAssetPathError("素材路径不存在或无法解析") from exc
    if not _is_within(project.root, resolved):
        raise InvalidAssetPathError("素材路径超出项目根目录")
    if not resolved.is_file():
        raise InvalidAssetPathError("素材路径不是普通文件")
    try:
        relative = resolved.relative_to(project.root)
    except ValueError as exc:
        raise InvalidAssetPathError("素材路径超出项目根目录") from exc
    if relative.parts and relative.parts[0] == INDEX_DIR_NAME:
        raise InvalidAssetPathError("索引目录中的文件不能作为素材")
    return resolved, relative


def _resolve_registered(project, relative_text):
    parts = PurePosixPath(relative_text).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise AssetMissingError(f"素材记录无效: {relative_text}")
    candidate = project.root.joinpath(*parts)
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise AssetMissingError(f"素材文件缺失: {relative_text}") from exc
    if not _is_within(project.root, resolved):
        raise AssetMissingError(f"素材文件已移出项目: {relative_text}")
    if not resolved.is_file():
        raise AssetMissingError(f"素材文件缺失: {relative_text}")
    try:
        relative = resolved.relative_to(project.root)
    except ValueError as exc:
        raise AssetMissingError(f"素材文件已移出项目: {relative_text}") from exc
    if relative.parts and relative.parts[0] == INDEX_DIR_NAME:
        raise AssetMissingError(f"素材文件记录无效: {relative_text}")
    return resolved


def register_asset(project, relative_path):
    project = _coerce_project(project)
    parts = _normalize_asset_parts(relative_path)
    _resolved, relative = _canonical_asset(project, parts)
    asset_type, suffix = _asset_type_for(relative.name)
    relative_text = relative.as_posix()
    key = _path_key(relative_text)
    with _open_db(project) as conn:
        row = conn.execute("SELECT * FROM assets WHERE path_key = ?", (key,)).fetchone()
        if row is None:
            asset_id = uuid.uuid4().hex
            with conn:
                conn.execute(
                    "INSERT INTO assets(id, relative_path, path_key, asset_type, suffix, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        asset_id,
                        relative_text,
                        key,
                        asset_type,
                        suffix,
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
            return {
                "id": asset_id,
                "asset_id": asset_id,
                "relative_path": relative_text,
                "asset_type": asset_type,
                "suffix": suffix,
                "available": True,
            }
        try:
            _resolve_registered(project, row["relative_path"])
            available = True
        except AssetMissingError:
            available = False
        return {
            "id": row["id"],
            "asset_id": row["id"],
            "relative_path": row["relative_path"],
            "asset_type": row["asset_type"],
            "suffix": row["suffix"],
            "available": available,
        }


def resolve_asset(project, asset_id):
    project = _coerce_project(project)
    with _open_db(project) as conn:
        row = conn.execute("SELECT * FROM assets WHERE id = ?", (str(asset_id),)).fetchone()
        if row is None:
            raise AssetNotFoundError(f"素材 ID 不存在: {asset_id}")
        relative_text = row["relative_path"]
    return _resolve_registered(project, relative_text)


def list_inbox(project, exclude_asset_ids=None):
    project = _coerce_project(project)
    if exclude_asset_ids is None:
        excluded = set()
    elif isinstance(exclude_asset_ids, str):
        excluded = {exclude_asset_ids}
    else:
        excluded = {str(value) for value in exclude_asset_ids}

    pending = project.root / PENDING_DIR_NAME
    if not pending.is_dir():
        return []
    try:
        pending_root = pending.resolve(strict=True)
    except (OSError, RuntimeError):
        return []
    if not _is_within(project.root, pending_root):
        return []

    with _open_db(project) as conn:
        rows = [dict(row) for row in conn.execute("SELECT id, relative_path, path_key FROM assets")]
    by_key = {row["path_key"]: row for row in rows}

    results = []
    seen = set()
    for dirpath, dirnames, filenames in os.walk(str(pending_root), followlinks=False):
        dirnames.sort()
        filenames.sort()
        kept = []
        for name in dirnames:
            try:
                directory = (Path(dirpath) / name).resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if not _is_within(project.root, directory) or not directory.is_dir():
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            try:
                resolved = (Path(dirpath) / name).resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if not _is_within(project.root, resolved) or not resolved.is_file():
                continue
            try:
                relative = resolved.relative_to(project.root)
            except ValueError:
                continue
            if relative.parts and relative.parts[0] == INDEX_DIR_NAME:
                continue
            try:
                asset_type, _suffix = _asset_type_for(relative.name)
            except UnsupportedAssetTypeError:
                continue
            relative_text = relative.as_posix()
            key = _path_key(relative_text)
            if key in seen:
                continue
            seen.add(key)
            row = by_key.get(key)
            asset_id = row["id"] if row else None
            if asset_id is not None and asset_id in excluded:
                continue
            try:
                size = resolved.stat().st_size
            except OSError:
                continue
            results.append(
                {
                    "id": asset_id,
                    "asset_id": asset_id,
                    "relative_path": relative_text,
                    "asset_type": asset_type,
                    "name": relative.name,
                    "size": size,
                    "available": True,
                }
            )
    results.sort(key=lambda item: item["relative_path"].casefold())
    return results
