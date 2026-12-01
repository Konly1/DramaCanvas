"""Local image-generation handoff queue (ticket 6 G2).

The queue stores immutable task snapshots and hands them to trusted local
providers.  The default provider is manual: it performs no network access.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import threading
from datetime import datetime, timezone

import canvas_archive
import canvas_assets
import canvas_project
import canvas_shots

TARGET_TYPES = ("public_asset", "shot_ref")
TASK_STATUSES = ("pending", "completed", "cancelled")
DEFAULT_PROVIDER = "manual"
MAX_TEXT_CHARS = 10000
_TASK_ID_RE = re.compile(r"\A(?:[Tt])?([0-9]+)\Z")
_QUEUE_LOCK = threading.RLock()


class GenerationError(canvas_project.CanvasError):
    pass


class GenerationTaskNotFoundError(GenerationError):
    pass


class GenerationTaskStateError(GenerationError):
    pass


class InvalidGenerationTaskError(GenerationError, ValueError):
    pass


class BaseImageProvider:
    """Trusted local provider hook.  Implementations must not block forever."""

    name = ""

    def dispatch(self, task):
        return {}


class ManualImageProvider(BaseImageProvider):
    name = DEFAULT_PROVIDER

    def dispatch(self, task):
        return {
            "provider": self.name,
            "mode": "manual",
            "dispatched": False,
        }


PROVIDERS = {DEFAULT_PROVIDER: ManualImageProvider()}
PROVIDER_REGISTRY = PROVIDERS


def register_provider(name, provider):
    """Register a trusted provider instance (configuration hook)."""
    if not isinstance(name, str) or not name.strip() or name != name.strip():
        raise InvalidGenerationTaskError("生成服务名称无效")
    if not callable(getattr(provider, "dispatch", None)):
        raise InvalidGenerationTaskError("生成服务必须实现 dispatch")
    PROVIDERS[name] = provider
    return provider


def configure_providers(providers=None):
    """Replace the registry from trusted local configuration."""
    if providers is None:
        providers = {}
    if not isinstance(providers, dict):
        raise InvalidGenerationTaskError("生成服务配置必须是映射")
    PROVIDERS.clear()
    PROVIDERS[DEFAULT_PROVIDER] = ManualImageProvider()
    for name, provider in providers.items():
        if name == DEFAULT_PROVIDER:
            continue
        register_provider(name, provider)
    return PROVIDERS


def _project(project):
    return canvas_project._coerce_project(project)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _text(value, label):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise InvalidGenerationTaskError(f"{label}必须是文本")
    if "\x00" in value:
        raise InvalidGenerationTaskError(f"{label}包含空字符")
    if len(value) > MAX_TEXT_CHARS:
        raise InvalidGenerationTaskError(f"{label}过长")
    return value


def _provider_name(value):
    if value is None or value == "":
        return DEFAULT_PROVIDER
    if not isinstance(value, str) or value != value.strip():
        raise InvalidGenerationTaskError("生成服务名称无效")
    if value not in PROVIDERS:
        raise InvalidGenerationTaskError(f"未知生成服务: {value}")
    return value


def _task_number(value):
    if isinstance(value, bool):
        raise GenerationTaskNotFoundError(f"生成任务不存在: {value}")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        match = _TASK_ID_RE.fullmatch(value.strip())
        if match is None:
            raise GenerationTaskNotFoundError(f"生成任务不存在: {value}")
        number = int(match.group(1))
    else:
        raise GenerationTaskNotFoundError(f"生成任务不存在: {value}")
    if number < 1:
        raise GenerationTaskNotFoundError(f"生成任务不存在: {value}")
    return number


def render_task_id(number):
    return f"T{int(number):03d}"


def _ensure_queue_table(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS generation_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            target_type TEXT NOT NULL
                CHECK (target_type IN ('public_asset', 'shot_ref')),
            target_id TEXT NOT NULL,
            episode_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'completed', 'cancelled')),
            prompt TEXT NOT NULL DEFAULT '',
            revision_note TEXT NOT NULL DEFAULT '',
            source_description TEXT NOT NULL DEFAULT '',
            snapshot_json TEXT NOT NULL DEFAULT '',
            result_json TEXT NOT NULL DEFAULT '',
            dispatch_json TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            completed_at TEXT,
            cancelled_at TEXT
        );
        CREATE INDEX IF NOT EXISTS generation_tasks_episode
            ON generation_tasks(episode_id, id);
        CREATE INDEX IF NOT EXISTS generation_tasks_status
            ON generation_tasks(status, id);
        CREATE INDEX IF NOT EXISTS generation_tasks_target
            ON generation_tasks(target_type, target_id, id);
        """
    )
    conn.commit()


