"""Project-level shared assets and per-image metadata (ticket 4 I1)."""

import json
import os
import re
import stat
import uuid
from datetime import datetime, timezone
from pathlib import Path

import canvas_archive
import canvas_project
import canvas_shots

SHARED_DIR_NAME = "01_共享素材"
CATEGORY_DIRS = {
    "character": "人物",
    "scene": "场景",
    "prop": "道具",
}
CATEGORIES = tuple(CATEGORY_DIRS)
METADATA_FIELDS = ("prompt", "revision_note", "source_tool")
TEMPLATE_FIELDS = {
    "character": ("appearance", "personality", "notes"),
    "scene": ("environment", "style", "notes"),
    "prop": ("material", "usage", "notes"),
}
TEMPLATE_LABELS = {
    "character": {
        "appearance": "外貌",
        "personality": "性格",
        "notes": "备注",
    },
    "scene": {
        "environment": "环境",
        "style": "风格",
        "notes": "备注",
    },
    "prop": {
        "material": "材质",
        "usage": "用途",
        "notes": "备注",
    },
}
MAX_TEXT_CHARS = 10000
_NAME_SPLIT_RE = re.compile(r"[,，、/／\s]+")
_WINDOWS_DEVICE_RE = re.compile(r"\A(?:COM|LPT)[1-9]\Z", re.IGNORECASE)
_PUBLIC_ASSET_ID_RE = re.compile(r"\A[0-9a-f]{32}\Z")
_UNSET = object()


class PublicAssetError(canvas_project.CanvasError):
    pass


class PublicAssetNotFoundError(PublicAssetError):
    pass


class PublicAssetExistsError(PublicAssetError):
    pass


class InvalidPublicAssetError(PublicAssetError, ValueError):
    pass


def _project(project):
    return canvas_project._coerce_project(project)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _category(value):
    if not isinstance(value, str):
        raise InvalidPublicAssetError("素材分类必须是文本")
    normalized = value.strip().lower()
    if normalized not in CATEGORY_DIRS:
        raise InvalidPublicAssetError(f"不支持的素材分类: {value}")
    return normalized


def _name(value):
    name = canvas_archive._component(value, "素材名称")
    if len(name) > 120:
        raise InvalidPublicAssetError("素材名称过长")
    if _WINDOWS_DEVICE_RE.fullmatch(name.split(".", 1)[0].rstrip(" .")):
        raise InvalidPublicAssetError("素材名称使用了 Windows 保留名称")
    return name


