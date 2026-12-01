"""Storyboard paste/file import with preview and atomic commit."""

import re
import sqlite3

import canvas_project
import canvas_shots
import canvas_storyboard_formats

MAX_FIELD_CHARS = canvas_storyboard_formats.MAX_FIELD_CHARS
MAX_ROWS = 1000

_EPISODE_RE = re.compile(r"\AEP[0-9]{2,4}\Z")


class InvalidImportError(canvas_project.CanvasError, ValueError):
    pass


def _as_project(project):
    if isinstance(project, canvas_project.Project):
        return project
    return canvas_project.open_project(project)


def _fallback_episode(episode):
    if episode is None:
        return canvas_shots.DEFAULT_EPISODE
    if not isinstance(episode, str) or _EPISODE_RE.fullmatch(episode) is None:
        raise canvas_shots.InvalidEpisodeError(
            "分集 ID 必须形如 EP01（EP + 2-4 位 ASCII 数字）"
        )
    return episode


def _parse(text, fallback_episode):
    try:
        return canvas_storyboard_formats.parse_import(
            text, fallback_episode=fallback_episode)
    except canvas_storyboard_formats.InvalidFormatError as exc:
        raise InvalidImportError(str(exc)) from exc


def _table_names(conn):
    return {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }


def _table_columns(conn, name):
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({name})")}


def _read_state(project):
    """Read episodes and every shot number without migrating or writing."""
    episodes = set()
    numbers = {}
    conn = sqlite3.connect(str(project.index_path))
    try:
        conn.row_factory = sqlite3.Row
        tables = _table_names(conn)
        if "episodes" in tables:
            episodes.update(
                row["id"] for row in conn.execute("SELECT id FROM episodes")
            )
        if "shots" in tables:
            columns = _table_columns(conn, "shots")
            if "episode_id" in columns:
                episodes.update(
                    row["episode_id"]
                    for row in conn.execute("SELECT DISTINCT episode_id FROM shots")
                )
            else:
                episodes.add(canvas_shots.DEFAULT_EPISODE)
            if "shot_number" in columns:
                episode_column = (
                    "episode_id" if "episode_id" in columns
                    else f"'{canvas_shots.DEFAULT_EPISODE}'"
                )
                for row in conn.execute(
                    f"SELECT {episode_column} AS episode_id, shot_number FROM shots "
                    "WHERE shot_number IS NOT NULL"
                ):
                    numbers.setdefault(row["episode_id"], set()).add(
                        row["shot_number"].upper()
                    )
        if not episodes:
            episodes.add(canvas_shots.DEFAULT_EPISODE)
    finally:
        conn.close()
    return episodes, numbers


def _read_conn_state(conn):
    episodes = {row["id"] for row in conn.execute("SELECT id FROM episodes")}
    numbers = {}
    for row in conn.execute(
        "SELECT episode_id, shot_number FROM shots WHERE shot_number IS NOT NULL"
    ):
        numbers.setdefault(row["episode_id"], set()).add(
            row["shot_number"].upper()
        )
    return episodes, numbers


def _validate_rows(rows, episodes, numbers):
    errors = []
    seen = set()
    for row in rows:
        episode = row["episode"]
        number = row["shot_number"]
        key = (episode, number.upper())
        if episode not in episodes:
            errors.append(
                {"line": row["line"], "message":
                 f"line {row['line']}: unknown episode {episode}"})
        elif key in seen:
            errors.append(
                {"line": row["line"], "message":
                 f"line {row['line']}: duplicate shot {episode}/{number}"})
        elif number.upper() in numbers.get(episode, set()):
            errors.append(
                {"line": row["line"], "message":
                 f"line {row['line']}: shot {episode}/{number} already exists"})
        seen.add(key)
    if len(rows) > MAX_ROWS:
        errors.append(
            {"line": 0, "message": f"too many rows (limit {MAX_ROWS})"}
        )
    errors.sort(key=lambda item: item["line"])
    return errors


def _result(rows, errors, created_count=0):
    return {
        "ok": bool(rows) and not errors,
        "rows": rows,
        "errors": errors,
        "created_count": created_count,
    }


def _decode_input(text, filename, file_base64, fallback_episode):
    try:
        return canvas_storyboard_formats.parse_import(
            text,
            filename=filename,
            file_base64=file_base64,
            fallback_episode=fallback_episode,
        )
    except canvas_storyboard_formats.InvalidFormatError as exc:
        raise InvalidImportError(str(exc)) from exc


def _validate_all(project, text, episode, filename=None, file_base64=None):
    fallback_episode = _fallback_episode(episode)
    rows, errors = _decode_input(
        text, filename, file_base64, fallback_episode)
    episodes, numbers = _read_state(project)
    errors.extend(_validate_rows(rows, episodes, numbers))
    errors.sort(key=lambda item: item["line"])
    if not rows and not errors:
        errors.append({"line": 0, "message": "text is empty"})
    return rows, errors


def _order_rows_for_insert(conn, rows):
    grouped = {}
    for position, row in enumerate(rows):
        grouped.setdefault(row["episode"], []).append((position, row))
    ordered_rows = []
    for episode, items in grouped.items():
        maximum = conn.execute(
            "SELECT COALESCE(MAX(order_index), 0) FROM shots "
            "WHERE episode_id = ?",
            (episode,),
        ).fetchone()[0]

        def sort_key(item):
            position, row = item
            if row.get("sort_order") is None:
                return (1, position, position)
            return (0, row["sort_order"], position)

        for offset, (_, row) in enumerate(sorted(items, key=sort_key), 1):
            ordered = dict(row)
            ordered["insert_order"] = maximum + offset
            ordered_rows.append(ordered)
    return ordered_rows


def preview(project, text=None, episode=None, *, filename=None,
            file_base64=None):
    """Parse and validate rows without writing shots or user data."""
    project = _as_project(project)
    rows, errors = _validate_all(
        project, text, episode, filename=filename, file_base64=file_base64)
    return _result(rows, errors)


def commit(project, text=None, episode=None, *, filename=None,
           file_base64=None):
    """Insert every valid row atomically, or write nothing on any error."""
    project = _as_project(project)
    rows, errors = _validate_all(
        project, text, episode, filename=filename, file_base64=file_base64)
    if errors:
        return _result(rows, errors)

    with canvas_project._open_db(project) as conn:
        canvas_shots._ensure_tables(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            episodes, numbers = _read_conn_state(conn)
            fresh_errors = _validate_rows(rows, episodes, numbers)
            if fresh_errors:
                conn.rollback()
                return _result(rows, fresh_errors)
            for row in _order_rows_for_insert(conn, rows):
                shot_id, _, number, _ = canvas_shots.insert_shot_row(
                    conn,
                    row["episode"],
                    title=f"镜头 {row['shot_number']}",
                    description=row["description"],
                    order=row["insert_order"],
                )
                if number.upper() != row["shot_number"].upper():
                    raise canvas_project.CanvasError(
                        f"导入镜号冲突: {row['episode']}/{row['shot_number']}"
                    )
                conn.execute(
                    "UPDATE shots SET shot_size = ?, camera_move = ?, "
                    "planned_duration = ? WHERE id = ?",
                    (row["shot_size"], row["camera_move"],
                     row["planned_duration"], shot_id),
                )
                canvas_shots.update_storyboard_fields(
                    conn,
                    shot_id,
                    {name: row[name]
                     for name in canvas_shots.STORYBOARD_EXTRA_FIELDS},
                )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
    return _result(rows, [], created_count=len(rows))