def _begin(conn):
    conn.execute("BEGIN IMMEDIATE")


def _task_row(conn, task_ref):
    number = _task_number(task_ref)
    row = conn.execute(
        "SELECT * FROM generation_tasks WHERE id = ?", (number,)
    ).fetchone()
    if row is None:
        raise GenerationTaskNotFoundError(f"生成任务不存在: {task_ref}")
    return row


def _loads(value):
    if not value:
        return {}
    try:
        loaded = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _task_payload(conn, row):
    snapshot = _loads(row["snapshot_json"])
    result = _loads(row["result_json"])
    dispatch = _loads(row["dispatch_json"])
    public_id = render_task_id(row["id"])
    destination_dir = snapshot.get("destination_dir", "")
    selected_paths = snapshot.get("selected_paths", [])
    ref_asset_paths = (
        list(selected_paths) if isinstance(selected_paths, list) else []
    )
    handoff = snapshot.get("handoff", "")
    result_media_id = result.get("asset_id") if result else None
    payload = {
        "id": public_id,
        "task_id": public_id,
        "number": row["id"],
        "target_type": row["target_type"],
        "target_id": row["target_id"],
        "episode": row["episode_id"],
        "episode_id": row["episode_id"],
        "provider": row["provider"],
        "status": row["status"],
        "prompt": row["prompt"],
        "revision_note": row["revision_note"],
        "source_description": row["source_description"],
        "destination_dir": destination_dir,
        "target_dir": destination_dir,
        "selected_paths": selected_paths,
        "ref_asset_paths": ref_asset_paths,
        "references": snapshot.get("references", []),
        "handoff": handoff,
        "handoff_text": handoff,
        "snapshot": snapshot,
        "result": result or None,
        "result_media_id": result_media_id,
        "dispatch": dispatch or None,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "completed_at": row["completed_at"],
        "cancelled_at": row["cancelled_at"],
    }
    if row["status"] == "completed":
        for key in ("asset_id", "relative_path"):
            if key in result:
                payload[key] = result[key]
    return payload


def _selected_public_paths(project, conn, shot):
    references = []
    selected_paths = []
    selected_ids = canvas_assets._selected_public_asset_ids(conn, shot["id"])
    for position, public_asset_id in enumerate(selected_ids):
        public = conn.execute(
            "SELECT * FROM public_assets WHERE id = ?", (public_asset_id,)
        ).fetchone()
        if public is None:
            continue
        selected = public["selected_asset_id"]
        if not selected:
            continue
        info = canvas_shots._asset_info(project, conn, selected)
        if (
            info["asset_type"] != "image"
            or not info["available"]
            or not info["relative_path"]
        ):
            continue
        references.append(
            {
                "type": "public_asset_image",
                "asset_id": info["asset_id"],
                "public_asset_id": public["id"],
                "name": public["name"],
                "category": public["category"],
                "description": public["description"],
                "relative_path": info["relative_path"],
                "position": position,
            }
        )
        selected_paths.append(info["relative_path"])
    return references, selected_paths