def _description(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise InvalidPublicAssetError("素材描述必须是文本")
    if "\x00" in value:
        raise InvalidPublicAssetError("素材描述包含空字符")
    if len(value) > MAX_TEXT_CHARS:
        raise InvalidPublicAssetError("素材描述过长")
    return value


def _metadata_text(value, label):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise InvalidPublicAssetError(f"{label}必须是文本")
    if "\x00" in value:
        raise InvalidPublicAssetError(f"{label}包含空字符")
    if len(value) > MAX_TEXT_CHARS:
        raise InvalidPublicAssetError(f"{label}过长")
    return value


def _empty_template(category):
    return {key: "" for key in TEMPLATE_FIELDS[category]}


def _template(value, category):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise InvalidPublicAssetError("结构化描述必须是对象")
    fields = TEMPLATE_FIELDS[category]
    unknown = set(value) - set(fields)
    if unknown:
        raise InvalidPublicAssetError(
            "未知结构化描述: " + ", ".join(sorted(unknown))
        )
    template = {}
    for key in fields:
        raw = value.get(key, "")
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            raise InvalidPublicAssetError(f"{TEMPLATE_LABELS[category][key]}必须是文本")
        if "\x00" in raw:
            raise InvalidPublicAssetError(f"{TEMPLATE_LABELS[category][key]}包含空字符")
        if len(raw) > MAX_TEXT_CHARS:
            raise InvalidPublicAssetError(f"{TEMPLATE_LABELS[category][key]}过长")
        template[key] = raw.strip()
    return template


def _stored_template(row, category):
    try:
        raw = row["template_json"]
    except (IndexError, KeyError):
        raw = ""
    if not raw:
        return _empty_template(category)
    try:
        stored = json.loads(raw)
    except (TypeError, ValueError):
        return _empty_template(category)
    if not isinstance(stored, dict):
        return _empty_template(category)
    template = {}
    for key in TEMPLATE_FIELDS[category]:
        value = stored.get(key, "")
        template[key] = value if isinstance(value, str) else ""
    return template


def _template_active(template):
    return any(template.get(key, "").strip() for key in template)


def _aggregate_description(category, template):
    parts = []
    for key in TEMPLATE_FIELDS[category]:
        value = template.get(key, "").strip()
        if value:
            parts.append(f"{TEMPLATE_LABELS[category][key]}：{value}")
    return "\n".join(parts)


def _row_legacy_description(row):
    try:
        legacy = row["legacy_description"]
    except (IndexError, KeyError):
        legacy = ""
    if legacy:
        return legacy
    template = _stored_template(row, row["category"])
    if _template_active(template):
        return ""
    return row["description"] or ""


def _ensure_tables(conn):
    canvas_shots._ensure_tables(conn)


def _public_row(conn, public_asset_id):
    if not isinstance(public_asset_id, str) or not public_asset_id:
        raise InvalidPublicAssetError("素材 ID 不能为空")
    row = conn.execute(
        "SELECT * FROM public_assets WHERE id = ?", (public_asset_id,)
    ).fetchone()
    if row is None:
        raise PublicAssetNotFoundError(f"公共素材不存在: {public_asset_id}")
    return row


def _image_row(conn, asset_id):
    if not isinstance(asset_id, str) or not asset_id:
        raise InvalidPublicAssetError("图片素材 ID 不能为空")
    row = conn.execute(
        "SELECT * FROM public_asset_images WHERE asset_id = ?", (asset_id,)
    ).fetchone()
    if row is None:
        raise PublicAssetNotFoundError(f"公共素材图片不存在: {asset_id}")
    return row


def _thumbnail_url(project, conn, selected_asset_id):
    if not selected_asset_id:
        return None
    info = canvas_shots._asset_info(project, conn, selected_asset_id)
    if info["asset_type"] != "image" or not info["available"]:
        return None
    return f"/media/{info['asset_id']}"


def _asset_payload(project, conn, row):
    category = row["category"]
    template = _stored_template(row, category)
    return {
        "id": row["id"],
        "category": category,
        "name": row["name"],
        "description": row["description"],
        "template": template,
        "structured": _template_active(template),
        "legacy_description": _row_legacy_description(row),
        "selected_asset_id": row["selected_asset_id"],
        "thumbnail_url": _thumbnail_url(
            project, conn, row["selected_asset_id"]
        ),
    }


def _image_payload(project, conn, row, owner=None):
    relative_path = None
    asset_type = None
    suffix = None
    available = False
    asset = conn.execute(
        "SELECT relative_path, asset_type, suffix FROM assets WHERE id = ?",
        (row["asset_id"],),
    ).fetchone()
    if asset is not None:
        relative_path = asset["relative_path"]
        asset_type = asset["asset_type"]
        suffix = asset["suffix"]
        try:
            canvas_project._resolve_registered(project, relative_path)
            available = True
        except canvas_project.CanvasError:
            available = False
    return {
        "asset_id": row["asset_id"],
        "id": row["asset_id"],
        "public_asset_id": row["public_asset_id"],
        "relative_path": relative_path,
        "asset_type": asset_type,
        "suffix": suffix,
        "available": available,
        "prompt": row["prompt"],
        "revision_note": row["revision_note"],
        "source_tool": row["source_tool"],
        "created_at": row["created_at"],
        "is_selected": (
            owner is not None
            and row["asset_id"] == owner["selected_asset_id"]
        ),
    }


def _owner_result(project, conn, public_asset_id, asset_id, extra=None):
    owner = _public_row(conn, public_asset_id)
    payload = _asset_payload(project, conn, owner)
    image = _image_payload(
        project, conn, _image_row(conn, asset_id), owner
    )
    payload.update(
        {
            "asset_id": image["asset_id"],
            "relative_path": image["relative_path"],
            "prompt": image["prompt"],
            "revision_note": image["revision_note"],
            "source_tool": image["source_tool"],
            "image": image,
        }
    )
    if extra:
        payload.update(extra)
    return payload


def _ensure_owner_dirs(project, category, name):
    return canvas_archive._ensure_dirs(
        project, (SHARED_DIR_NAME, CATEGORY_DIRS[category], name)
    )


def _insert_asset(conn, relative_text, suffix):
    asset_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO assets(id, relative_path, path_key, asset_type, suffix, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (
            asset_id,
            relative_text,
            canvas_project._path_key(relative_text),
            "image",
            suffix,
            _now(),
        ),
    )
    return asset_id


def _insert_image(conn, public_asset_id, asset_id, source_tool, prompt,
                  revision_note):
    conn.execute(
        "INSERT INTO public_asset_images(asset_id, public_asset_id, prompt, "
        "revision_note, source_tool, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (asset_id, public_asset_id, prompt, revision_note, source_tool, _now()),
    )
    conn.execute(
        "UPDATE public_assets SET selected_asset_id = ? "
        "WHERE id = ? AND selected_asset_id IS NULL",
        (asset_id, public_asset_id),
    )


def _validated_media(filename):
    original_filename = canvas_archive._basename(filename)
    base = canvas_archive._sanitize_basename(filename)
    asset_type, suffix = canvas_project._asset_type_for(base)
    if asset_type != "image":
        raise canvas_project.UnsupportedAssetTypeError(
            f"公共素材只接受图片: {suffix}"
        )
    return original_filename, base, suffix


def list_public_assets(project):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        rows = conn.execute(
            "SELECT * FROM public_assets ORDER BY rowid"
        ).fetchall()
        return [_asset_payload(project, conn, row) for row in rows]


def get_public_asset(project, public_asset_id):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        return _asset_payload(
            project, conn, _public_row(conn, public_asset_id)
        )


def create_public_asset(project, category, name, description="", template=None):
    project = _project(project)
    category = _category(category)
    name = _name(name)
    description = _description(description)
    template = _template(template, category)
    if template is not None and _template_active(template):
        stored_description = _aggregate_description(category, template)
        template_json = json.dumps(template, ensure_ascii=False)
    else:
        stored_description = description
        template_json = ""
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        duplicate = conn.execute(
            "SELECT 1 FROM public_assets WHERE category = ? "
            "AND name = ? COLLATE NOCASE",
            (category, name),
        ).fetchone()
        if duplicate is not None:
            raise PublicAssetExistsError(f"公共素材已存在: {name}")
        public_asset_id = uuid.uuid4().hex
        with conn:
            conn.execute(
                "INSERT INTO public_assets(id, category, name, description, "
                "template_json, legacy_description, selected_asset_id, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, NULL, ?)",
                (
                    public_asset_id,
                    category,
                    name,
                    stored_description,
                    template_json,
                    description,
                    _now(),
                ),
            )
        return _asset_payload(
            project, conn, _public_row(conn, public_asset_id)
        )


def patch_public_asset(project, public_asset_id, description=_UNSET,
                       template=_UNSET):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        row = _public_row(conn, public_asset_id)
        category = row["category"]
        current_template = _stored_template(row, category)
        current_active = _template_active(current_template)
        current_legacy = _row_legacy_description(row)
        stored_description = row["description"]
        stored_template_json = ""
        if current_active:
            try:
                stored_template_json = row["template_json"] or ""
            except (IndexError, KeyError):
                stored_template_json = ""
        stored_legacy = current_legacy
        if template is not _UNSET:
            template = _template(template, category)
            if template is not None and _template_active(template):
                if description is not _UNSET:
                    provided = _description(description)
                    if provided:
                        stored_legacy = provided
                stored_description = _aggregate_description(category, template)
                stored_template_json = json.dumps(template, ensure_ascii=False)
            else:
                stored_template_json = ""
                if description is not _UNSET:
                    stored_legacy = _description(description)
                stored_description = stored_legacy
        elif description is not _UNSET:
            provided = _description(description)
            stored_legacy = provided
            if not current_active:
                stored_description = provided
        with conn:
            conn.execute(
                "UPDATE public_assets SET description = ?, template_json = ?, "
                "legacy_description = ? WHERE id = ?",
                (
                    stored_description,
                    stored_template_json,
                    stored_legacy,
                    row["id"],
                ),
            )
        return _asset_payload(project, conn, _public_row(conn, row["id"]))


def delete_public_asset(project, public_asset_id):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        row = _public_row(conn, public_asset_id)
        with conn:
            conn.execute(
                "DELETE FROM shot_public_assets WHERE public_asset_id = ?",
                (row["id"],),
            )
            conn.execute(
                "DELETE FROM public_asset_images WHERE public_asset_id = ?",
                (row["id"],),
            )
            conn.execute(
                "DELETE FROM public_assets WHERE id = ?", (row["id"],)
            )
        return {"id": row["id"], "deleted": True}


def upload_public_asset(project, public_asset_id, filename, stream, size,
                        source_tool="", prompt="", revision_note=""):
    project = _project(project)
    size = canvas_archive._validate_size(size)
    _original_filename, base, suffix = _validated_media(filename)
    source_tool = _metadata_text(source_tool, "来源工具")
    prompt = _metadata_text(prompt, "提示词")
    revision_note = _metadata_text(revision_note, "修改意见")
    if not hasattr(stream, "read"):
        raise PublicAssetError("文件流不可读取")

    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        public = _public_row(conn, public_asset_id)
        directory = _ensure_owner_dirs(project, public["category"], public["name"])
        destination, relative_text, fd = canvas_archive._create_destination(
            project, conn, directory, base
        )
        try:
            try:
                canvas_archive._stream_exact(stream, fd, size)
            finally:
                os.close(fd)
            with conn:
                asset_id = _insert_asset(conn, relative_text, suffix)
                _insert_image(
                    conn, public["id"], asset_id, source_tool, prompt,
                    revision_note,
                )
        except BaseException as exc:
            canvas_archive._safe_remove(destination)
            if isinstance(exc, canvas_project.CanvasError):
                raise
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            raise PublicAssetError(f"公共素材上传失败: {exc}") from exc
        return _owner_result(project, conn, public["id"], asset_id)


def inbox_public_asset(project, public_asset_id, relative_path,
                       source_tool="", prompt="", revision_note=""):
    project = _project(project)
    source_path, source_relative = canvas_archive._pending_source(
        project, relative_path
    )
    _original_filename, base, suffix = _validated_media(source_path.name)
    source_tool = _metadata_text(source_tool, "来源工具")
    prompt = _metadata_text(prompt, "提示词")
    revision_note = _metadata_text(revision_note, "修改意见")
    source_info = canvas_archive._reject_link(source_path, "待归类源")
    if not stat.S_ISREG(source_info.st_mode):
        raise PublicAssetError("待归类源不是普通文件")
    source_signature = canvas_archive._source_signature(source_info)

    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        public = _public_row(conn, public_asset_id)
        if conn.execute(
            "SELECT 1 FROM assets WHERE path_key = ?",
            (canvas_project._path_key(source_relative),),
        ).fetchone():
            raise PublicAssetError(f"待归类源文件已登记: {source_relative}")
        directory = _ensure_owner_dirs(project, public["category"], public["name"])
        destination, relative_text, fd = canvas_archive._create_destination(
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
                raise PublicAssetError(
                    f"无法打开待归类文件: {source_path}"
                ) from exc
            try:
                info = os.fstat(source_fd)
                if not stat.S_ISREG(info.st_mode):
                    raise PublicAssetError("待归类源不是普通文件")
                if canvas_archive._source_signature(info) != source_signature:
                    raise PublicAssetError("待归类源在归档过程中已变化")
                size = canvas_archive._validate_size(info.st_size)
                with os.fdopen(source_fd, "rb", closefd=False) as source_stream:
                    canvas_archive._stream_exact(source_stream, fd, size)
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
            canvas_archive._verify_source(source_path, source_signature)
            with conn:
                asset_id = _insert_asset(conn, relative_text, suffix)
                _insert_image(
                    conn, public["id"], asset_id, source_tool, prompt,
                    revision_note,
                )
        except BaseException as exc:
            canvas_archive._safe_remove(destination)
            if isinstance(exc, canvas_project.CanvasError):
                raise
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            raise PublicAssetError(f"公共素材归档失败: {exc}") from exc
        finally:
            if source_fd is not None:
                os.close(source_fd)
            if fd is not None:
                os.close(fd)

    warning = None
    try:
        current_info = canvas_archive._reject_link(source_path, "待归类源")
    except canvas_archive.ArchiveError as exc:
        warning = f"归档完成，但无法确认待归类源状态，已保留源文件: {exc}"
    else:
        if not stat.S_ISREG(current_info.st_mode):
            warning = "归档完成，但待归类源已不是普通文件，已保留源文件"
        elif canvas_archive._source_signature(current_info) != source_signature:
            warning = "归档完成，但待归类源在归档过程中已变化，已保留源文件"
        else:
            try:
                os.unlink(str(source_path))
            except OSError as exc:
                warning = f"归档完成，但无法删除待归类源文件: {exc}"

    extra = {"source_removed": warning is None}
    if warning is not None:
        extra["warning"] = warning
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        return _owner_result(project, conn, public["id"], asset_id, extra)


def select_public_asset_image(project, public_asset_id, asset_id):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        public = _public_row(conn, public_asset_id)
        image = _image_row(conn, asset_id)
        if image["public_asset_id"] != public["id"]:
            raise InvalidPublicAssetError("不能选择其他素材的图片")
        with conn:
            conn.execute(
                "UPDATE public_assets SET selected_asset_id = ? WHERE id = ?",
                (image["asset_id"], public["id"]),
            )
        return _asset_payload(
            project, conn, _public_row(conn, public["id"])
        )


def get_image_metadata(project, asset_id):
    project = _project(project)
    if not isinstance(asset_id, str) or not asset_id:
        return {}
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        row = conn.execute(
            "SELECT * FROM public_asset_images WHERE asset_id = ?",
            (asset_id,),
        ).fetchone()
        if row is None:
            return {}
        owner = _public_row(conn, row["public_asset_id"])
        return _image_payload(project, conn, row, owner)


def update_image_metadata(project, asset_id, fields=None, **kwargs):
    project = _project(project)
    if fields is None:
        updates = dict(kwargs)
    elif isinstance(fields, dict):
        updates = dict(fields)
        updates.update(kwargs)
    else:
        raise InvalidPublicAssetError("图片元数据必须是对象")
    unknown = set(updates) - set(METADATA_FIELDS)
    if unknown:
        raise InvalidPublicAssetError(
            "未知图片元数据: " + ", ".join(sorted(unknown))
        )
    validated = {
        name: _metadata_text(value, name) for name, value in updates.items()
    }
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        row = _image_row(conn, asset_id)
        if validated:
            assignments = ", ".join(f"{name} = ?" for name in validated)
            with conn:
                conn.execute(
                    f"UPDATE public_asset_images SET {assignments} "
                    "WHERE asset_id = ?",
                    tuple(validated.values()) + (row["asset_id"],),
                )
        return _image_payload(
            project, conn, _image_row(conn, row["asset_id"]),
            _public_row(conn, row["public_asset_id"]),
        )


def _shot_meta_row(conn, shot_id):
    return conn.execute(
        "SELECT * FROM shot_image_metadata WHERE shot_id = ?",
        (str(shot_id),),
    ).fetchone()


def _is_public_image(conn, asset_id):
    return conn.execute(
        "SELECT 1 FROM public_asset_images WHERE asset_id = ?",
        (str(asset_id),),
    ).fetchone() is not None


def _archived_to_shot(conn, shot_id, episode_id, asset_id):
    if not canvas_archive._metadata_table_exists(conn):
        return False
    row = conn.execute(
        "SELECT shot_id, episode, kind FROM archive_metadata "
        "WHERE asset_id = ?",
        (str(asset_id),),
    ).fetchone()
    return (
        row is not None
        and row["shot_id"] == shot_id
        and row["episode"] == episode_id
        and row["kind"] == "image"
    )


def _confirmed_shot_reference(conn, shot_id, asset_id):
    for take in conn.execute(
        "SELECT references_json FROM shot_takes "
        "WHERE shot_id = ? AND references_confirmed = 1",
        (shot_id,),
    ):
        try:
            references = json.loads(take["references_json"] or "[]")
        except (TypeError, ValueError):
            continue
        for item in references:
            if isinstance(item, dict) and item.get("asset_id") == asset_id:
                return True
    return False


def _validate_shot_image(project, conn, shot, asset_id):
    if not isinstance(asset_id, str) or not asset_id:
        raise InvalidPublicAssetError("图片素材 ID 不能为空")
    if _is_public_image(conn, asset_id):
        raise InvalidPublicAssetError("公共素材图片不能作为镜头主参考")
    info = canvas_shots._asset_info(project, conn, asset_id)
    if info["asset_type"] is None:
        raise PublicAssetNotFoundError(f"素材不存在: {asset_id}")
    if info["asset_type"] != "image":
        raise canvas_shots.InvalidMediaTypeError("镜头主参考必须是图片素材")
    if not info["available"]:
        raise PublicAssetError(f"图片素材不可用: {asset_id}")
    if not (
        _archived_to_shot(conn, shot["id"], shot["episode_id"], asset_id)
        or _confirmed_shot_reference(conn, shot["id"], asset_id)
    ):
        raise InvalidPublicAssetError("图片不属于该镜头")
    return info


def _shot_image_payload(project, conn, shot, meta_row):
    info = canvas_shots._asset_info(project, conn, meta_row["asset_id"])
    archive = None
    if canvas_archive._metadata_table_exists(conn):
        archive = conn.execute(
            "SELECT original_filename, source_tool FROM archive_metadata "
            "WHERE asset_id = ?",
            (meta_row["asset_id"],),
        ).fetchone()
    relative_path = info["relative_path"]
    available = bool(info["available"])
    thumbnail_url = None
    if info["asset_type"] == "image" and available:
        thumbnail_url = f"/media/{info['asset_id']}"
    original_filename = ""
    if archive is not None:
        original_filename = archive["original_filename"] or ""
    elif relative_path:
        original_filename = relative_path.rsplit("/", 1)[-1]
    return {
        "shot_id": shot["id"],
        "asset_id": meta_row["asset_id"],
        "id": meta_row["asset_id"],
        "episode_id": meta_row["episode_id"],
        "relative_path": relative_path,
        "asset_type": info["asset_type"],
        "suffix": info.get("suffix"),
        "available": available,
        "thumbnail_url": thumbnail_url,
        "original_filename": original_filename,
        "prompt": meta_row["prompt"],
        "revision_note": meta_row["revision_note"],
        "source_tool": meta_row["source_tool"],
        "created_at": meta_row["created_at"],
        "updated_at": meta_row["updated_at"],
        "is_selected": True,
    }


def select_shot_image(project, shot_id, asset_id, episode=None):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        shot = canvas_shots._shot_row(conn, shot_id)
        if episode is not None:
            episode = canvas_shots._episode_arg(episode)
            if episode != shot["episode_id"]:
                raise InvalidPublicAssetError("分集与镜头不一致")
        if asset_id is None or asset_id == "":
            with conn:
                conn.execute(
                    "DELETE FROM shot_image_metadata WHERE shot_id = ?",
                    (shot["id"],),
                )
            return {
                "shot_id": shot["id"],
                "asset_id": None,
                "selected_asset_id": None,
                "thumbnail_url": None,
                "selected_image": None,
            }
        _validate_shot_image(project, conn, shot, asset_id)
        generated = conn.execute(
            "SELECT prompt, revision_note "
            "FROM shot_candidate_generation_metadata "
            "WHERE asset_id = ? AND shot_id = ?",
            (asset_id, shot["id"]),
        ).fetchone()
        prompt = generated["prompt"] if generated is not None else ""
        revision_note = (
            generated["revision_note"] if generated is not None else ""
        )
        source_tool = ""
        if generated is not None and canvas_archive._metadata_table_exists(conn):
            archive = conn.execute(
                "SELECT source_tool FROM archive_metadata WHERE asset_id = ?",
                (asset_id,),
            ).fetchone()
            if archive is not None:
                source_tool = archive["source_tool"] or ""
        previous = _shot_meta_row(conn, shot["id"])
        now = _now()
        with conn:
            if previous is None:
                conn.execute(
                    "INSERT INTO shot_image_metadata(shot_id, asset_id, "
                    "episode_id, prompt, revision_note, source_tool, "
                    "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (shot["id"], asset_id, shot["episode_id"], prompt,
                     revision_note, source_tool, now, now),
                )
            elif previous["asset_id"] == asset_id:
                conn.execute(
                    "UPDATE shot_image_metadata SET episode_id = ?, "
                    "updated_at = ? WHERE shot_id = ?",
                    (shot["episode_id"], now, shot["id"]),
                )
            else:
                conn.execute(
                    "UPDATE shot_image_metadata SET asset_id = ?, "
                    "episode_id = ?, prompt = ?, revision_note = ?, "
                    "source_tool = ?, created_at = ?, updated_at = ? "
                    "WHERE shot_id = ?",
                    (asset_id, shot["episode_id"], prompt, revision_note,
                     source_tool, now, now, shot["id"]),
                )
        payload = _shot_image_payload(
            project, conn, shot, _shot_meta_row(conn, shot["id"])
        )
        payload["selected_asset_id"] = payload["asset_id"]
        payload["selected_image"] = {
            key: value for key, value in payload.items()
        }
        return payload


def get_shot_image_metadata(project, shot_id=None, asset_id=None):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        if shot_id is not None:
            shot = canvas_shots._shot_row(conn, shot_id)
            meta_row = _shot_meta_row(conn, shot["id"])
            if meta_row is None:
                return {}
            if asset_id is not None and str(asset_id) != meta_row["asset_id"]:
                raise InvalidPublicAssetError("图片不是该镜头当前选择")
        elif asset_id is not None:
            if not isinstance(asset_id, str) or not asset_id:
                return {}
            meta_row = conn.execute(
                "SELECT * FROM shot_image_metadata WHERE asset_id = ? "
                "ORDER BY rowid DESC LIMIT 1",
                (asset_id,),
            ).fetchone()
            if meta_row is None:
                return {}
            shot = canvas_shots._shot_row(conn, meta_row["shot_id"])
        else:
            raise InvalidPublicAssetError("需要镜头 ID 或图片素材 ID")
        return _shot_image_payload(project, conn, shot, meta_row)


def update_shot_image_metadata(project, shot_id, fields=None,
                               asset_id=None, **kwargs):
    project = _project(project)
    if fields is None:
        updates = dict(kwargs)
    elif isinstance(fields, dict):
        updates = dict(fields)
        updates.update(kwargs)
    else:
        raise InvalidPublicAssetError("图片元数据必须是对象")
    expected_asset_id = asset_id
    if "asset_id" in updates:
        expected_asset_id = updates.pop("asset_id")
    unknown = set(updates) - set(METADATA_FIELDS)
    if unknown:
        raise InvalidPublicAssetError(
            "未知图片元数据: " + ", ".join(sorted(unknown))
        )
    validated = {
        name: _metadata_text(value, name) for name, value in updates.items()
    }
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        shot = canvas_shots._shot_row(conn, shot_id)
        meta_row = _shot_meta_row(conn, shot["id"])
        if meta_row is None:
            raise PublicAssetNotFoundError("镜头未选择主参考图")
        if (
            expected_asset_id is not None
            and str(expected_asset_id) != meta_row["asset_id"]
        ):
            raise InvalidPublicAssetError("图片不是该镜头当前选择")
        if validated:
            assignments = ", ".join(f"{name} = ?" for name in validated)
            with conn:
                conn.execute(
                    f"UPDATE shot_image_metadata SET {assignments}, "
                    "updated_at = ? WHERE shot_id = ?",
                    tuple(validated.values()) + (_now(), shot["id"]),
                )
        return _shot_image_payload(
            project, conn, shot, _shot_meta_row(conn, shot["id"])
        )


def list_public_asset_images(project, public_asset_id):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        owner = _public_row(conn, public_asset_id)
        payload = _asset_payload(project, conn, owner)
        images = []
        for row in conn.execute(
            "SELECT * FROM public_asset_images WHERE public_asset_id = ? "
            "ORDER BY rowid",
            (owner["id"],),
        ):
            image = _image_payload(project, conn, row, owner)
            image["thumbnail_url"] = (
                f"/media/{row['asset_id']}"
                if image["asset_type"] == "image" and image["available"]
                else None
            )
            images.append(image)
        payload["images"] = images
        return payload


def _shot_candidate_payload(project, conn, shot, asset_id, meta_row,
                            archive_row):
    info = canvas_shots._asset_info(project, conn, asset_id)
    selected = meta_row is not None and meta_row["asset_id"] == asset_id
    relative_path = info["relative_path"]
    available = bool(info["available"])
    thumbnail_url = None
    if info["asset_type"] == "image" and available:
        thumbnail_url = f"/media/{info['asset_id']}"
    original_filename = (
        (archive_row["original_filename"] or "")
        if archive_row is not None else ""
    )
    if not original_filename and relative_path:
        original_filename = relative_path.rsplit("/", 1)[-1]
    generated = conn.execute(
        "SELECT prompt, revision_note "
        "FROM shot_candidate_generation_metadata "
        "WHERE asset_id = ? AND shot_id = ?",
        (asset_id, shot["id"]),
    ).fetchone()
    if selected:
        source_tool = meta_row["source_tool"]
        created_at = meta_row["created_at"]
        prompt = meta_row["prompt"]
        revision_note = meta_row["revision_note"]
    else:
        source_tool = (
            archive_row["source_tool"] if archive_row is not None else ""
        )
        created_at = (
            archive_row["created_at"] if archive_row is not None else ""
        )
        prompt = generated["prompt"] if generated is not None else ""
        revision_note = (
            generated["revision_note"] if generated is not None else ""
        )
    return {
        "asset_id": asset_id,
        "id": asset_id,
        "shot_id": shot["id"],
        "episode_id": shot["episode_id"],
        "relative_path": relative_path,
        "asset_type": info["asset_type"],
        "suffix": info.get("suffix"),
        "available": available,
        "thumbnail_url": thumbnail_url,
        "original_filename": original_filename,
        "source_tool": source_tool,
        "prompt": prompt,
        "revision_note": revision_note,
        "created_at": created_at,
        "is_selected": selected,
    }


def list_shot_image_candidates(project, shot_id, episode=None):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        shot = canvas_shots._shot_row(conn, shot_id)
        if episode is not None:
            episode = canvas_shots._episode_arg(episode)
            if episode != shot["episode_id"]:
                raise InvalidPublicAssetError("分集与镜头不一致")
        meta_row = _shot_meta_row(conn, shot["id"])
        images = []
        seen = set()
        if canvas_archive._metadata_table_exists(conn):
            rows = conn.execute(
                "SELECT m.asset_id, m.original_filename, m.source_tool, "
                "m.created_at FROM archive_metadata AS m "
                "WHERE m.shot_id = ? AND m.episode = ? AND m.kind = 'image' "
                "ORDER BY m.rowid",
                (shot["id"], shot["episode_id"]),
            ).fetchall()
            for row in rows:
                asset_id = row["asset_id"]
                if asset_id in seen:
                    continue
                seen.add(asset_id)
                images.append(_shot_candidate_payload(
                    project, conn, shot, asset_id, meta_row, row))
        for take in conn.execute(
            "SELECT references_json FROM shot_takes "
            "WHERE shot_id = ? AND references_confirmed = 1",
            (shot["id"],),
        ):
            try:
                references = json.loads(take["references_json"] or "[]")
            except (TypeError, ValueError):
                continue
            for item in references:
                if not isinstance(item, dict):
                    continue
                asset_id = item.get("asset_id")
                if (
                    not isinstance(asset_id, str)
                    or not asset_id
                    or asset_id in seen
                    or _is_public_image(conn, asset_id)
                ):
                    continue
                info = canvas_shots._asset_info(project, conn, asset_id)
                if info["asset_type"] != "image":
                    continue
                seen.add(asset_id)
                images.append(_shot_candidate_payload(
                    project, conn, shot, asset_id, meta_row, None))
        if meta_row is not None and meta_row["asset_id"] not in seen:
            images.append(_shot_candidate_payload(
                project, conn, shot, meta_row["asset_id"], meta_row, None))
        return {
            "shot_id": shot["id"],
            "episode_id": shot["episode_id"],
            "selected_asset_id": (
                meta_row["asset_id"] if meta_row is not None else None
            ),
            "selected_image": (
                _shot_image_payload(project, conn, shot, meta_row)
                if meta_row is not None else None
            ),
            "images": images,
        }


def _selected_public_asset_ids(conn, shot_id):
    return [
        row["public_asset_id"]
        for row in conn.execute(
            "SELECT public_asset_id FROM shot_public_assets "
            "WHERE shot_id = ? ORDER BY position, rowid",
            (shot_id,),
        )
    ]


def _public_asset_thumbnail(project, conn, row):
    selected = row["selected_asset_id"]
    if not selected:
        return None, False
    info = canvas_shots._asset_info(project, conn, selected)
    if info["asset_type"] == "image" and info["available"]:
        return f"/media/{info['asset_id']}", True
    return None, False


def _shot_public_asset_item(project, conn, row, selected_ids, recommended):
    payload = _asset_payload(project, conn, row)
    thumbnail_url, thumbnail_available = _public_asset_thumbnail(
        project, conn, row
    )
    selected = row["id"] in selected_ids
    payload.update(
        {
            "thumbnail_url": thumbnail_url,
            "thumbnail_available": thumbnail_available,
            "is_selected": selected,
            "recommended": recommended,
            "position": (
                selected_ids.index(row["id"]) if selected else None
            ),
        }
    )
    return payload


def _shot_public_asset_result(project, conn, shot):
    selected_ids = _selected_public_asset_ids(conn, shot["id"])
    recommended = canvas_shots._matched_public_assets(project, conn, shot)
    items = []
    seen = set()
    for match in recommended:
        row = conn.execute(
            "SELECT * FROM public_assets WHERE id = ?", (match["id"],)
        ).fetchone()
        if row is None or row["id"] in seen:
            continue
        seen.add(row["id"])
        items.append(
            _shot_public_asset_item(project, conn, row, selected_ids, True)
        )
    for row in conn.execute("SELECT * FROM public_assets ORDER BY rowid"):
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        items.append(
            _shot_public_asset_item(project, conn, row, selected_ids, False)
        )
    return {
        "shot_id": shot["id"],
        "episode_id": shot["episode_id"],
        "selected_ids": selected_ids,
        "public_assets": items,
        "assets": items,
    }


def get_shot_public_asset_pool(project, shot_id, episode=None):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        shot = canvas_shots._shot_row(conn, shot_id)
        if episode is not None:
            episode = canvas_shots._episode_arg(episode)
            if episode != shot["episode_id"]:
                raise InvalidPublicAssetError("分集与镜头不一致")
        return _shot_public_asset_result(project, conn, shot)


def set_shot_public_asset_ids(project, shot_id, public_asset_ids,
                              episode=None):
    project = _project(project)
    if (
        isinstance(public_asset_ids, (str, bytes))
        or not isinstance(public_asset_ids, (list, tuple))
    ):
        raise InvalidPublicAssetError("公共素材选择必须是列表")
    ids = []
    seen = set()
    for value in public_asset_ids:
        if (
            not isinstance(value, str)
            or _PUBLIC_ASSET_ID_RE.fullmatch(value) is None
        ):
            raise InvalidPublicAssetError("公共素材 ID 必须是 UUID")
        if value in seen:
            raise InvalidPublicAssetError("公共素材 ID 不能重复")
        seen.add(value)
        ids.append(value)
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        shot = canvas_shots._shot_row(conn, shot_id)
        if episode is not None:
            episode = canvas_shots._episode_arg(episode)
            if episode != shot["episode_id"]:
                raise InvalidPublicAssetError("分集与镜头不一致")
        if ids:
            placeholders = ", ".join("?" for _ in ids)
            found = {
                row["id"]
                for row in conn.execute(
                    f"SELECT id FROM public_assets WHERE id IN "
                    f"({placeholders})",
                    ids,
                )
            }
            for public_asset_id in ids:
                if public_asset_id not in found:
                    raise PublicAssetNotFoundError(
                        f"公共素材不存在: {public_asset_id}"
                    )
        with conn:
            conn.execute(
                "DELETE FROM shot_public_assets WHERE shot_id = ?",
                (shot["id"],),
            )
            now = _now()
            for position, public_asset_id in enumerate(ids):
                conn.execute(
                    "INSERT INTO shot_public_assets(shot_id, public_asset_id, "
                    "position, created_at) VALUES (?, ?, ?, ?)",
                    (shot["id"], public_asset_id, position, now),
                )
        return _shot_public_asset_result(project, conn, shot)


def _split_character_names(value):
    if not isinstance(value, str):
        return []
    return [part.strip() for part in _NAME_SPLIT_RE.split(value) if part.strip()]


def extract_public_assets(project):
    project = _project(project)
    created_count = 0
    with canvas_project._open_db(project) as conn:
        _ensure_tables(conn)
        existing = {
            (row["category"], row["name"].casefold())
            for row in conn.execute(
                "SELECT category, name FROM public_assets"
            )
        }
        candidates = []
        for row in conn.execute(
            "SELECT characters, scene FROM shots WHERE is_deleted = 0 "
            "ORDER BY episode_id, order_index"
        ):
            for name in _split_character_names(row["characters"]):
                candidates.append(("character", name))
            scene = row["scene"]
            if isinstance(scene, str) and scene.strip():
                candidates.append(("scene", scene.strip()))
        with conn:
            for category, raw_name in candidates:
                try:
                    name = _name(raw_name)
                except canvas_project.CanvasError:
                    continue
                key = (category, name.casefold())
                if key in existing:
                    continue
                existing.add(key)
                conn.execute(
                    "INSERT INTO public_assets(id, category, name, "
                    "description, selected_asset_id, created_at) "
                    "VALUES (?, ?, ?, '', NULL, ?)",
                    (uuid.uuid4().hex, category, name, _now()),
                )
                created_count += 1
        rows = conn.execute(
            "SELECT * FROM public_assets ORDER BY rowid"
        ).fetchall()
        assets = [_asset_payload(project, conn, row) for row in rows]
    return {"created_count": created_count, "assets": assets}


list_assets = list_public_assets
create_asset = create_public_asset
update_asset = patch_public_asset
patch_asset = patch_public_asset
delete_asset = delete_public_asset
extract_assets = extract_public_assets
upload_asset = upload_public_asset
inbox_asset = inbox_public_asset
select_asset_image = select_public_asset_image
set_image_metadata = update_image_metadata
list_public_images = list_public_asset_images
select_shot_image_reference = select_shot_image
select_shot_main_image = select_shot_image
set_shot_image = select_shot_image
set_shot_main_image = select_shot_image
get_shot_metadata = get_shot_image_metadata
update_shot_metadata = update_shot_image_metadata
list_shot_images = list_shot_image_candidates
