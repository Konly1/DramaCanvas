import os
import sqlite3
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import canvas_project
import canvas_shots

MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
READ_CHUNK = 1024 * 1024
IMAGE_DIR_NAME = "02_镜头图片"
VIDEO_DIR_NAME = "05_镜头视频"


class ArchiveError(canvas_project.CanvasError):
    pass


def _project(project):
    return canvas_project._coerce_project(project)


def _basename(value):
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if not isinstance(value, str):
        raise ArchiveError("文件名必须是文本")
    if not value or "\x00" in value:
        raise ArchiveError("文件名不能为空")
    name = value.replace("\\", "/").rsplit("/", 1)[-1]
    if not name or name in (".", ".."):
        raise ArchiveError("文件名无效")
    return name


def _sanitize_basename(value):
    name = _basename(value)
    cleaned = []
    for char in name:
        if ord(char) < 32 or char in '<>:"/\\|?*':
            cleaned.append("_")
        else:
            cleaned.append(char)
    name = "".join(cleaned).strip(" .")
    if not name:
        raise ArchiveError("文件名清理后为空")
    stem, suffix = os.path.splitext(name)
    stem = stem.rstrip(" .")
    if not stem:
        stem = "file"
    if stem.split(".", 1)[0].upper() in canvas_project.RESERVED_WINDOWS_NAMES:
        stem = "_" + stem
    if len(stem) > 120:
        stem = stem[:120].rstrip(" .") or "file"
    return stem + suffix


def _component(value, label):
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if not isinstance(value, str) or not value:
        raise ArchiveError(f"{label}不能为空")
    if value != value.strip():
        raise ArchiveError(f"{label}不能包含首尾空白")
    if value in (".", "..") or "/" in value or "\\" in value:
        raise ArchiveError(f"{label}不是有效的目录名称")
    if any(ord(char) < 32 for char in value):
        raise ArchiveError(f"{label}包含控制字符")
    if any(char in '<>:"|?*' for char in value):
        raise ArchiveError(f"{label}包含非法字符")
    if value.endswith((" ", ".")):
        raise ArchiveError(f"{label}包含 Windows 不允许的名称")
    if value.split(".", 1)[0].upper() in canvas_project.RESERVED_WINDOWS_NAMES:
        raise ArchiveError(f"{label}使用了 Windows 保留名称")
    return value


def _text(value, label, allow_empty=False):
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if not isinstance(value, str):
        raise ArchiveError(f"{label}必须是文本")
    if not allow_empty and not value.strip():
        raise ArchiveError(f"{label}不能为空")
    if value != value.strip():
        raise ArchiveError(f"{label}不能包含首尾空白")
    if "\x00" in value or any(ord(char) < 32 for char in value):
        raise ArchiveError(f"{label}包含控制字符")
    return value


def _reject_link(path, label):
    try:
        info = os.lstat(str(path))
    except OSError as exc:
        raise ArchiveError(f"无法检查{label}: {path}") from exc
    if stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    ):
        raise ArchiveError(f"{label}不能是链接或重解析点: {path}")
    return info


def _ensure_dirs(project, parts):
    current = project.root
    for part in parts:
        current = current / part
        if os.path.lexists(str(current)):
            info = _reject_link(current, "归档目录")
            if not stat.S_ISDIR(info.st_mode):
                raise ArchiveError(f"归档路径不是文件夹: {current}")
        else:
            try:
                os.mkdir(str(current))
            except FileExistsError:
                pass
            except OSError as exc:
                raise ArchiveError(f"无法创建归档目录: {current}") from exc
            info = _reject_link(current, "归档目录")
            if not stat.S_ISDIR(info.st_mode):
                raise ArchiveError(f"归档路径不是文件夹: {current}")
        try:
            resolved = current.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ArchiveError(f"无法解析归档目录: {current}") from exc
        if not canvas_project._is_within(project.root, resolved):
            raise ArchiveError("归档目录超出项目根目录")
    return current


def _validate_size(size):
    if isinstance(size, bool) or not isinstance(size, int):
        raise ArchiveError("文件大小必须是整数")
    if size < 0:
        raise ArchiveError("文件大小不能为负数")
    if size > MAX_ARCHIVE_BYTES:
        raise ArchiveError("文件超过 512MiB 上限")
    return size


def _kind_info(kind):
    normalized = kind.lower() if isinstance(kind, str) else kind
    if normalized in ("image", IMAGE_DIR_NAME):
        return "image", IMAGE_DIR_NAME
    if normalized in ("video", VIDEO_DIR_NAME):
        return "video", VIDEO_DIR_NAME
    raise canvas_project.UnsupportedAssetTypeError(f"不支持的归档类型: {kind}")