def _target_snapshot(project, conn, target_type, target_id, episode,
                     source_description):
    if target_type not in TARGET_TYPES:
        raise InvalidGenerationTaskError(f"不支持的目标类型: {target_type}")
    if not isinstance(target_id, str) or not target_id.strip():
        raise InvalidGenerationTaskError("目标 ID 不能为空")
    target_id = target_id.strip()

    if target_type == "public_asset":
        public = canvas_assets._public_row(conn, target_id)
        category_dir = canvas_assets.CATEGORY_DIRS[public["category"]]
        destination_dir = "/".join(
            (canvas_assets.SHARED_DIR_NAME, category_dir, public["name"])
        )
        references = []
        selected_paths = []
        selected = public["selected_asset_id"]
        if selected:
            info = canvas_shots._asset_info(project, conn, selected)
            if (
                info["asset_type"] == "image"
                and info["available"]
                and info["relative_path"]
            ):
                references.append(
                    {
                        "type": "selected_image",
                        "asset_id": info["asset_id"],
                        "public_asset_id": public["id"],
                        "relative_path": info["relative_path"],
                        "position": 0,
                        "is_current": True,
                    }
                )
                selected_paths.append(info["relative_path"])
        target = {
            "name": public["name"],
            "category": public["category"],
            "description": public["description"],
            "selected_asset_id": selected,
        }
        description = (
            public["description"]
            if source_description is None else source_description
        )
        return {
            "destination_dir": destination_dir,
            "selected_paths": selected_paths,
            "references": references,
            "source_description": description,
            "target": target,
            "episode": canvas_shots._episode_arg(episode),
        }

    shot = canvas_shots._shot_row(conn, target_id)
    if episode is None:
        episode = shot["episode_id"]
    else:
        episode = canvas_shots._episode_arg(episode)
        if episode != shot["episode_id"]:
            raise InvalidGenerationTaskError("分集与镜头不一致")
    shot_number = canvas_archive._component(shot["shot_number"], "镜头编号")
    destination_dir = "/".join(
        (canvas_archive.IMAGE_DIR_NAME, shot["episode_id"], shot_number)
    )
    references, selected_paths = _selected_public_paths(project, conn, shot)
    target = {
        "title": shot["title"],
        "description": shot["description"],
        "shot_number": shot_number,
        "selected_asset_id": None,
    }
    meta = conn.execute(
        "SELECT asset_id FROM shot_image_metadata WHERE shot_id = ?",
        (shot["id"],),
    ).fetchone()
    if meta is not None:
        target["selected_asset_id"] = meta["asset_id"]
    description = (
        shot["description"]
        if source_description is None else source_description
    )
    return {
        "destination_dir": destination_dir,
        "selected_paths": selected_paths,
        "references": references,
        "source_description": description,
        "target": target,
        "episode": shot["episode_id"],
    }


def _handoff_text(task_id, target_type, target_id, target, episode, provider,
                  prompt, revision_note, source_description, destination_dir,
                  selected_paths):
    label = target.get("name") or target.get("title") or target_id
    kind = "公共素材" if target_type == "public_asset" else "镜头参考"
    lines = [
        f"生成任务 {task_id}",
        f"目标类型：{kind}",
        f"目标：{label} ({target_id})",
        f"分集：{episode}",
        f"生成服务：{provider}",
        "状态：pending",
        f"目标目录：{destination_dir}",
        f"来源描述：{source_description or '（无）'}",
        f"提示词：{prompt or '（无）'}",
        f"修改意见：{revision_note or '（无）'}",
        "参考图片：",
    ]
    if selected_paths:
        lines.extend(
            f"{index}. {path}" for index, path in enumerate(selected_paths, 1)
        )
    else:
        lines.append("（无可用参考图片）")
    lines.extend(
        (
            "",
            "完成方式：将成品放入目标目录并通过完成接口登记，"
            "或直接上传成片。",
        )
    )
    return "\n".join(lines)


