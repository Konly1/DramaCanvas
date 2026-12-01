"""Shot and candidate workflow with selection history (ticket B)."""

import json
import math
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

from canvas_project import (
    AssetNotFoundError,
    CanvasError,
    Project,
    _open_db,
    _resolve_registered,
    open_project,
)

_UNSET = object()

DEFAULT_EPISODE = "EP01"

SHOT_SIZES = ("空", "大远景", "远景", "全景", "中景", "近景", "特写", "大特写")
CAMERA_MOVES = ("空", "固定", "推", "拉", "摇", "移", "跟", "升降", "手持", "其他")

STORYBOARD_EXTRA_FIELDS = (
    "characters",
    "scene",
    "narration",
    "audio_bgm",
    "notes",
)
STORYBOARD_PATCH_FIELDS = (
    "description",
    "shot_size",
    "camera_move",
    "planned_duration",
) + STORYBOARD_EXTRA_FIELDS

_NUMBER_PREFIX_RE = re.compile(
    r"^\s*(?:镜头\s*)?(\d+)([A-Za-z]*)(?![A-Za-z0-9])"
)
_EPISODE_ID_RE = re.compile(r"\AEP[0-9]{2,4}\Z")
_PUBLIC_NAME_SPLIT_RE = re.compile(r"[,，、/／\s]+")


class ShotError(CanvasError):
    """Base error for shot workflow operations."""


class ShotNotFoundError(ShotError):
    pass


class TakeNotFoundError(ShotError):
    pass


class InvalidShotError(ShotError, ValueError):
    pass


class InvalidRelationError(InvalidShotError):
    pass


class InvalidMediaTypeError(InvalidShotError):
    pass


class LockedTakeError(ShotError):
    pass


class CrossShotError(InvalidRelationError):
    pass


class InvalidEpisodeError(InvalidShotError):
    pass