def _shot_context(conn, shot_id, episode):
    shot_id = _text(shot_id, "镜头 ID")
    canvas_shots._ensure_tables(conn)
    row = canvas_shots._shot_row(conn, shot_id)
    canonical_episode = _component(row["episode_id"], "分集 ID")
    if episode is None:
        episode = canonical_episode
    else:
        episode = _component(episode, "分集 ID")
        if episode != canonical_episode:
            raise ArchiveError(
                f"分集与镜头不一致: {episode} != {canonical_episode}"
            )
    shot_number = row["shot_number"]
    if not isinstance(shot_number, str) or not shot_number.strip():
        raise ArchiveError(f"镜头缺少规范编号: {shot_id}")
    shot_number = _component(shot_number, "镜头编号")
    return episode, shot_number


def _metadata_table_exists(conn):
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='archive_metadata'"
    ).fetchone()
    return row is not None


def _ensure_metadata_table(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS archive_metadata ("
        "asset_id TEXT PRIMARY KEY, "
        "shot_id TEXT NOT NULL, "
        "episode TEXT NOT NULL, "
        "source_tool TEXT NOT NULL, "
        "original_filename TEXT NOT NULL, "
        "kind TEXT NOT NULL CHECK (kind IN ('image', 'video')), "
        "created_at TEXT NOT NULL)"
    )


def _destination_name(base, number):
    if number == 1:
        return base
    stem, suffix = os.path.splitext(base)
    return f"{stem}_v{number}{suffix}"


def _create_destination(project, conn, directory, base):
    for number in range(1, 10000):
        name = _destination_name(base, number)
        candidate = directory / name
        if os.path.lexists(str(candidate)):
            continue
        relative_text = candidate.relative_to(project.root).as_posix()
        if conn.execute(
            "SELECT 1 FROM assets WHERE path_key = ?",
            (canvas_project._path_key(relative_text),),
        ).fetchone():
            continue
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        try:
            fd = os.open(str(candidate), flags, 0o666)
        except FileExistsError:
            continue
        except OSError as exc:
            raise ArchiveError(f"无法创建归档文件: {candidate}") from exc
        return candidate, relative_text, fd
    raise ArchiveError("无法生成不冲突的归档文件名")


def _write_all(fd, chunk):
    view = memoryview(chunk)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise ArchiveError("写入归档文件失败")
        view = view[written:]


def _stream_exact(stream, fd, expected):
    remaining = expected
    while remaining:
        try:
            chunk = stream.read(min(READ_CHUNK, remaining))
        except OSError as exc:
            raise ArchiveError("读取文件流失败") from exc
        if not chunk:
            break
        if not isinstance(chunk, (bytes, bytearray, memoryview)):
            raise ArchiveError("文件流必须返回字节")
        chunk = bytes(chunk)
        if len(chunk) > remaining:
            raise ArchiveError("文件流超过声明大小")
        _write_all(fd, chunk)
        remaining -= len(chunk)
    try:
        extra = stream.read(1)
    except OSError as exc:
        raise ArchiveError("读取文件流失败") from exc
    if extra:
        raise ArchiveError("文件流超过声明大小")
    if remaining:
        raise ArchiveError("文件流小于声明大小")


def _safe_remove(path):
    try:
        os.unlink(str(path))
    except OSError:
        pass


def _source_signature(info):
    return (
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
    )


def _verify_source(path, expected):
    info = _reject_link(path, "待归类源")
    if not stat.S_ISREG(info.st_mode):
        raise ArchiveError("待归类源不是普通文件")
    if _source_signature(info) != expected:
        raise ArchiveError("待归类源在归档过程中已变化")
    return info


def _insert_archive(
    conn,
    relative_text,
    asset_type,
    suffix,
    shot_id,
    episode,
    source_tool,
    original_filename,
    kind,
):
    asset_id = uuid.uuid4().hex
    created_at = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO assets(id, relative_path, path_key, asset_type, suffix, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            asset_id,
            relative_text,
            canvas_project._path_key(relative_text),
            asset_type,
            suffix,
            created_at,
        ),
    )
    conn.execute(
        "INSERT INTO archive_metadata(asset_id, shot_id, episode, source_tool, "
        "original_filename, kind, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            asset_id,
            shot_id,
            episode,
            source_tool,
            original_filename,
            kind,
            created_at,
        ),
    )
    return asset_id, created_at


def _result(
    asset_id,
    shot_id,
    episode,
    relative_text,
    asset_type,
    suffix,
    source_tool,
    original_filename,
    kind,
):
    return {
        "id": asset_id,
        "asset_id": asset_id,
        "shot_id": shot_id,
        "episode": episode,
        "relative_path": relative_text,
        "asset_type": asset_type,
        "suffix": suffix,
        "source_tool": source_tool,
        "original_filename": original_filename,
        "kind": kind,
    }