def _dispatch(provider_name, task):
    provider = PROVIDERS.get(provider_name)
    if provider is None:
        return {
            "provider": provider_name,
            "dispatched": False,
            "error": "未知生成服务",
        }
    try:
        result = provider.dispatch(dict(task))
    except Exception as exc:  # A provider failure must leave the task pending.
        return {
            "provider": provider_name,
            "dispatched": False,
            "error": f"{type(exc).__name__}: {exc}",
        }
    if result is None:
        result = {}
    if not isinstance(result, dict):
        result = {"result": result}
    payload = {"provider": provider_name, "dispatched": True}
    payload.update(result)
    return payload


def create_task(project, target_type, target_id, provider=None, prompt="",
                revision_note="", source_description=None, episode=None):
    project = _project(project)
    prompt = _text(prompt, "提示词")
    revision_note = _text(revision_note, "修改意见")
    if source_description is not None:
        source_description = _text(source_description, "来源描述")
    provider_name = _provider_name(provider)

    with _QUEUE_LOCK:
        with canvas_project._open_db(project) as conn:
            canvas_shots._ensure_tables(conn)
            canvas_assets._ensure_tables(conn)
            _ensure_queue_table(conn)
            episode_arg = canvas_shots._episode_arg(episode)
            canvas_shots._require_episode(conn, episode_arg)
            target = _target_snapshot(
                project, conn, target_type, target_id, episode_arg,
                source_description,
            )
            episode_id = target["episode"]
            target_episode = canvas_shots._episode_arg(episode_id)
            if target_episode != episode_arg:
                raise InvalidGenerationTaskError("分集与目标不一致")
            canvas_shots._require_episode(conn, episode_id)
            canvas_archive._ensure_dirs(
                project,
                canvas_project._normalize_asset_parts(
                    target["destination_dir"]),
            )
            now = _now()
            with conn:
                cursor = conn.execute(
                    "INSERT INTO generation_tasks(target_type, target_id, "
                    "episode_id, provider, status, prompt, revision_note, "
                    "source_description, snapshot_json, result_json, "
                    "dispatch_json, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, '', '', '', ?, ?)",
                    (
                        target_type,
                        target_id,
                        episode_id,
                        provider_name,
                        prompt,
                        revision_note,
                        target["source_description"],
                        now,
                        now,
                    ),
                )
                number = cursor.lastrowid
                task_id = render_task_id(number)
                snapshot = {
                    "task_id": task_id,
                    "target_type": target_type,
                    "target_id": target_id,
                    "episode": episode_id,
                    "provider": provider_name,
                    "status": "pending",
                    "prompt": prompt,
                    "revision_note": revision_note,
                    "source_description": target["source_description"],
                    "destination_dir": target["destination_dir"],
                    "selected_paths": target["selected_paths"],
                    "references": target["references"],
                    "target": target["target"],
                    "handoff": _handoff_text(
                        task_id,
                        target_type,
                        target_id,
                        target["target"],
                        episode_id,
                        provider_name,
                        prompt,
                        revision_note,
                        target["source_description"],
                        target["destination_dir"],
                        target["selected_paths"],
                    ),
                }
                conn.execute(
                    "UPDATE generation_tasks SET snapshot_json = ? WHERE id = ?",
                    (json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
                     number),
                )
            row = _task_row(conn, number)
            payload = _task_payload(conn, row)
            dispatch = _dispatch(provider_name, payload)
            now = _now()
            with conn:
                conn.execute(
                    "UPDATE generation_tasks SET dispatch_json = ?, "
                    "updated_at = ? WHERE id = ?",
                    (json.dumps(dispatch, ensure_ascii=False, sort_keys=True),
                     now, number),
                )
            row = _task_row(conn, number)
            return _task_payload(conn, row)