class EpisodeNotFoundError(ShotError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _as_project(project):
    if isinstance(project, Project):
        return project
    return open_project(project)


def _episode_id(value):
    if not isinstance(value, str) or _EPISODE_ID_RE.fullmatch(value) is None:
        raise InvalidEpisodeError(
            "分集 ID 必须形如 EP01（EP + 2-4 位 ASCII 数字）"
        )
    return value


def _episode_arg(value):
    return DEFAULT_EPISODE if value is None else _episode_id(value)


def _require_episode(conn, episode_id):
    row = conn.execute(
        "SELECT id FROM episodes WHERE id = ?", (episode_id,)
    ).fetchone()
    if row is None:
        raise EpisodeNotFoundError(f"分集 ID 不存在: {episode_id}")
    return row["id"]


def _number_from_title(title):
    if not isinstance(title, str):
        return None
    match = _NUMBER_PREFIX_RE.match(title)
    if match is None:
        return None
    return f"{int(match.group(1)):03d}{match.group(2).upper()}"


def _next_suffix(suffix):
    letters = list(suffix.upper())
    index = len(letters) - 1
    while index >= 0 and letters[index] == "Z":
        letters[index] = "A"
        index -= 1
    if index < 0:
        return "A" + "".join(letters)
    letters[index] = chr(ord(letters[index]) + 1)
    return "".join(letters)


def _first_free_number(base, reserved):
    candidate = base
    suffix = ""
    while candidate.upper() in reserved:
        suffix = _next_suffix(suffix)
        candidate = f"{base}{suffix}"
    return candidate


def _reserved_numbers(conn, episode_id):
    return {
        row["shot_number"].upper()
        for row in conn.execute(
            "SELECT shot_number FROM shots WHERE episode_id = ?", (episode_id,)
        )
        if row["shot_number"]
    }


def _number_base(shot_number, fallback):
    match = re.match(r"^(\d+)", str(shot_number or ""))
    if match is not None:
        return match.group(1)
    return f"{fallback:03d}"


def _is_suffix_member(shot_number, base):
    if not isinstance(shot_number, str) or not shot_number.startswith(base):
        return False
    suffix = shot_number[len(base):]
    return bool(suffix) and suffix.isascii() and suffix.isalpha()


def _backfill_shot_numbers(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        episodes = [
            row["episode_id"]
            for row in conn.execute(
                "SELECT DISTINCT episode_id FROM shots ORDER BY episode_id"
            )
        ]
        changed = False
        for episode_id in episodes:
            rows = conn.execute(
                "SELECT id, title, order_index, shot_number FROM shots "
                "WHERE episode_id = ? ORDER BY order_index",
                (episode_id,),
            ).fetchall()
            reserved = {
                row["shot_number"].upper()
                for row in rows
                if row["shot_number"]
            }
            for row in rows:
                if row["shot_number"]:
                    continue
                number = _number_from_title(row["title"])
                if number is None or number.upper() in reserved:
                    number = _first_free_number(
                        f"{row['order_index']:03d}", reserved
                    )
                reserved.add(number.upper())
                conn.execute(
                    "UPDATE shots SET shot_number = ? WHERE id = ?",
                    (number, row["id"]),
                )
                changed = True
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return changed


def _index_columns(conn, name):
    quoted = name.replace('"', '""')
    return [
        row[2]
        for row in conn.execute(f'PRAGMA index_info("{quoted}")')
    ]


def _drop_global_shot_number_indexes(conn):
    for row in conn.execute("PRAGMA index_list(shots)").fetchall():
        name, unique, origin = row[1], row[2], row[3]
        if not unique or origin != "c":
            continue
        if _index_columns(conn, name) == ["shot_number"]:
            quoted = name.replace('"', '""')
            conn.execute(f'DROP INDEX "{quoted}"')


def _needs_shots_rebuild(conn, original_columns):
    if "episode_id" not in original_columns:
        return True
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'shots'"
    ).fetchone()
    compact = "".join((row[0] or "").lower().split()) if row else ""
    return (
        "unique(episode_id,order_index)" not in compact
        or "order_indexintegernotnullunique" in compact
    )


def _migrate_episode_scope(conn, original_columns):
    """Atomically add episodes and rebuild only the legacy shots table."""
    rebuild = _needs_shots_rebuild(conn, original_columns)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS episodes ("
            "id TEXT PRIMARY KEY, created_at TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO episodes(id, created_at) VALUES (?, ?)",
            (DEFAULT_EPISODE, _now()),
        )
        if rebuild:
            conn.execute("DROP TABLE IF EXISTS shots_episode_new")
            conn.execute(
                "CREATE TABLE shots_episode_new ("
                "id TEXT PRIMARY KEY, "
                "episode_id TEXT NOT NULL DEFAULT 'EP01', "
                "title TEXT NOT NULL, "
                "description TEXT NOT NULL DEFAULT '', "
                "shot_number TEXT, "
                "order_index INTEGER NOT NULL, "
                "shot_size TEXT NOT NULL DEFAULT '', "
                "camera_move TEXT NOT NULL DEFAULT '', "
                "planned_duration REAL, "
                "is_deleted INTEGER NOT NULL DEFAULT 0, "
                "created_at TEXT NOT NULL, "
                "UNIQUE (episode_id, order_index))"
            )
            conn.execute(
                "INSERT INTO shots_episode_new (id, episode_id, title, "
                "description, shot_number, order_index, shot_size, "
                "camera_move, planned_duration, is_deleted, created_at) "
                "SELECT id, episode_id, title, description, shot_number, "
                "order_index, shot_size, camera_move, planned_duration, "
                "is_deleted, created_at FROM shots"
            )
            conn.execute("DROP TABLE shots")
            conn.execute(
                "ALTER TABLE shots_episode_new RENAME TO shots"
            )
        else:
            _drop_global_shot_number_indexes(conn)
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "shots_episode_shot_number_unique "
            "ON shots(episode_id, shot_number)"
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _ensure_tables(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS episodes (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            script_text TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS shots (
            id TEXT PRIMARY KEY,
            episode_id TEXT NOT NULL DEFAULT 'EP01',
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            shot_number TEXT,
            order_index INTEGER NOT NULL,
            shot_size TEXT NOT NULL DEFAULT '',
            camera_move TEXT NOT NULL DEFAULT '',
            planned_duration REAL,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            UNIQUE (episode_id, order_index)
        );
        CREATE TABLE IF NOT EXISTS shot_takes (
            id TEXT PRIMARY KEY,
            shot_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            status TEXT NOT NULL,
            parent_take_id TEXT,
            prompt TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            duration REAL,
            batch TEXT NOT NULL DEFAULT '',
            video_asset_id TEXT,
            references_json TEXT NOT NULL DEFAULT '[]',
            references_confirmed INTEGER NOT NULL DEFAULT 0,
            snapshot_json TEXT,
            review_decision TEXT,
            review_note TEXT,
            review_updated_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (shot_id, version)
        );
        CREATE TABLE IF NOT EXISTS shot_edit_state (
            shot_id TEXT PRIMARY KEY,
            edit_take_id TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS delivery_snapshots (
            id TEXT PRIMARY KEY,
            episode_id TEXT NOT NULL DEFAULT 'EP01',
            version INTEGER NOT NULL UNIQUE,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        """
    )
    conn.commit()
    original_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(shots)")
    }
    additions = (
        ("episode_id",
         "ALTER TABLE shots ADD COLUMN episode_id TEXT NOT NULL DEFAULT 'EP01'"),
        ("shot_number", "ALTER TABLE shots ADD COLUMN shot_number TEXT"),
        ("description",
         "ALTER TABLE shots ADD COLUMN description TEXT NOT NULL DEFAULT ''"),
        ("is_deleted",
         "ALTER TABLE shots ADD COLUMN is_deleted INTEGER NOT NULL DEFAULT 0"),
        ("shot_size",
         "ALTER TABLE shots ADD COLUMN shot_size TEXT NOT NULL DEFAULT ''"),
        ("camera_move",
         "ALTER TABLE shots ADD COLUMN camera_move TEXT NOT NULL DEFAULT ''"),
        ("planned_duration",
         "ALTER TABLE shots ADD COLUMN planned_duration REAL"),
    )
    for name, statement in additions:
        if name not in original_columns:
            conn.execute(statement)
    snapshot_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(delivery_snapshots)")
    }
    if "episode_id" not in snapshot_columns:
        conn.execute(
            "ALTER TABLE delivery_snapshots ADD COLUMN episode_id TEXT "
            "NOT NULL DEFAULT 'EP01'"
        )
    conn.commit()
    _migrate_episode_scope(conn, original_columns)
    _backfill_shot_numbers(conn)
    _ensure_storyboard_columns(conn)


def _ensure_storyboard_columns(conn):
    """Add storyboard fields after any legacy rebuild, then keep them in sync."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        columns = {
            row[1] for row in conn.execute("PRAGMA table_info(shots)")
        }
        for name in STORYBOARD_EXTRA_FIELDS:
            if name not in columns:
                conn.execute(
                    f"ALTER TABLE shots ADD COLUMN {name} TEXT NOT NULL "
                    "DEFAULT ''"
                )
        if "sort_order" not in columns:
            conn.execute("ALTER TABLE shots ADD COLUMN sort_order INTEGER")
        conn.execute(
            "UPDATE shots SET sort_order = order_index "
            "WHERE sort_order IS NULL OR sort_order != order_index"
        )
        episode_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(episodes)")
        }
        if "script_text" not in episode_columns:
            conn.execute(
                "ALTER TABLE episodes ADD COLUMN script_text TEXT NOT NULL "
                "DEFAULT ''"
            )
        conn.execute(
            "CREATE TRIGGER IF NOT EXISTS shots_sort_order_after_insert "
            "AFTER INSERT ON shots "
            "WHEN NEW.sort_order IS NULL OR NEW.sort_order != NEW.order_index "
            "BEGIN UPDATE shots SET sort_order = NEW.order_index "
            "WHERE id = NEW.id; END"
        )
        conn.execute(
            "CREATE TRIGGER IF NOT EXISTS shots_sort_order_after_order_update "
            "AFTER UPDATE OF order_index ON shots "
            "WHEN NEW.sort_order IS NULL OR NEW.sort_order != NEW.order_index "
            "BEGIN UPDATE shots SET sort_order = NEW.order_index "
            "WHERE id = NEW.id; END"
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _text(value, label, allow_empty=False):
    if not isinstance(value, str):
        raise InvalidShotError(f"{label}必须是文本")
    if not allow_empty and not value.strip():
        raise InvalidShotError(f"{label}不能为空")
    return value


def _opt_text(value, label):
    return "" if value is None else _text(value, label, allow_empty=True)


def _description(value):
    text = _text(value, "镜头描述", allow_empty=True)
    if len(text) > 10000:
        raise InvalidShotError("镜头描述不能超过 10000 个字符")
    return text


def _duration(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise InvalidShotError("时长必须是非负数")
    return float(value)


def _choice(value, label, choices):
    if not isinstance(value, str) or value not in choices:
        raise InvalidShotError(f"{label}必须是以下之一: {'/'.join(choices)}")
    return value


def _shot_size(value):
    return _choice(value, "景别", SHOT_SIZES)


def _camera_move(value):
    return _choice(value, "运镜", CAMERA_MOVES)


def _planned_duration(value):
    if value is None:
        return None
    if isinstance(value, bool):
        raise InvalidShotError("计划时长必须是整数秒")
    if isinstance(value, int):
        number = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise InvalidShotError("计划时长必须是整数秒")
        number = int(value)
    else:
        raise InvalidShotError("计划时长必须是整数秒")
    if number < 1 or number > 3600:
        raise InvalidShotError("计划时长必须是 1 到 3600 之间的整数秒")
    return number


def _storyboard_text(value, label):
    text = _text(value, label, allow_empty=True)
    if len(text) > 10000:
        raise InvalidShotError(f"{label}不能超过 10000 个字符")
    return text


_STORYBOARD_VALIDATORS = {
    "description": _description,
    "shot_size": _shot_size,
    "camera_move": _camera_move,
    "planned_duration": _planned_duration,
    "characters": lambda value: _storyboard_text(value, "角色"),
    "scene": lambda value: _storyboard_text(value, "场景"),
    "narration": lambda value: _storyboard_text(value, "旁白"),
    "audio_bgm": lambda value: _storyboard_text(value, "音乐"),
    "notes": lambda value: _storyboard_text(value, "备注"),
}


def _storyboard_updates(fields):
    if not isinstance(fields, dict):
        raise InvalidShotError("分镜字段必须是对象")
    unknown = set(fields) - set(STORYBOARD_PATCH_FIELDS)
    if unknown:
        raise InvalidShotError(
            "未知分镜字段: " + ", ".join(sorted(unknown))
        )
    updates = {}
    for name in STORYBOARD_PATCH_FIELDS:
        if name in fields:
            updates[name] = _STORYBOARD_VALIDATORS[name](fields[name])
    return updates


def update_storyboard_fields(conn, shot_id, fields):
    """Validate and apply a partial storyboard update on an open connection."""
    updates = _storyboard_updates(fields)
    if updates:
        assignments = ", ".join(f"{name} = ?" for name in updates)
        conn.execute(
            f"UPDATE shots SET {assignments} WHERE id = ?",
            tuple(updates.values()) + (shot_id,),
        )
    return {"shot_id": shot_id, **updates}


def _normalize_refs(references):
    if references is None:
        return []
    if not isinstance(references, (list, tuple)):
        raise InvalidRelationError("参考素材必须是列表")
    result = []
    for item in references:
        if isinstance(item, dict):
            asset_id = item.get("asset_id", item.get("id"))
            role = item.get("role", "reference")
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            asset_id, role = item
        elif isinstance(item, str):
            asset_id, role = item, "reference"
        else:
            raise InvalidRelationError("参考素材条目无效")
        result.append((_text(asset_id, "素材 ID"), _text(role, "参考角色")))
    return [{"asset_id": asset_id, "role": role} for asset_id, role in result]


def _load_refs(row):
    try:
        value = json.loads(row["references_json"] or "[]")
    except (TypeError, ValueError):
        return []
    return [item for item in value if isinstance(item, dict)]


def _asset_info(project, conn, asset_id):
    row = conn.execute(
        "SELECT id, relative_path, asset_type, suffix FROM assets WHERE id = ?",
        (str(asset_id),),
    ).fetchone()
    if row is None:
        return {
            "asset_id": str(asset_id),
            "relative_path": None,
            "asset_type": None,
            "available": False,
        }
    try:
        _resolve_registered(project, row["relative_path"])
        available = True
    except CanvasError:
        available = False
    return {
        "asset_id": row["id"],
        "relative_path": row["relative_path"],
        "asset_type": row["asset_type"],
        "suffix": row["suffix"],
        "available": available,
    }


def _validate_refs(conn, references):
    for item in references:
        row = conn.execute(
            "SELECT asset_type FROM assets WHERE id = ?", (item["asset_id"],)
        ).fetchone()
        if row is None:
            raise AssetNotFoundError(f"素材 ID 不存在: {item['asset_id']}")
        if row["asset_type"] != "image":
            raise InvalidMediaTypeError("参考素材必须是已索引的图片")


def _shot_row(conn, shot_id):
    shot_id = _text(shot_id, "镜头 ID")
    row = conn.execute(
        "SELECT * FROM shots WHERE id = ? AND is_deleted = 0", (shot_id,)
    ).fetchone()
    if row is None:
        raise ShotNotFoundError(f"镜头 ID 不存在: {shot_id}")
    return row


def _take_row(conn, shot_id, take_id):
    take_id = _text(take_id, "版本 ID")
    row = conn.execute("SELECT * FROM shot_takes WHERE id = ?", (take_id,)).fetchone()
    if row is None:
        raise TakeNotFoundError(f"版本 ID 不存在: {take_id}")
    if row["shot_id"] != shot_id:
        raise CrossShotError("版本不属于该镜头，不能跨镜头引用")
    return row


def _take_payload(project, conn, row):
    references = []
    for position, item in enumerate(_load_refs(row)):
        info = _asset_info(project, conn, item.get("asset_id"))
        references.append(
            {
                "position": position,
                "asset_id": item.get("asset_id"),
                "role": item.get("role", "reference"),
                "relative_path": info["relative_path"],
                "asset_type": info["asset_type"],
                "available": info["available"],
            }
        )
    video = None
    if row["video_asset_id"] is not None:
        video = _asset_info(project, conn, row["video_asset_id"])
    review = None
    if (
        row["review_decision"] is not None
        or row["review_note"] is not None
        or row["review_updated_at"] is not None
    ):
        review = {
            "decision": row["review_decision"],
            "note": row["review_note"],
            "updated_at": row["review_updated_at"],
        }
    snapshot = None
    if row["snapshot_json"]:
        try:
            snapshot = json.loads(row["snapshot_json"])
        except ValueError:
            snapshot = None
    return {
        "id": row["id"],
        "shot_id": row["shot_id"],
        "version": row["version"],
        "status": row["status"],
        "locked": row["status"] == "attached",
        "parent_take_id": row["parent_take_id"],
        "prompt": row["prompt"],
        "model": row["model"],
        "duration": row["duration"],
        "batch": row["batch"],
        "video_asset_id": row["video_asset_id"],
        "video": video,
        "references": references,
        "references_confirmed": bool(row["references_confirmed"]),
        "references_status": (
            "confirmed" if row["references_confirmed"] else "unconfirmed"
        ),
        "snapshot": snapshot,
        "review": review,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _latest_delivery(conn, episode_id):
    row = conn.execute(
        "SELECT * FROM delivery_snapshots WHERE episode_id = ? "
        "ORDER BY version DESC LIMIT 1",
        (episode_id,),
    ).fetchone()
    if row is None:
        return None
    payload = json.loads(row["payload_json"])
    return {
        "id": row["id"],
        "episode_id": row["episode_id"],
        "version": row["version"],
        "note": row["note"],
        "created_at": row["created_at"],
        **payload,
    }


def _matched_public_assets(project, conn, row):
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND name = 'public_assets'"
    ).fetchone() is None:
        return []
    pairs = []
    characters = row["characters"] or ""
    for name in _PUBLIC_NAME_SPLIT_RE.split(characters):
        name = name.strip()
        if name:
            pairs.append(("character", name))
    scene = (row["scene"] or "").strip()
    if scene:
        pairs.append(("scene", scene))
    results = []
    seen = set()
    for category, name in pairs:
        for public in conn.execute(
            "SELECT * FROM public_assets WHERE category = ? "
            "AND name = ? COLLATE NOCASE ORDER BY rowid",
            (category, name),
        ):
            if public["id"] in seen:
                continue
            seen.add(public["id"])
            selected = public["selected_asset_id"]
            thumbnail_url = None
            if selected:
                info = _asset_info(project, conn, selected)
                if info["asset_type"] == "image" and info["available"]:
                    thumbnail_url = f"/media/{info['asset_id']}"
            results.append(
                {
                    "id": public["id"],
                    "category": public["category"],
                    "name": public["name"],
                    "description": public["description"],
                    "selected_asset_id": selected,
                    "thumbnail_url": thumbnail_url,
                }
            )
    return results


def _selected_shot_image(project, conn, row):
    meta = conn.execute(
        "SELECT * FROM shot_image_metadata WHERE shot_id = ?", (row["id"],)
    ).fetchone()
    if meta is None:
        return None
    info = _asset_info(project, conn, meta["asset_id"])
    archive = None
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND name = 'archive_metadata'"
    ).fetchone() is not None:
        archive = conn.execute(
            "SELECT original_filename FROM archive_metadata "
            "WHERE asset_id = ?",
            (meta["asset_id"],),
        ).fetchone()
    relative_path = info["relative_path"]
    thumbnail_url = None
    if info["asset_type"] == "image" and info["available"]:
        thumbnail_url = f"/media/{info['asset_id']}"
    original_filename = (
        (archive["original_filename"] or "") if archive is not None else ""
    )
    if not original_filename and relative_path:
        original_filename = relative_path.rsplit("/", 1)[-1]
    return {
        "shot_id": row["id"],
        "asset_id": meta["asset_id"],
        "id": meta["asset_id"],
        "episode_id": meta["episode_id"],
        "relative_path": relative_path,
        "asset_type": info["asset_type"],
        "suffix": info.get("suffix"),
        "available": bool(info["available"]),
        "thumbnail_url": thumbnail_url,
        "original_filename": original_filename,
        "prompt": meta["prompt"],
        "revision_note": meta["revision_note"],
        "source_tool": meta["source_tool"],
        "created_at": meta["created_at"],
        "updated_at": meta["updated_at"],
        "is_selected": True,
    }


def _thumbnail_url(project, conn, row):
    selected = conn.execute(
        "SELECT asset_id FROM shot_image_metadata WHERE shot_id = ?",
        (row["id"],),
    ).fetchone()
    if selected is not None:
        info = _asset_info(project, conn, selected["asset_id"])
        if info["asset_type"] == "image" and info["available"]:
            return f"/media/{info['asset_id']}"
    draft = conn.execute(
        "SELECT references_json FROM shot_takes WHERE shot_id = ? "
        "AND status = 'draft' ORDER BY version DESC LIMIT 1",
        (row["id"],),
    ).fetchone()
    if draft is not None:
        for item in _load_refs(draft):
            info = _asset_info(project, conn, item.get("asset_id"))
            if info["asset_type"] == "image" and info["available"]:
                return f"/media/{info['asset_id']}"
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' "
        "AND name = 'archive_metadata'"
    ).fetchone() is None:
        return None
    archives = conn.execute(
        "SELECT m.asset_id, a.relative_path, a.asset_type "
        "FROM archive_metadata AS m JOIN assets AS a ON a.id = m.asset_id "
        "WHERE m.shot_id = ? AND m.kind = 'image' ORDER BY m.rowid DESC",
        (row["id"],),
    ).fetchall()
    for archive in archives:
        if archive["asset_type"] != "image":
            continue
        try:
            _resolve_registered(project, archive["relative_path"])
        except CanvasError:
            continue
        return f"/media/{archive['asset_id']}"
    return None


def _selected_public_asset_ids(conn, shot_id):
    return [
        item["public_asset_id"]
        for item in conn.execute(
            "SELECT public_asset_id FROM shot_public_assets "
            "WHERE shot_id = ? ORDER BY position, rowid",
            (shot_id,),
        )
    ]


def _shot_payload(project, conn, row):
    takes = [
        _take_payload(project, conn, take)
        for take in conn.execute(
            "SELECT * FROM shot_takes WHERE shot_id = ? ORDER BY version", (row["id"],)
        )
    ]
    state = conn.execute(
        "SELECT edit_take_id FROM shot_edit_state WHERE shot_id = ?", (row["id"],)
    ).fetchone()
    selected_image = _selected_shot_image(project, conn, row)
    selected_image_id = (
        selected_image["asset_id"] if selected_image is not None else None
    )
    selected_image_thumbnail_url = (
        selected_image["thumbnail_url"] if selected_image is not None else None
    )
    selected_public_asset_ids = _selected_public_asset_ids(conn, row["id"])
    return {
        "id": row["id"],
        "episode_id": row["episode_id"],
        "title": row["title"],
        "description": row["description"],
        "shot_number": row["shot_number"],
        "shot_size": row["shot_size"] or "",
        "camera_move": row["camera_move"] or "",
        "planned_duration": row["planned_duration"],
        **{name: row[name] or "" for name in STORYBOARD_EXTRA_FIELDS},
        "order": row["order_index"],
        "order_index": row["order_index"],
        "sort_order": (
            row["sort_order"]
            if row["sort_order"] is not None else row["order_index"]
        ),
        "thumbnail_url": _thumbnail_url(project, conn, row),
        "selected_image": selected_image,
        "selected_image_id": selected_image_id,
        "selected_image_thumbnail_url": selected_image_thumbnail_url,
        "selected_asset_id": selected_image_id,
        "main_image": selected_image,
        "main_image_id": selected_image_id,
        "main_image_thumbnail_url": selected_image_thumbnail_url,
        "public_assets": _matched_public_assets(project, conn, row),
        "selected_public_asset_ids": selected_public_asset_ids,
        "public_asset_ids": selected_public_asset_ids,
        "created_at": row["created_at"],
        "takes": takes,
        "edit_take_id": state["edit_take_id"] if state is not None else None,
        "latest_delivery": _latest_delivery(conn, row["episode_id"]),
    }


def _edit_items(project, conn, episode_id):
    states = {
        row["shot_id"]: row["edit_take_id"]
        for row in conn.execute("SELECT shot_id, edit_take_id FROM shot_edit_state")
    }
    items = []
    for shot in conn.execute(
        "SELECT * FROM shots WHERE episode_id = ? AND is_deleted = 0 "
        "ORDER BY order_index",
        (episode_id,),
    ):
        edit_take_id = states.get(shot["id"])
        take = None
        if edit_take_id is not None:
            take = conn.execute(
                "SELECT * FROM shot_takes WHERE id = ?", (edit_take_id,)
            ).fetchone()
        video = None
        if take is not None and take["video_asset_id"] is not None:
            video = _asset_info(project, conn, take["video_asset_id"])
        if edit_take_id is None:
            missing, reason = True, "未选择剪辑版本"
        elif take is None:
            missing, reason = True, "剪辑版本记录缺失"
        elif take["video_asset_id"] is None:
            missing, reason = True, "所选版本没有视频"
        elif not video["available"]:
            missing, reason = True, "视频素材缺失"
        else:
            missing, reason = False, None
        items.append(
            {
                "shot_id": shot["id"],
                "episode_id": shot["episode_id"],
                "title": shot["title"],
                "shot_number": shot["shot_number"],
                "order": shot["order_index"],
                "edit_take_id": edit_take_id,
                "take_version": take["version"] if take is not None else None,
                "video_asset_id": take["video_asset_id"] if take is not None else None,
                "video_relative_path": video["relative_path"] if video else None,
                "available": bool(video["available"]) if video else False,
                "missing": missing,
                "reason": reason,
            }
        )
    return items


def _insert_position(conn, anchor, base, episode_id):
    position = anchor["order_index"] + 1
    for row in conn.execute(
        "SELECT order_index, shot_number FROM shots "
        "WHERE episode_id = ? AND order_index >= ? ORDER BY order_index",
        (episode_id, position),
    ):
        if not _is_suffix_member(row["shot_number"], base):
            break
        position = row["order_index"] + 1
    return position


def _shift_orders(conn, position, episode_id):
    rows = conn.execute(
        "SELECT id, order_index FROM shots "
        "WHERE episode_id = ? AND order_index >= ? "
        "ORDER BY order_index DESC",
        (episode_id, position),
    ).fetchall()
    for row in rows:
        conn.execute(
            "UPDATE shots SET order_index = ? WHERE id = ?",
            (row["order_index"] + 1, row["id"]),
        )


def insert_shot_row(
    conn,
    episode_id,
    *,
    title,
    description="",
    order=None,
    after_shot_id=None,
    prompt="",
    model="",
    duration=None,
    batch="",
    references=None,
    created_at=None,
    shot_id=None,
    take_id=None,
):
    """Insert one episode-scoped shot and its version 1 take.

    Explicit connection-level hook for A2 transactional imports: the caller
    owns the surrounding transaction and supplies already validated values.
    """
    episode_id = _episode_id(episode_id)
    _require_episode(conn, episode_id)
    references = list(references or [])
    if after_shot_id is not None:
        anchor = _shot_row(conn, after_shot_id)
        if anchor["episode_id"] != episode_id:
            raise InvalidShotError("不能跨分集插入镜头")
        base = _number_base(anchor["shot_number"], anchor["order_index"])
        number = _first_free_number(
            base, _reserved_numbers(conn, episode_id)
        )
        order = _insert_position(conn, anchor, base, episode_id)
        _shift_orders(conn, order, episode_id)
    else:
        if order is None:
            order = conn.execute(
                "SELECT COALESCE(MAX(order_index), 0) + 1 FROM shots "
                "WHERE episode_id = ?",
                (episode_id,),
            ).fetchone()[0]
        elif conn.execute(
            "SELECT 1 FROM shots WHERE episode_id = ? AND order_index = ?",
            (episode_id, order),
        ).fetchone():
            raise InvalidShotError(f"镜头顺序已存在: {order}")
        reserved = _reserved_numbers(conn, episode_id)
        number = _number_from_title(title) if title else None
        if number is None or number.upper() in reserved:
            number = _first_free_number(f"{order:03d}", reserved)
    if title is None:
        title = f"镜头 {number}"
    shot_id = shot_id or uuid.uuid4().hex
    take_id = take_id or uuid.uuid4().hex
    created_at = created_at or _now()
    conn.execute(
        "INSERT INTO shots(id, episode_id, title, description, shot_number, "
        "order_index, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (shot_id, episode_id, title, description, number, order, created_at),
    )
    conn.execute(
        "INSERT INTO shot_takes(id, shot_id, version, status, prompt, model, "
        "duration, batch, references_json, created_at, updated_at) "
        "VALUES (?, ?, 1, 'draft', ?, ?, ?, ?, ?, ?, ?)",
        (
            take_id,
            shot_id,
            prompt,
            model,
            duration,
            batch,
            json.dumps(references, ensure_ascii=False),
            created_at,
            created_at,
        ),
    )
    return shot_id, take_id, number, order


def create_shot(
    project,
    title=None,
    *,
    episode=None,
    order=None,
    after_shot_id=None,
    references=None,
    prompt="",
    model="",
    duration=None,
    batch="",
    description="",
):
    """Create an ordered shot with an editable version 1 draft."""
    project = _as_project(project)
    episode = _episode_arg(episode)
    if title is not None:
        title = _text(title, "镜头标题", allow_empty=True)
        if not title.strip():
            title = None
    description = _description(description)
    prompt = _opt_text(prompt, "提示词")
    model = _opt_text(model, "模型")
    batch = _opt_text(batch, "批次")
    duration = _duration(duration)
    if order is not None:
        if isinstance(order, bool) or not isinstance(order, int) or order < 1:
            raise InvalidShotError("镜头顺序必须是正整数")
    if after_shot_id is not None:
        after_shot_id = _text(after_shot_id, "插入位置镜头 ID")
        if order is not None:
            raise InvalidShotError("after_shot_id 与 order 不能同时使用")
    references = _normalize_refs(references)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _validate_refs(conn, references)
        conn.execute("BEGIN IMMEDIATE")
        try:
            shot_id, _, _, _ = insert_shot_row(
                conn,
                episode,
                title=title,
                description=description,
                order=order,
                after_shot_id=after_shot_id,
                prompt=prompt,
                model=model,
                duration=duration,
                batch=batch,
                references=references,
            )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        return _shot_payload(project, conn, _shot_row(conn, shot_id))


def list_shots(project, episode=None):
    """Return all shots for one episode in explicit shot order."""
    project = _as_project(project)
    episode = _episode_arg(episode)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        states = {
            row["shot_id"]: row["edit_take_id"]
            for row in conn.execute("SELECT shot_id, edit_take_id FROM shot_edit_state")
        }
        results = []
        for row in conn.execute(
            "SELECT * FROM shots WHERE episode_id = ? AND is_deleted = 0 "
            "ORDER BY order_index",
            (episode,),
        ):
            takes = list(
                conn.execute(
                    "SELECT version, status FROM shot_takes WHERE shot_id = ? "
                    "ORDER BY version",
                    (row["id"],),
                )
            )
            results.append(
                {
                    "id": row["id"],
                    "episode_id": row["episode_id"],
                    "title": row["title"],
                    "description": row["description"],
                    "shot_number": row["shot_number"],
                    "shot_size": row["shot_size"] or "",
                    "camera_move": row["camera_move"] or "",
                    "planned_duration": row["planned_duration"],
                    **{name: row[name] or "" for name in STORYBOARD_EXTRA_FIELDS},
                    "order": row["order_index"],
                    "order_index": row["order_index"],
                    "sort_order": (
                        row["sort_order"]
                        if row["sort_order"] is not None
                        else row["order_index"]
                    ),
                    "thumbnail_url": _thumbnail_url(project, conn, row),
                    "edit_take_id": states.get(row["id"]),
                    "take_count": len(takes),
                    "latest_version": takes[-1]["version"] if takes else None,
                    "latest_status": takes[-1]["status"] if takes else None,
                }
            )
        return results


def get_shot(project, shot_id):
    """Return one shot with ordered inputs, candidates, edit pointer and delivery."""
    project = _as_project(project)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        return _shot_payload(project, conn, _shot_row(conn, shot_id))


def patch_storyboard(project, episode, shot_id, fields):
    """Apply a validated partial storyboard update inside one episode."""
    project = _as_project(project)
    episode = _episode_id(episode)
    shot_id = _text(shot_id, "镜头 ID")
    updates = _storyboard_updates(fields)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _require_episode(conn, episode)
        row = conn.execute(
            "SELECT id FROM shots WHERE id = ? AND episode_id = ? "
            "AND is_deleted = 0",
            (shot_id, episode),
        ).fetchone()
        if row is None:
            raise ShotNotFoundError(f"镜头 ID 不存在: {shot_id}")
        if updates:
            assignments = ", ".join(f"{name} = ?" for name in updates)
            with conn:
                conn.execute(
                    f"UPDATE shots SET {assignments} WHERE id = ?",
                    tuple(updates.values()) + (shot_id,),
                )
        return _shot_payload(project, conn, _shot_row(conn, shot_id))


def reorder_storyboard(project, episode, shot_ids):
    """Reorder visible shots by reusing their existing order slots."""
    project = _as_project(project)
    episode = _episode_id(episode)
    if not isinstance(shot_ids, (list, tuple)):
        raise InvalidShotError("镜头顺序必须是列表")
    ordered = [_text(value, "镜头 ID") for value in shot_ids]
    if not ordered or len(set(ordered)) != len(ordered):
        raise InvalidShotError("镜头顺序必须是完整的唯一镜头列表")
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _require_episode(conn, episode)
        rows = conn.execute(
            "SELECT id, order_index FROM shots WHERE episode_id = ? "
            "AND is_deleted = 0 ORDER BY order_index",
            (episode,),
        ).fetchall()
        current = [row["id"] for row in rows]
        if len(current) != len(ordered) or set(current) != set(ordered):
            raise InvalidShotError("镜头顺序必须覆盖当前分集的全部镜头")
        slots = sorted(row["order_index"] for row in rows)
        with conn:
            top = conn.execute(
                "SELECT COALESCE(MAX(order_index), 0) FROM shots "
                "WHERE episode_id = ?",
                (episode,),
            ).fetchone()[0]
            for offset, shot_id in enumerate(ordered, 1):
                conn.execute(
                    "UPDATE shots SET order_index = ? WHERE id = ?",
                    (top + offset, shot_id),
                )
            for shot_id, slot in zip(ordered, slots):
                conn.execute(
                    "UPDATE shots SET order_index = ? WHERE id = ?",
                    (slot, shot_id),
                )
        return {"episode": episode, "shot_ids": ordered}


def copy_shot(project, episode, shot_id):
    """Copy storyboard fields below the source and leave takes history intact."""
    project = _as_project(project)
    episode = _episode_id(episode)
    shot_id = _text(shot_id, "镜头 ID")
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _require_episode(conn, episode)
        source = conn.execute(
            "SELECT * FROM shots WHERE id = ? AND episode_id = ? "
            "AND is_deleted = 0",
            (shot_id, episode),
        ).fetchone()
        if source is None:
            raise ShotNotFoundError(f"镜头 ID 不存在: {shot_id}")
        base = _number_base(source["shot_number"], source["order_index"])
        number = _first_free_number(base, _reserved_numbers(conn, episode))
        with conn:
            new_id, _, _, _ = insert_shot_row(
                conn,
                episode,
                title=f"镜头 {number}",
                description=source["description"],
                after_shot_id=shot_id,
            )
            conn.execute(
                "UPDATE shots SET shot_size = ?, camera_move = ?, "
                "planned_duration = ?, characters = ?, scene = ?, "
                "narration = ?, audio_bgm = ?, notes = ? WHERE id = ?",
                (
                    source["shot_size"],
                    source["camera_move"],
                    source["planned_duration"],
                    source["characters"],
                    source["scene"],
                    source["narration"],
                    source["audio_bgm"],
                    source["notes"],
                    new_id,
                ),
            )
        return _shot_payload(project, conn, _shot_row(conn, new_id))


def get_episode_script(project, episode):
    """Return one episode script, defaulting to an empty string."""
    project = _as_project(project)
    episode = _episode_id(episode)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _require_episode(conn, episode)
        row = conn.execute(
            "SELECT script_text FROM episodes WHERE id = ?", (episode,)
        ).fetchone()
        return {"episode": episode, "script_text": row["script_text"] or ""}


def set_episode_script(project, episode, script_text):
    """Replace one episode script without touching any shot rows."""
    project = _as_project(project)
    episode = _episode_id(episode)
    if not isinstance(script_text, str):
        raise InvalidShotError("剧本必须是文本")
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _require_episode(conn, episode)
        with conn:
            conn.execute(
                "UPDATE episodes SET script_text = ? WHERE id = ?",
                (script_text, episode),
            )
        return {"episode": episode, "script_text": script_text}


def fork_take(project, shot_id, source_take_id=None):
    """Create a blank editable draft copying source inputs but not its video."""
    project = _as_project(project)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _shot_row(conn, shot_id)
        if source_take_id is None:
            state = conn.execute(
                "SELECT edit_take_id FROM shot_edit_state WHERE shot_id = ?",
                (shot_id,),
            ).fetchone()
            if state is not None:
                source_take_id = state["edit_take_id"]
            else:
                latest = conn.execute(
                    "SELECT id FROM shot_takes WHERE shot_id = ? "
                    "ORDER BY version DESC LIMIT 1",
                    (shot_id,),
                ).fetchone()
                if latest is None:
                    raise TakeNotFoundError("镜头没有可复制的版本")
                source_take_id = latest["id"]
        source = _take_row(conn, shot_id, source_take_id)
        take_id = uuid.uuid4().hex
        now = _now()
        with conn:
            version = conn.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 FROM shot_takes WHERE shot_id = ?",
                (shot_id,),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO shot_takes(id, shot_id, version, status, parent_take_id, "
                "prompt, model, duration, batch, references_json, created_at, updated_at) "
                "VALUES (?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    take_id,
                    shot_id,
                    version,
                    source["id"],
                    source["prompt"],
                    source["model"],
                    source["duration"],
                    source["batch"],
                    source["references_json"],
                    now,
                    now,
                ),
            )
        return _take_payload(project, conn, _take_row(conn, shot_id, take_id))


def update_draft(
    project,
    shot_id,
    take_id,
    *,
    prompt=_UNSET,
    references=_UNSET,
    model=_UNSET,
    duration=_UNSET,
    batch=_UNSET,
):
    """Edit only an unlocked draft; attached input snapshots are immutable."""
    project = _as_project(project)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _shot_row(conn, shot_id)
        take = _take_row(conn, shot_id, take_id)
        if take["status"] != "draft":
            raise LockedTakeError("已附加视频的版本已锁定，不能再编辑")
        updates = {}
        if prompt is not _UNSET:
            updates["prompt"] = _opt_text(prompt, "提示词")
        if model is not _UNSET:
            updates["model"] = _opt_text(model, "模型")
        if duration is not _UNSET:
            updates["duration"] = _duration(duration)
        if batch is not _UNSET:
            updates["batch"] = _opt_text(batch, "批次")
        if references is not _UNSET:
            references = _normalize_refs(references)
            _validate_refs(conn, references)
            updates["references_json"] = json.dumps(references, ensure_ascii=False)
        now = _now()
        with conn:
            assignments = ", ".join(f"{column} = ?" for column in updates)
            values = list(updates.values())
            if assignments:
                conn.execute(
                    f"UPDATE shot_takes SET {assignments}, updated_at = ? WHERE id = ?",
                    (*values, now, take_id),
                )
            else:
                conn.execute(
                    "UPDATE shot_takes SET updated_at = ? WHERE id = ?", (now, take_id)
                )
        return _take_payload(project, conn, _take_row(conn, shot_id, take_id))


def attach_video(project, shot_id, take_id, video_asset_id, confirm_references=False):
    """Attach one indexed project-local video and lock the candidate inputs."""
    project = _as_project(project)
    if not isinstance(confirm_references, bool):
        raise InvalidShotError("参考确认标记必须是布尔值")
    video_asset_id = _text(video_asset_id, "视频素材 ID")
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _shot_row(conn, shot_id)
        take = _take_row(conn, shot_id, take_id)
        if take["status"] != "draft":
            raise LockedTakeError("该版本已附加视频，编辑输入已锁定")
        asset = conn.execute(
            "SELECT asset_type, relative_path FROM assets WHERE id = ?",
            (str(video_asset_id),),
        ).fetchone()
        if asset is None:
            raise AssetNotFoundError(f"视频素材未登记: {video_asset_id}")
        if asset["asset_type"] != "video":
            raise InvalidMediaTypeError("只能附加已登记的视频素材")
        try:
            _resolve_registered(project, asset["relative_path"])
        except CanvasError as exc:
            raise InvalidShotError(f"视频素材不可用: {video_asset_id}") from exc
        except CanvasError as exc:
            raise InvalidShotError(f"视频素材不可用: {video_asset_id}") from exc
        references = _load_refs(take)
        now = _now()
        snapshot = {
            "locked_at": now,
            "video_asset_id": video_asset_id,
            "references_confirmed": confirm_references,
            "inputs": {
                "prompt": take["prompt"],
                "model": take["model"],
                "duration": take["duration"],
                "batch": take["batch"],
                "references": [
                    {"position": position, "asset_id": item.get("asset_id"),
                     "role": item.get("role", "reference")}
                    for position, item in enumerate(references)
                ],
            },
        }
        with conn:
            conn.execute(
                "UPDATE shot_takes SET status = 'attached', video_asset_id = ?, "
                "references_confirmed = ?, snapshot_json = ?, updated_at = ? WHERE id = ?",
                (
                    video_asset_id,
                    1 if confirm_references else 0,
                    json.dumps(snapshot, ensure_ascii=False, sort_keys=True),
                    now,
                    take_id,
                ),
            )
        return _take_payload(project, conn, _take_row(conn, shot_id, take_id))


def set_edit_take(project, shot_id, take_id):
    """Point the independent selected-for-edit pointer at a take in this shot."""
    project = _as_project(project)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _shot_row(conn, shot_id)
        take = _take_row(conn, shot_id, take_id)
        with conn:
            conn.execute(
                "INSERT INTO shot_edit_state(shot_id, edit_take_id) VALUES (?, ?) "
                "ON CONFLICT(shot_id) DO UPDATE SET edit_take_id = excluded.edit_take_id",
                (shot_id, take_id),
            )
        return {
            "shot_id": shot_id,
            "edit_take_id": take_id,
            "version": take["version"],
        }


def set_shot_visibility(project, shot_id, deleted):
    """Soft delete or restore a shot while retaining its row, order and takes."""
    project = _as_project(project)
    if not isinstance(deleted, bool):
        raise InvalidShotError("删除标记必须是布尔值")
    shot_id = _text(shot_id, "镜头 ID")
    with _open_db(project) as conn:
        _ensure_tables(conn)
        row = conn.execute(
            "SELECT id, shot_number, order_index FROM shots WHERE id = ?",
            (shot_id,),
        ).fetchone()
        if row is None:
            raise ShotNotFoundError(f"镜头 ID 不存在: {shot_id}")
        with conn:
            conn.execute(
                "UPDATE shots SET is_deleted = ? WHERE id = ?",
                (1 if deleted else 0, shot_id),
            )
        return {
            "shot_id": row["id"],
            "deleted": deleted,
            "shot_number": row["shot_number"],
            "order": row["order_index"],
        }


def set_shot_description(project, shot_id, description):
    """Replace the shot-level description without touching take prompts."""
    project = _as_project(project)
    description = _description(description)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        row = _shot_row(conn, shot_id)
        with conn:
            conn.execute(
                "UPDATE shots SET description = ? WHERE id = ?",
                (description, row["id"]),
            )
        return {"shot_id": row["id"], "description": description}


def set_shot_storyboard(project, shot_id, description, shot_size, camera_move,
                        planned_duration):
    """Replace local storyboard fields after validating them as one unit."""
    project = _as_project(project)
    description = _description(description)
    shot_size = _shot_size(shot_size)
    camera_move = _camera_move(camera_move)
    planned_duration = _planned_duration(planned_duration)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        row = _shot_row(conn, shot_id)
        with conn:
            conn.execute(
                "UPDATE shots SET description = ?, shot_size = ?, "
                "camera_move = ?, planned_duration = ? WHERE id = ?",
                (description, shot_size, camera_move, planned_duration, row["id"]),
            )
        return {
            "shot_id": row["id"],
            "description": description,
            "shot_size": shot_size,
            "camera_move": camera_move,
            "planned_duration": planned_duration,
        }


def mark_review(project, shot_id, take_id, decision, note=None):
    """Record or edit a review decision and note tied to one take."""
    project = _as_project(project)
    decision = _text(decision, "审阅决定")
    if note is not None:
        note = _text(note, "审阅备注", allow_empty=True)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _shot_row(conn, shot_id)
        _take_row(conn, shot_id, take_id)
        now = _now()
        with conn:
            conn.execute(
                "UPDATE shot_takes SET review_decision = ?, review_note = ?, "
                "review_updated_at = ?, updated_at = ? WHERE id = ?",
                (decision, note, now, now, take_id),
            )
        return _take_payload(project, conn, _take_row(conn, shot_id, take_id))


def list_episodes(project):
    """Return every episode id ordered for the catalog endpoint."""
    project = _as_project(project)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        return [
            row["id"]
            for row in conn.execute("SELECT id FROM episodes ORDER BY id")
        ]


def create_episode(project, episode_id):
    """Create one canonical episode id; existing ids stay unchanged."""
    episode_id = _episode_id(episode_id)
    project = _as_project(project)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        with conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO episodes(id, created_at) VALUES (?, ?)",
                (episode_id, _now()),
            )
        return {"id": episode_id, "created": cursor.rowcount == 1}


def require_episode(project, episode_id):
    """Return one existing episode id or raise EpisodeNotFoundError."""
    episode_id = _episode_id(episode_id)
    project = _as_project(project)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        return _require_episode(conn, episode_id)


def export_edit_list(project, episode=None):
    """Return every shot in order with the live edit choice and missing coverage."""
    project = _as_project(project)
    episode = _episode_arg(episode)
    with _open_db(project) as conn:
        _ensure_tables(conn)
        items = _edit_items(project, conn, episode)
        return {
            "episode_id": episode,
            "shots": items,
            "missing": [item["shot_id"] for item in items if item["missing"]],
            "complete": not any(item["missing"] for item in items),
            "latest_delivery": _latest_delivery(conn, episode),
        }


def snapshot_delivery(project, note="", *, episode=None):
    """Freeze the current live edit choices as a new explicit delivery version."""
    project = _as_project(project)
    episode = _episode_arg(episode)
    note = _opt_text(note, "交付备注")
    with _open_db(project) as conn:
        _ensure_tables(conn)
        _require_episode(conn, episode)
        items = _edit_items(project, conn, episode)
        missing = [item["shot_id"] for item in items if item["missing"]]
        payload = {"shots": items, "missing": missing, "complete": not missing}
        snapshot_id = uuid.uuid4().hex
        created_at = _now()
        with conn:
            version = conn.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 FROM delivery_snapshots"
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO delivery_snapshots(id, episode_id, version, note, "
                "created_at, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    snapshot_id,
                    episode,
                    version,
                    note,
                    created_at,
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                ),
            )
        return {
            "id": snapshot_id,
            "episode_id": episode,
            "version": version,
            "note": note,
            "created_at": created_at,
            **payload,
        }