def archive_upload(
    project, shot_id, episode, filename, kind, source_tool, stream, size
):
    project = _project(project)
    size = _validate_size(size)
    original_filename = _basename(filename)
    base = _sanitize_basename(filename)
    asset_type, directory_name = _kind_info(kind)
    detected_type, suffix = canvas_project._asset_type_for(base)
    if detected_type != asset_type:
        raise canvas_project.UnsupportedAssetTypeError(
            f"文件类型与归档类型不一致: {suffix} != {asset_type}"
        )
    source_tool = _text(source_tool, "来源工具", allow_empty=True)
    if not hasattr(stream, "read"):
        raise ArchiveError("文件流不可读取")

    with canvas_project._open_db(project) as conn:
        canvas_shots._ensure_tables(conn)
        _ensure_metadata_table(conn)
        episode, shot_number = _shot_context(conn, shot_id, episode)
        directory = _ensure_dirs(
            project, (directory_name, episode, shot_number)
        )
        destination, relative_text, fd = _create_destination(
            project, conn, directory, base
        )
        try:
            try:
                _stream_exact(stream, fd, size)
            finally:
                os.close(fd)
            with conn:
                asset_id, _created_at = _insert_archive(
                    conn,
                    relative_text,
                    asset_type,
                    suffix,
                    shot_id,
                    episode,
                    source_tool,
                    original_filename,
                    asset_type,
                )
        except BaseException as exc:
            _safe_remove(destination)
            if isinstance(exc, canvas_project.CanvasError):
                raise
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            raise ArchiveError(f"归档失败: {exc}") from exc
        return _result(
            asset_id,
            shot_id,
            episode,
            relative_text,
            asset_type,
            suffix,
            source_tool,
            original_filename,
            asset_type,
        )


def _pending_source(project, relative_path):
    parts = canvas_project._normalize_asset_parts(relative_path)
    if len(parts) < 2 or parts[0] != canvas_project.PENDING_DIR_NAME:
        raise canvas_project.InvalidAssetPathError(
            "待归类文件必须位于 03_待归类 内"
        )
    pending_root = project.root / canvas_project.PENDING_DIR_NAME
    if not os.path.lexists(str(pending_root)):
        raise canvas_project.InvalidAssetPathError("待归类目录不存在")
    pending_info = _reject_link(pending_root, "待归类目录")
    if not stat.S_ISDIR(pending_info.st_mode):
        raise canvas_project.InvalidAssetPathError("待归类路径不是文件夹")
    resolved_pending = pending_root.resolve(strict=True)
    if not canvas_project._is_within(project.root, resolved_pending):
        raise canvas_project.InvalidAssetPathError("待归类目录超出项目根目录")

    current = project.root
    for index, part in enumerate(parts):
        current = current / part
        if not os.path.lexists(str(current)):
            raise canvas_project.InvalidAssetPathError(f"待归类文件不存在: {relative_path}")
        info = _reject_link(current, "待归类路径")
        if index == len(parts) - 1:
            if not stat.S_ISREG(info.st_mode):
                raise canvas_project.InvalidAssetPathError("待归类源不是普通文件")
        elif not stat.S_ISDIR(info.st_mode):
            raise canvas_project.InvalidAssetPathError("待归类路径不是文件夹")
        resolved = current.resolve(strict=True)
        if not canvas_project._is_within(project.root, resolved):
            raise canvas_project.InvalidAssetPathError("待归类路径超出项目根目录")
    resolved_source = current.resolve(strict=True)
    if not canvas_project._is_within(resolved_pending, resolved_source):
        raise canvas_project.InvalidAssetPathError("待归类文件超出待归类目录")
    return current, current.relative_to(project.root).as_posix()