def list_tasks(project, episode=None, status=None, target_type=None,
               target_id=None, provider=None):
    project = _project(project)
    clauses = []
    values = []
    if episode is not None and episode != "":
        clauses.append("episode_id = ?")
        values.append(canvas_shots._episode_arg(episode))
    if status is not None and status != "":
        if status not in TASK_STATUSES:
            raise InvalidGenerationTaskError(f"不支持的任务状态: {status}")
        clauses.append("status = ?")
        values.append(status)
    if target_type is not None and target_type != "":
        if target_type not in TARGET_TYPES:
            raise InvalidGenerationTaskError(f"不支持的目标类型: {target_type}")
        clauses.append("target_type = ?")
        values.append(target_type)
    if target_id is not None and target_id != "":
        if not isinstance(target_id, str):
            raise InvalidGenerationTaskError("目标 ID 必须是文本")
        clauses.append("target_id = ?")
        values.append(target_id)
    if provider is not None and provider != "":
        if not isinstance(provider, str):
            raise InvalidGenerationTaskError("生成服务名称无效")
        clauses.append("provider = ?")
        values.append(provider)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with canvas_project._open_db(project) as conn:
        canvas_shots._ensure_tables(conn)
        canvas_assets._ensure_tables(conn)
        _ensure_queue_table(conn)
        rows = conn.execute(
            "SELECT * FROM generation_tasks" + where + " ORDER BY id",
            values,
        ).fetchall()
        return [_task_payload(conn, row) for row in rows]


def get_task(project, task_ref):
    project = _project(project)
    with canvas_project._open_db(project) as conn:
        canvas_shots._ensure_tables(conn)
        canvas_assets._ensure_tables(conn)
        _ensure_queue_table(conn)
        return _task_payload(conn, _task_row(conn, task_ref))


def _check_episode(row, episode):
    if episode is None or episode == "":
        return
    if canvas_shots._episode_arg(episode) != row["episode_id"]:
        raise GenerationTaskStateError("当前分集与生成任务不一致")


def cancel_task(project, task_ref, episode=None):
    project = _project(project)
    with _QUEUE_LOCK:
        with canvas_project._open_db(project) as conn:
            canvas_shots._ensure_tables(conn)
            canvas_assets._ensure_tables(conn)
            _ensure_queue_table(conn)
            _begin(conn)
            try:
                row = _task_row(conn, task_ref)
                _check_episode(row, episode)
                if row["status"] == "completed":
                    raise GenerationTaskStateError("已完成任务不能取消")
                if row["status"] == "pending":
                    now = _now()
                    conn.execute(
                        "UPDATE generation_tasks SET status = 'cancelled', "
                        "updated_at = ?, cancelled_at = ? "
                        "WHERE id = ? AND status = 'pending'",
                        (now, now, row["id"]),
                    )
                conn.commit()
                row = _task_row(conn, row["id"])
                return _task_payload(conn, row)
            except BaseException:
                conn.rollback()
                raise


def _validated_image(filename):
    original_filename = canvas_archive._basename(filename)
    base = canvas_archive._sanitize_basename(filename)
    asset_type, suffix = canvas_project._asset_type_for(base)
    if asset_type != "image":
        raise canvas_project.UnsupportedAssetTypeError(
            f"生成任务只接受图片: {suffix}"
        )
    return original_filename, base, suffix


def _indexed(conn, relative_text):
    return conn.execute(
        "SELECT 1 FROM assets WHERE path_key = ?",
        (canvas_project._path_key(relative_text),),
    ).fetchone() is not None


def _lstat_regular(project, parts, label):
    current = project.root
    for index, part in enumerate(parts):
        current = current / part
        if not os.path.lexists(str(current)):
            raise canvas_project.InvalidAssetPathError(
                f"{label}不存在: {'/'.join(parts)}")
        info = canvas_archive._reject_link(current, label)
        if index == len(parts) - 1:
            if not stat.S_ISREG(info.st_mode):
                raise canvas_project.InvalidAssetPathError(
                    f"{label}不是普通文件")
        elif not stat.S_ISDIR(info.st_mode):
            raise canvas_project.InvalidAssetPathError(
                f"{label}路径不是文件夹")
    return current


def _target_file(project, conn, parts, destination_parts):
    if len(parts) != len(destination_parts) + 1:
        raise canvas_project.InvalidAssetPathError(
            "只能登记目标目录中的文件")
    parent = "/".join(parts[:-1])
    if canvas_project._path_key(parent) != canvas_project._path_key(
            "/".join(destination_parts)):
        raise canvas_project.InvalidAssetPathError(
            "文件不在任务目标目录中")
    source_path = _lstat_regular(project, parts, "目标文件")
    try:
        resolved = source_path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise canvas_project.InvalidAssetPathError("目标文件无法解析") from exc
    if not canvas_project._is_within(project.root, resolved):
        raise canvas_project.InvalidAssetPathError("目标文件超出项目根目录")
    try:
        relative = resolved.relative_to(project.root)
    except ValueError as exc:
        raise canvas_project.InvalidAssetPathError(
            "目标文件超出项目根目录") from exc
    if relative.parts and relative.parts[0] == canvas_project.INDEX_DIR_NAME:
        raise canvas_project.InvalidAssetPathError("索引目录中的文件不能登记")
    if canvas_project._path_key(relative.as_posix()) != canvas_project._path_key(
            "/".join(parts)):
        raise canvas_project.InvalidAssetPathError("目标文件不能是链接别名")
    relative_text = relative.as_posix()
    if _indexed(conn, relative_text):
        raise GenerationTaskStateError("目标文件已登记")
    return source_path, relative_text


def _record_completion(project, conn, snapshot, relative_text,
                       original_filename, suffix, source_tool):
    target_type = snapshot.get("target_type")
    target_id = snapshot.get("target_id")
    episode_id = snapshot.get("episode")
    if target_type == "public_asset":
        public = canvas_assets._public_row(conn, target_id)
        asset_id = canvas_assets._insert_asset(conn, relative_text, suffix)
        canvas_assets._insert_image(
            conn,
            public["id"],
            asset_id,
            source_tool,
            snapshot.get("prompt", ""),
            snapshot.get("revision_note", ""),
        )
        owner = canvas_assets._public_row(conn, public["id"])
        return {
            "asset_id": asset_id,
            "id": asset_id,
            "public_asset_id": public["id"],
            "target_type": target_type,
            "target_id": public["id"],
            "episode": episode_id,
            "relative_path": relative_text,
            "asset_type": "image",
            "suffix": suffix,
            "original_filename": original_filename,
            "source_tool": source_tool,
            "selected_asset_id": owner["selected_asset_id"],
        }
    if target_type == "shot_ref":
        canvas_archive._ensure_metadata_table(conn)
        asset_id, _created_at = canvas_archive._insert_archive(
            conn,
            relative_text,
            "image",
            suffix,
            target_id,
            episode_id,
            source_tool,
            original_filename,
            "image",
        )
        conn.execute(
            "INSERT OR REPLACE INTO shot_candidate_generation_metadata("
            "asset_id, shot_id, prompt, revision_note) VALUES (?, ?, ?, ?)",
            (asset_id, target_id, snapshot.get("prompt", ""),
             snapshot.get("revision_note", "")),
        )
        return {
            "asset_id": asset_id,
            "id": asset_id,
            "shot_id": target_id,
            "target_type": target_type,
            "target_id": target_id,
            "episode": episode_id,
            "relative_path": relative_text,
            "asset_type": "image",
            "suffix": suffix,
            "kind": "image",
            "original_filename": original_filename,
            "source_tool": source_tool,
        }
    raise InvalidGenerationTaskError("生成任务快照无效")