def archive_inbox(
    project, shot_id, episode, relative_path, kind, source_tool
):
    project = _project(project)
    source_path, source_relative = _pending_source(project, relative_path)
    original_filename = source_path.name
    base = _sanitize_basename(original_filename)
    asset_type, directory_name = _kind_info(kind)
    detected_type, suffix = canvas_project._asset_type_for(base)
    if detected_type != asset_type:
        raise canvas_project.UnsupportedAssetTypeError(
            f"文件类型与归档类型不一致: {suffix} != {asset_type}"
        )
    source_tool = _text(source_tool, "来源工具", allow_empty=True)
    source_info = _reject_link(source_path, "待归类源")
    if not stat.S_ISREG(source_info.st_mode):
        raise ArchiveError("待归类源不是普通文件")
    source_signature = _source_signature(source_info)

    with canvas_project._open_db(project) as conn:
        canvas_shots._ensure_tables(conn)
        _ensure_metadata_table(conn)
        if conn.execute(
            "SELECT 1 FROM assets WHERE path_key = ?",
            (canvas_project._path_key(source_relative),),
        ).fetchone():
            raise ArchiveError(f"待归类源文件已登记: {source_relative}")
        episode, shot_number = _shot_context(conn, shot_id, episode)
        directory = _ensure_dirs(
            project, (directory_name, episode, shot_number)
        )
        destination, relative_text, fd = _create_destination(
            project, conn, directory, base
        )
        source_fd = None
        try:
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
            try:
                if hasattr(os, "O_NOFOLLOW"):
                    flags |= os.O_NOFOLLOW
                source_fd = os.open(str(source_path), flags)
            except OSError as exc:
                raise ArchiveError(f"无法打开待归类文件: {source_path}") from exc
            try:
                info = os.fstat(source_fd)
                if not stat.S_ISREG(info.st_mode):
                    raise ArchiveError("待归类源不是普通文件")
                if _source_signature(info) != source_signature:
                    raise ArchiveError("待归类源在归档过程中已变化")
                size = _validate_size(info.st_size)
                with os.fdopen(source_fd, "rb", closefd=False) as source_stream:
                    _stream_exact(source_stream, fd, size)
            finally:
                try:
                    if source_fd is not None:
                        try:
                            os.close(source_fd)
                        finally:
                            source_fd = None
                finally:
                    if fd is not None:
                        try:
                            os.close(fd)
                        finally:
                            fd = None
            _verify_source(source_path, source_signature)
            with conn:
                asset_id, _created_at = _insert_archive(
                    conn,
                    relative_text,
                    asset_type,
                    suffix,
                    shot_id,
                    episode,
                    source_tool,
                    original_filename,
                    asset_type,
                )
        except BaseException as exc:
            _safe_remove(destination)
            if isinstance(exc, canvas_project.CanvasError):
                raise
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            raise ArchiveError(f"归档失败: {exc}") from exc
        finally:
            if source_fd is not None:
                os.close(source_fd)
            if fd is not None:
                os.close(fd)

    warning = None
    try:
        current_info = _reject_link(source_path, "待归类源")
    except ArchiveError as exc:
        warning = f"归档完成，但无法确认待归类源状态，已保留源文件: {exc}"
    else:
        if not stat.S_ISREG(current_info.st_mode):
            warning = "归档完成，但待归类源已不是普通文件，已保留源文件"
        elif _source_signature(current_info) != source_signature:
            warning = "归档完成，但待归类源在归档过程中已变化，已保留源文件"
        else:
            try:
                os.unlink(str(source_path))
            except OSError as exc:
                warning = f"归档完成，但无法删除待归类源文件: {exc}"

    result = _result(
        asset_id,
        shot_id,
        episode,
        relative_text,
        asset_type,
        suffix,
        source_tool,
        original_filename,
        asset_type,
    )
    result["source_removed"] = warning is None
    if warning is not None:
        result["warning"] = warning
    return result


def list_archive(project, shot_id, episode):
    project = _project(project)
    shot_id = _text(shot_id, "镜头 ID")
    episode = _component(episode, "分集 ID")
    with canvas_project._open_db(project) as conn:
        if not _metadata_table_exists(conn):
            return []
        rows = conn.execute(
            "SELECT m.asset_id, a.relative_path, a.asset_type, m.source_tool, "
            "m.original_filename FROM archive_metadata AS m "
            "JOIN assets AS a ON a.id = m.asset_id "
            "WHERE m.shot_id = ? AND m.episode = ? "
            "ORDER BY m.rowid",
            (shot_id, episode),
        ).fetchall()
        return [
            {
                "asset_id": row["asset_id"],
                "relative_path": row["relative_path"],
                "asset_type": row["asset_type"],
                "source_tool": row["source_tool"],
                "original_filename": row["original_filename"],
            }
            for row in rows
        ]


def get_archive_metadata(project, asset_id):
    project = _project(project)
    if not isinstance(asset_id, str) or not asset_id:
        return {}
    with canvas_project._open_db(project) as conn:
        if not _metadata_table_exists(conn):
            return {}
        row = conn.execute(
            "SELECT m.asset_id, m.shot_id, m.episode, m.source_tool, "
            "m.original_filename, m.kind, m.created_at, a.relative_path, "
            "a.asset_type, a.suffix FROM archive_metadata AS m "
            "JOIN assets AS a ON a.id = m.asset_id WHERE m.asset_id = ?",
            (asset_id,),
        ).fetchone()
        return dict(row) if row is not None else {}