def _complete_status(conn, number, result):
    now = _now()
    updated = conn.execute(
        "UPDATE generation_tasks SET status = 'completed', result_json = ?, "
        "updated_at = ?, completed_at = ? "
        "WHERE id = ? AND status = 'pending'",
        (json.dumps(result, ensure_ascii=False, sort_keys=True),
         now, now, number),
    ).rowcount
    if updated != 1:
        raise GenerationTaskStateError("生成任务状态已变化")


def _remove_inbox_source(source_path, signature):
    try:
        current = canvas_archive._reject_link(source_path, "待归类源")
    except canvas_archive.ArchiveError as exc:
        return f"完成已登记，但无法确认待归类源状态，已保留源文件: {exc}"
    if not stat.S_ISREG(current.st_mode):
        return "完成已登记，但待归类源已不是普通文件，已保留源文件"
    if canvas_archive._source_signature(current) != signature:
        return "完成已登记，但待归类源在登记过程中已变化，已保留源文件"
    try:
        os.unlink(str(source_path))
    except OSError as exc:
        return f"完成已登记，但无法删除待归类源文件: {exc}"
    return None


def _complete_in_transaction(project, conn, row, snapshot, relative_path,
                             source_tool, write_upload=None):
    destination_parts = canvas_project._normalize_asset_parts(
        snapshot["destination_dir"])
    directory = canvas_archive._ensure_dirs(project, destination_parts)
    destination = None
    source_path = None
    source_signature = None
    moved_from_inbox = False
    result = None

    try:
        if write_upload is not None:
            filename, stream, size = write_upload
            original_filename, base, suffix = _validated_image(filename)
            destination, relative_text, fd = canvas_archive._create_destination(
                project, conn, directory, base)
            try:
                try:
                    canvas_archive._stream_exact(stream, fd, size)
                finally:
                    os.close(fd)
            except BaseException:
                canvas_archive._safe_remove(destination)
                raise
            result = _record_completion(
                project, conn, snapshot, relative_text, original_filename,
                suffix, source_tool)
        else:
            parts = canvas_project._normalize_asset_parts(relative_path)
            if parts[0] == canvas_project.PENDING_DIR_NAME:
                source_path, source_relative = canvas_archive._pending_source(
                    project, relative_path)
                if _indexed(conn, source_relative):
                    raise GenerationTaskStateError("待归类源文件已登记")
                original_filename, base, suffix = _validated_image(
                    source_path.name)
                source_info = canvas_archive._reject_link(
                    source_path, "待归类源")
                if not stat.S_ISREG(source_info.st_mode):
                    raise canvas_project.InvalidAssetPathError(
                        "待归类源不是普通文件")
                source_signature = canvas_archive._source_signature(source_info)
                destination, relative_text, fd = canvas_archive._create_destination(
                    project, conn, directory, base)
                source_fd = None
                try:
                    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
                    try:
                        if hasattr(os, "O_NOFOLLOW"):
                            flags |= os.O_NOFOLLOW
                        source_fd = os.open(str(source_path), flags)
                    except OSError as exc:
                        raise canvas_project.InvalidAssetPathError(
                            f"无法打开待归类文件: {source_path}") from exc
                    try:
                        info = os.fstat(source_fd)
                        if not stat.S_ISREG(info.st_mode):
                            raise canvas_project.InvalidAssetPathError(
                                "待归类源不是普通文件")
                        if canvas_archive._source_signature(
                                info) != source_signature:
                            raise canvas_project.InvalidAssetPathError(
                                "待归类源在登记过程中已变化")
                        size = canvas_archive._validate_size(info.st_size)
                        with os.fdopen(
                                source_fd, "rb", closefd=False) as source_stream:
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
                    canvas_archive._verify_source(
                        source_path, source_signature)
                except BaseException:
                    canvas_archive._safe_remove(destination)
                    raise
                moved_from_inbox = True
                result = _record_completion(
                    project, conn, snapshot, relative_text, original_filename,
                    suffix, source_tool)
            else:
                source_path, relative_text = _target_file(
                    project, conn, parts, destination_parts)
                original_filename, _base, suffix = _validated_image(
                    source_path.name)
                result = _record_completion(
                    project, conn, snapshot, relative_text,
                    original_filename, suffix, source_tool)
        _complete_status(conn, row["id"], result)
        conn.commit()
    except BaseException:
        conn.rollback()
        if destination is not None:
            canvas_archive._safe_remove(destination)
        raise

    if moved_from_inbox:
        warning = _remove_inbox_source(source_path, source_signature)
        if warning is None:
            result["source_removed"] = True
        else:
            result["source_removed"] = False
            result["warning"] = warning
        try:
            with conn:
                conn.execute(
                    "UPDATE generation_tasks SET result_json = ? WHERE id = ?",
                    (json.dumps(result, ensure_ascii=False, sort_keys=True),
                     row["id"]),
                )
        except sqlite3.Error:
            pass
    return result


def complete_task(project, task_ref, relative_path, source_tool=None,
                  episode=None):
    project = _project(project)
    with _QUEUE_LOCK:
        with canvas_project._open_db(project) as conn:
            canvas_shots._ensure_tables(conn)
            canvas_assets._ensure_tables(conn)
            _ensure_queue_table(conn)
            _begin(conn)
            try:
                row = _task_row(conn, task_ref)
                _check_episode(row, episode)
                if row["status"] == "completed":
                    payload = _task_payload(conn, row)
                    conn.rollback()
                    return payload
                if row["status"] == "cancelled":
                    raise GenerationTaskStateError("已取消任务不能完成")
                snapshot = _loads(row["snapshot_json"])
                if not snapshot:
                    raise InvalidGenerationTaskError("生成任务快照无效")
                if not isinstance(relative_path, str) or not relative_path.strip():
                    raise InvalidGenerationTaskError("完成登记需要相对路径")
                effective_tool = (
                    row["provider"]
                    if source_tool is None else _text(source_tool, "来源工具")
                )
                _complete_in_transaction(
                    project, conn, row, snapshot, relative_path,
                    effective_tool)
                return _task_payload(conn, _task_row(conn, row["id"]))
            except BaseException:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
                raise


def complete_upload(project, task_ref, filename, stream, size,
                    source_tool=None, episode=None):
    project = _project(project)
    with _QUEUE_LOCK:
        with canvas_project._open_db(project) as conn:
            canvas_shots._ensure_tables(conn)
            canvas_assets._ensure_tables(conn)
            _ensure_queue_table(conn)
            _begin(conn)
            try:
                row = _task_row(conn, task_ref)
                _check_episode(row, episode)
                if row["status"] == "completed":
                    payload = _task_payload(conn, row)
                    conn.rollback()
                    return payload
                if row["status"] == "cancelled":
                    raise GenerationTaskStateError("已取消任务不能完成")
                snapshot = _loads(row["snapshot_json"])
                if not snapshot:
                    raise InvalidGenerationTaskError("生成任务快照无效")
                size = canvas_archive._validate_size(size)
                _validated_image(filename)
                if not hasattr(stream, "read"):
                    raise InvalidGenerationTaskError("文件流不可读取")
                effective_tool = (
                    row["provider"]
                    if source_tool is None else _text(source_tool, "来源工具")
                )
                _complete_in_transaction(
                    project, conn, row, snapshot, None, effective_tool,
                    write_upload=(filename, stream, size))
                return _task_payload(conn, _task_row(conn, row["id"]))
            except BaseException:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
                raise


set_provider = register_provider
set_providers = configure_providers
list_generation_tasks = list_tasks
get_generation_task = get_task
create_generation_task = create_task
cancel_generation_task = cancel_task
complete_generation_task = complete_task
upload_generation_task = complete_upload
