"""Offline loopback HTTP interface and demo for Drama Canvas (ticket C)."""

from __future__ import annotations

import argparse
import hmac
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
import threading
from email.parser import BytesParser
from email.policy import default as EMAIL_POLICY
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import canvas_archive
import canvas_assets
import canvas_delivery
import canvas_generation
import canvas_import
import canvas_project
import canvas_seams
import canvas_shots
import canvas_storyboard_formats


APP_DIR = Path(__file__).resolve().parent
FIXTURE_DIR = APP_DIR / "demo"
WEB_DIR = APP_DIR / "web"
DEFAULT_LIBRARY = Path(".drama_canvas") / "library"
DEFAULT_PORT = 8765
MAX_BODY = 1024 * 1024
ARCHIVE_UPLOAD_TIMEOUT = 60.0
CHUNK = 64 * 1024
ID_RE = re.compile(r"\A[0-9a-f]{32}\Z")
RANGE_RE = re.compile(r"\Abytes=(\d*)-(\d*)\Z")
STATIC_ROUTES = {"/": "index.html", "/index.html": "index.html",
                 "/style.css": "style.css", "/app.js": "app.js",
                 "/image-workspace.js": "image-workspace.js"}
CONTENT_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp",
    ".tif": "image/tiff", ".tiff": "image/tiff", ".mp4": "video/mp4",
    ".webm": "video/webm", ".mov": "video/quicktime", ".m4v": "video/x-m4v",
    ".mkv": "video/x-matroska",
}


class _RequestError(Exception):
    def __init__(self, status, message, kind="InvalidRequest"):
        super().__init__(message)
        self.status = status
        self.kind = kind


class _CanvasServer(HTTPServer):
    allow_reuse_address = True


class _BodyReader:
    def __init__(self, stream, size):
        self._stream = stream
        self._remaining = size

    def read(self, size=-1):
        if self._remaining <= 0:
            return b""
        if size is None or size < 0 or size > self._remaining:
            size = self._remaining
        data = self._stream.read(size)
        if not data:
            self._remaining = 0
            return b""
        self._remaining -= len(data)
        return data


def _norm(path):
    try:
        return os.path.normcase(os.path.abspath(os.fspath(path)))
    except (OSError, TypeError, ValueError):
        return None


def _refuse_library_path(root, library):
    if _norm(root) == _norm(library):
        raise canvas_project.CanvasError("生产项目库根目录不能作为单个项目打开")


def seed_demo(root, fixture_dir=None):
    """Copy local fixtures into a new empty demo project."""
    root = Path(root).expanduser()
    fixtures = Path(fixture_dir).expanduser() if fixture_dir else FIXTURE_DIR
    names = ("start.png", "target.png", "finish.png", "shot-021.webm",
             "shot-022.webm", "shot-021-last.png", "shot-022-first.png",
             "seam-021-022.png")
    if not fixtures.is_dir():
        raise canvas_project.CanvasError(f"演示素材目录不存在: {fixtures}")
    missing = [name for name in names if not (fixtures / name).is_file()]
    if missing:
        raise canvas_project.CanvasError("演示素材缺失: " + ", ".join(missing))
    if root.exists():
        if not root.is_dir():
            raise canvas_project.CanvasError(f"演示项目路径不是文件夹: {root}")
        if any(root.iterdir()):
            raise canvas_project.CanvasError("演示项目目录必须为空，不能覆盖已有数据")
    else:
        root.mkdir(parents=True)
    project = canvas_project.open_project(root)
    folders = {
        "img21": Path("02_镜头图片") / "021_开场",
        "img22": Path("02_镜头图片") / "022_收尾",
        "vid21": Path("05_镜头视频") / "021_开场",
        "vid22": Path("05_镜头视频") / "022_收尾",
        "pending": Path("03_待归类"),
    }
    copies = (("start.png", "img21"), ("target.png", "img21"),
              ("shot-021-last.png", "img21"), ("shot-022-first.png", "img22"),
              ("finish.png", "img22"), ("shot-021.webm", "vid21"),
              ("shot-022.webm", "vid22"), ("seam-021-022.png", "pending"))
    assets = {}
    for name, key in copies:
        relative_dir = folders[key]
        destination = project.root / relative_dir
        destination.mkdir(parents=True, exist_ok=True)
        shutil.copy2(fixtures / name, destination / name)
        relative = (relative_dir / name).as_posix()
        assets[name] = canvas_project.register_asset(project, relative)

    shot21 = canvas_shots.create_shot(
        project, "镜头 021",
        references=[
            {"asset_id": assets["start.png"]["id"], "role": "起始"},
            {"asset_id": assets["target.png"]["id"], "role": "目标"},
        ],
        prompt="雨夜猫笼的开场", model="demo", duration=2.0, batch="demo")
    take21 = shot21["takes"][0]["id"]
    canvas_shots.attach_video(project, shot21["id"], take21,
                              assets["shot-021.webm"]["id"], True)
    canvas_shots.set_edit_take(project, shot21["id"], take21)

    shot22 = canvas_shots.create_shot(
        project, "镜头 022",
        references=[
            {"asset_id": assets["shot-022-first.png"]["id"], "role": "起始"},
            {"asset_id": assets["finish.png"]["id"], "role": "目标"},
        ],
        prompt="猫笼广告的收尾", model="demo", duration=2.0, batch="demo")
    take22 = shot22["takes"][0]["id"]
    canvas_shots.attach_video(project, shot22["id"], take22,
                              assets["shot-022.webm"]["id"], True)
    canvas_shots.set_edit_take(project, shot22["id"], take22)
    return project


def build_server(project, host="127.0.0.1", port=DEFAULT_PORT, token=None, web_dir=None,
                 library=None):
    if host != "127.0.0.1":
        raise ValueError("服务只能绑定 127.0.0.1")
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("端口必须是 0-65535 之间的整数")
    if token is None:
        token = secrets.token_hex(32)
    if not isinstance(token, str) or not token:
        raise ValueError("会话令牌不能为空")
    if not isinstance(project, canvas_project.Project):
        project = canvas_project.open_project(project)
    server = _CanvasServer((host, port), Handler)
    server.project = project
    server.project_library = Path(library).expanduser() if library is not None else None
    server.active_episode = canvas_shots.DEFAULT_EPISODE
    server.token = token
    server.session_lock = threading.Lock()
    server.upload_timeout = ARCHIVE_UPLOAD_TIMEOUT
    server.web_dir = Path(web_dir) if web_dir else WEB_DIR
    bound = server.server_address[1]
    server.allowed_hosts = frozenset(
        {f"127.0.0.1:{bound}", f"localhost:{bound}"}
        if bound != 80 else {"127.0.0.1", "localhost"})
    server.allowed_origins = frozenset(
        {f"http://127.0.0.1:{bound}", f"http://localhost:{bound}"}
        if bound != 80 else {"http://127.0.0.1", "http://localhost"})
    server.primary_origin = f"http://127.0.0.1:{bound}"
    return server


def _error_status(exc):
    if isinstance(exc, (canvas_project.ProjectNotFoundError,
                        canvas_project.AssetNotFoundError,
                        canvas_project.AssetMissingError,
                        canvas_shots.ShotNotFoundError,
                        canvas_shots.TakeNotFoundError,
                        canvas_shots.EpisodeNotFoundError,
                        canvas_assets.PublicAssetNotFoundError,
                        canvas_generation.GenerationTaskNotFoundError)):
        return 404
    if isinstance(exc, (canvas_project.ProjectExistsError,
                        canvas_shots.LockedTakeError,
                        canvas_shots.CrossShotError,
                        canvas_assets.PublicAssetExistsError,
                        canvas_generation.GenerationTaskStateError)):
        return 409
    return 400


def _associated_asset_ids(project):
    ids = set()
    for episode in canvas_shots.list_episodes(project):
        for item in canvas_shots.list_shots(project, episode=episode):
            detail = canvas_shots.get_shot(project, item["id"])
            for take in detail.get("takes", []):
                if take.get("video_asset_id"):
                    ids.add(take["video_asset_id"])
                for ref in take.get("references", []):
                    if ref.get("asset_id"):
                        ids.add(ref["asset_id"])
    return ids


def _list_assets(project):
    conn = sqlite3.connect(str(project.index_path))
    try:
        rows = conn.execute(
            "SELECT id, relative_path, asset_type, suffix FROM assets "
            "ORDER BY relative_path").fetchall()
    finally:
        conn.close()
    result = []
    for asset_id, relative_path, asset_type, suffix in rows:
        try:
            canvas_project.resolve_asset(project, asset_id)
            available = True
        except canvas_project.CanvasError:
            available = False
        result.append({"id": asset_id, "asset_id": asset_id,
                       "relative_path": relative_path,
                       "asset_type": asset_type, "suffix": suffix,
                       "available": available})
    return result


def _required(payload, name):
    if name not in payload:
        raise _RequestError(400, f"缺少字段: {name}")
    return payload[name]


class Handler(BaseHTTPRequestHandler):
    # A serialized server must not retain browser keep-alive connections.
    protocol_version = "HTTP/1.0"
    server_version = "DramaCanvas/0.1"

    def log_message(self, format, *args):
        return

    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _send_plain(self, status, text):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, exc):
        self._send_json(_error_status(exc),
                        {"error": str(exc), "type": type(exc).__name__})

    def _send_csv(self, body, filename):
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header(
            "Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _host_ok(self):
        host = (self.headers.get("Host") or "").strip().lower()
        return host in self.server.allowed_hosts

    def _check_host(self):
        if not self._host_ok():
            self._send_json(403, {"error": "Host 不被允许", "type": "ForbiddenHost"})
            return False
        return True

    def _check_origin(self):
        origin = (self.headers.get("Origin") or "").strip().lower()
        host = (self.headers.get("Host") or "").strip().lower()
        if (not origin or origin != f"http://{host}"
                or origin not in self.server.allowed_origins):
            self._send_json(403, {"error": "跨源写入已被拒绝",
                                  "type": "ForbiddenOrigin"})
            return False
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if site and site not in ("same-origin", "none"):
            self._send_json(403, {"error": "跨站写入已被拒绝",
                                  "type": "ForbiddenOrigin"})
            return False
        return True

    def _check_token(self):
        provided = self.headers.get("X-Canvas-Token") or ""
        if not provided or not hmac.compare_digest(provided, self.server.token):
            self._send_json(403, {"error": "会话令牌无效", "type": "ForbiddenToken"})
            return False
        return True

    def _read_json(self):
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type != "application/json":
            raise _RequestError(415, "请求必须是 application/json", "UnsupportedType")
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise _RequestError(411, "缺少 Content-Length", "LengthRequired")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise _RequestError(400, "Content-Length 无效") from exc
        if length < 0 or length > MAX_BODY:
            raise _RequestError(413, "请求体过大", "PayloadTooLarge")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise _RequestError(400, "请求体不是有效 JSON") from exc
        if not isinstance(payload, dict):
            raise _RequestError(400, "请求体必须是 JSON 对象")
        return payload

    def _session_snapshot(self):
        lock = getattr(self.server, "session_lock", None)
        if lock is None:
            return self.server.project, self.server.active_episode
        with lock:
            return self.server.project, self.server.active_episode

    def _archive_shot_id(self, value):
        if not isinstance(value, str) or not ID_RE.fullmatch(value):
            raise _RequestError(400, "镜头 ID 无效", "InvalidShotId")
        return value

    def _archive_text(self, value, label, allow_empty=False):
        if not isinstance(value, str) or (not allow_empty and not value.strip()):
            raise _RequestError(400, f"{label}不能为空", "InvalidArchiveRequest")
        return value

    def _archive_query(self):
        return parse_qs(urlsplit(self.path).query, keep_blank_values=True)

    def _archive_argument(self, query, name):
        values = query.get(name)
        if not values or not values[0].strip():
            raise _RequestError(400, f"缺少参数: {name}",
                                "InvalidArchiveRequest")
        return values[0]

    def _archive_epoch(self, episode):
        episode = self._archive_text(episode, "分集 ID")
        project, active_episode = self._session_snapshot()
        if episode != active_episode:
            raise _RequestError(409, "当前分集已切换，请刷新后重试",
                                "EpisodeMismatch")
        return project, episode

    def _archive_list(self):
        query = self._archive_query()
        shot_id = self._archive_shot_id(self._archive_argument(query, "shot_id"))
        project, episode = self._session_snapshot()
        self._send_json(200, canvas_archive.list_archive(
            project, shot_id, episode))

    def _generation_episode(self, value=None):
        project, active_episode = self._session_snapshot()
        if value is None or value == "":
            return project, active_episode
        return self._archive_epoch(value)

    def _generation_task_list(self):
        query = self._archive_query()
        project, episode = self._generation_episode(
            (query.get("episode") or [""])[0])
        tasks = canvas_generation.list_tasks(
            project,
            episode=episode,
            status=(query.get("status") or [""])[0],
            target_type=(query.get("target_type") or [""])[0],
            target_id=(query.get("target_id") or [""])[0],
            provider=(query.get("provider") or [""])[0],
        )
        self._send_json(200, {
            "tasks": tasks,
            "episode": episode,
            "active_episode": self.server.active_episode,
        })

    def _generation_task_path(self, path):
        match = re.fullmatch(
            r"/api/generation-tasks/([^/]+)/(cancel|complete)", path)
        if match is None:
            return None
        return match.group(1), match.group(2)

    def _multipart_file(self, content_type):
        if self.headers.get_all("Transfer-Encoding"):
            raise _RequestError(400, "不支持 Transfer-Encoding",
                                "UnsupportedTransferEncoding")
        raw_lengths = self.headers.get_all("Content-Length") or []
        if not raw_lengths:
            raise _RequestError(411, "缺少 Content-Length", "LengthRequired")
        if len(raw_lengths) != 1 or "," in raw_lengths[0]:
            raise _RequestError(400, "Content-Length 不唯一",
                                "InvalidContentLength")
        try:
            size = int(raw_lengths[0])
        except ValueError as exc:
            raise _RequestError(400, "Content-Length 无效",
                                "InvalidContentLength") from exc
        if size < 1:
            raise _RequestError(400, "上传内容不能为空",
                                "InvalidContentLength")
        if size > canvas_archive.MAX_ARCHIVE_BYTES:
            raise _RequestError(413, "上传内容超过 512MiB 上限",
                                "PayloadTooLarge")
        timeout = float(getattr(self.server, "upload_timeout",
                                ARCHIVE_UPLOAD_TIMEOUT))
        previous = self.connection.gettimeout()
        self.connection.settimeout(timeout)
        try:
            raw = _BodyReader(self.rfile, size).read()
        finally:
            try:
                self.connection.settimeout(previous)
            except OSError:
                pass
        header = (
            f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n"
        ).encode("latin-1")
        try:
            message = BytesParser(policy=EMAIL_POLICY).parsebytes(
                header + raw)
        except (ValueError, TypeError) as exc:
            raise _RequestError(400, "multipart 请求体无效",
                                "InvalidMultipart") from exc
        if not message.is_multipart():
            raise _RequestError(400, "multipart 请求体无效",
                                "InvalidMultipart")
        fields = {}
        selected = None
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            filename = part.get_filename()
            data = part.get_payload(decode=True) or b""
            if filename is not None:
                if selected is None:
                    selected = (filename, data)
                continue
            if name:
                try:
                    fields[str(name)] = data.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise _RequestError(400, "multipart 字段编码无效",
                                        "InvalidMultipart") from exc
        if selected is None:
            raise _RequestError(400, "multipart 缺少文件字段",
                                "InvalidMultipart")
        filename, data = selected
        if not data:
            raise _RequestError(400, "上传内容不能为空",
                                "InvalidContentLength")
        return filename, io.BytesIO(data), len(data), fields

    def _generation_complete_upload(self, path):
        matched = self._generation_task_path(path)
        if matched is None or matched[1] != "complete":
            raise _RequestError(404, "未知接口", "NotFound")
        content_type = self.headers.get("Content-Type") or ""
        if content_type.split(";")[0].strip().lower() != "multipart/form-data":
            raise _RequestError(415, "上传必须是 multipart/form-data",
                                "UnsupportedType")
        task_ref, _action = matched
        query = self._archive_query()
        filename, stream, size, fields = self._multipart_file(content_type)
        episode_value = (query.get("episode") or [""])[0] or fields.get(
            "episode", "")
        project, episode = self._generation_episode(episode_value)
        source_tool = (query.get("source_tool") or [""])[0] or fields.get(
            "source_tool") or None
        return canvas_generation.complete_upload(
            project, task_ref, filename, stream, size,
            source_tool=source_tool, episode=episode)

    def _archive_upload(self):
        if self.headers.get_all("Transfer-Encoding"):
            raise _RequestError(400, "不支持 Transfer-Encoding",
                                "UnsupportedTransferEncoding")
        raw_lengths = self.headers.get_all("Content-Length") or []
        if not raw_lengths:
            raise _RequestError(411, "缺少 Content-Length", "LengthRequired")
        if len(raw_lengths) != 1 or "," in raw_lengths[0]:
            raise _RequestError(400, "Content-Length 不唯一",
                                "InvalidContentLength")
        try:
            size = int(raw_lengths[0])
        except ValueError as exc:
            raise _RequestError(400, "Content-Length 无效",
                                "InvalidContentLength") from exc
        if size < 1:
            raise _RequestError(400, "上传内容不能为空",
                                "InvalidContentLength")
        if size > canvas_archive.MAX_ARCHIVE_BYTES:
            raise _RequestError(413, "上传内容超过 512MiB 上限",
                                "PayloadTooLarge")
        content_type = (self.headers.get("Content-Type") or "").split(
            ";")[0].strip().lower()
        if content_type != "application/octet-stream":
            raise _RequestError(415, "上传必须是 application/octet-stream",
                                "UnsupportedType")
        query = self._archive_query()
        shot_id = self._archive_shot_id(self._archive_argument(query, "shot_id"))
        episode = self._archive_argument(query, "episode")
        filename = self._archive_argument(query, "filename")
        kind = self._archive_argument(query, "kind")
        source_tool_values = query.get("source_tool")
        source_tool = source_tool_values[0] if source_tool_values else ""
        project, episode = self._archive_epoch(episode)
        timeout = float(getattr(self.server, "upload_timeout",
                                ARCHIVE_UPLOAD_TIMEOUT))
        previous = self.connection.gettimeout()
        self.connection.settimeout(timeout)
        try:
            return canvas_archive.archive_upload(
                project, shot_id, episode, filename, kind, source_tool,
                _BodyReader(self.rfile, size), size)
        finally:
            try:
                self.connection.settimeout(previous)
            except OSError:
                pass

    def _public_asset_upload(self):
        if self.headers.get_all("Transfer-Encoding"):
            raise _RequestError(400, "不支持 Transfer-Encoding",
                                "UnsupportedTransferEncoding")
        raw_lengths = self.headers.get_all("Content-Length") or []
        if not raw_lengths:
            raise _RequestError(411, "缺少 Content-Length", "LengthRequired")
        if len(raw_lengths) != 1 or "," in raw_lengths[0]:
            raise _RequestError(400, "Content-Length 不唯一",
                                "InvalidContentLength")
        try:
            size = int(raw_lengths[0])
        except ValueError as exc:
            raise _RequestError(400, "Content-Length 无效",
                                "InvalidContentLength") from exc
        if size < 1:
            raise _RequestError(400, "上传内容不能为空",
                                "InvalidContentLength")
        if size > canvas_archive.MAX_ARCHIVE_BYTES:
            raise _RequestError(413, "上传内容超过 512MiB 上限",
                                "PayloadTooLarge")
        content_type = (self.headers.get("Content-Type") or "").split(
            ";")[0].strip().lower()
        if content_type != "application/octet-stream":
            raise _RequestError(415, "上传必须是 application/octet-stream",
                                "UnsupportedType")
        query = self._archive_query()
        if query.get("id"):
            public_id = self._archive_argument(query, "id")
        else:
            public_id = self._archive_argument(query, "public_asset_id")
        filename = self._archive_argument(query, "filename")
        source_tool = (query.get("source_tool") or [""])[0]
        prompt = (query.get("prompt") or [""])[0]
        revision_note = (query.get("revision_note") or [""])[0]
        timeout = float(getattr(self.server, "upload_timeout",
                                ARCHIVE_UPLOAD_TIMEOUT))
        previous = self.connection.gettimeout()
        self.connection.settimeout(timeout)
        try:
            return canvas_assets.upload_public_asset(
                self.server.project, public_id, filename,
                _BodyReader(self.rfile, size), size, source_tool, prompt,
                revision_note)
        finally:
            try:
                self.connection.settimeout(previous)
            except OSError:
                pass

    def do_GET(self):
        if not self._check_host():
            return
        path = urlsplit(self.path).path
        project = self.server.project
        try:
            if path == "/api/archive":
                self._archive_list()
            elif path == "/api/session":
                self._session()
            elif path == "/api/episodes":
                self._send_json(200, {
                    "episodes": [
                        {"id": episode}
                        for episode in canvas_shots.list_episodes(project)
                    ],
                    "active_episode": self.server.active_episode,
                })
            elif path == "/api/episodes/script":
                query = self._archive_query()
                episode = self._archive_argument(query, "episode")
                self._send_json(200, canvas_shots.get_episode_script(
                    project, episode))
            elif path == "/api/seam":
                left, right, _ = self._seam_query()
                self._send_json(200, self._seam_response(
                    canvas_seams.get_seam(project, left, right)))
            elif path == "/api/seam/frame":
                self._seam_frame()
            elif path == "/api/shots":
                self._send_json(200, canvas_shots.list_shots(
                    project, episode=self.server.active_episode))
            elif path.startswith("/api/shots/"):
                shot_id = path[len("/api/shots/"):]
                if not ID_RE.fullmatch(shot_id):
                    raise canvas_shots.ShotNotFoundError("镜头 ID 无效")
                self._send_json(200, canvas_shots.get_shot(project, shot_id))
            elif path == "/api/public-assets":
                self._send_json(200, {
                    "assets": canvas_assets.list_public_assets(project)})
            elif path == "/api/public-assets/image":
                query = self._archive_query()
                asset_id = (query.get("asset_id") or query.get("id") or [""])[0]
                metadata = canvas_assets.get_image_metadata(project, asset_id)
                if not metadata:
                    raise canvas_assets.PublicAssetNotFoundError(
                        f"公共素材图片不存在: {asset_id}")
                self._send_json(200, metadata)
            elif path in ("/api/public-assets/images",
                          "/api/public-assets/candidates"):
                query = self._archive_query()
                public_id = (
                    query.get("id") or query.get("public_asset_id") or [""]
                )[0]
                if not public_id:
                    raise _RequestError(400, "缺少参数: id")
                self._send_json(200, canvas_assets.list_public_asset_images(
                    project, public_id))
            elif path in ("/api/shot/images", "/api/shot/image/candidates"):
                query = self._archive_query()
                shot_id = self._archive_shot_id(
                    self._archive_argument(query, "shot_id"))
                episode = (query.get("episode") or [""])[0] or None
                self._send_json(200, canvas_assets.list_shot_image_candidates(
                    project, shot_id, episode=episode))
            elif path == "/api/shot/public-assets":
                query = self._archive_query()
                shot_id = self._archive_shot_id(
                    self._archive_argument(query, "shot_id"))
                project, episode = self._session_snapshot()
                requested = (query.get("episode") or [""])[0]
                if requested:
                    project, episode = self._archive_epoch(requested)
                shot = canvas_shots.get_shot(project, shot_id)
                if shot["episode_id"] != episode:
                    raise _RequestError(409, "当前分集与镜头不一致",
                                        "EpisodeMismatch")
                self._send_json(
                    200,
                    canvas_assets.get_shot_public_asset_pool(
                        project, shot_id, episode=episode),
                )
            elif path == "/api/shot/image":
                query = self._archive_query()
                shot_id = (query.get("shot_id") or [""])[0] or None
                asset_id = (
                    query.get("asset_id") or query.get("id") or [""]
                )[0] or None
                if shot_id is None and asset_id is None:
                    raise _RequestError(400, "缺少参数: shot_id")
                if shot_id is not None:
                    shot_id = self._archive_shot_id(shot_id)
                metadata = canvas_assets.get_shot_image_metadata(
                    project, shot_id=shot_id, asset_id=asset_id)
                if not metadata:
                    raise canvas_assets.PublicAssetNotFoundError(
                        "镜头主参考不存在")
                self._send_json(200, metadata)
            elif path == "/api/generation-tasks":
                self._generation_task_list()
            elif path == "/api/inbox":
                self._send_json(200, canvas_project.list_inbox(
                    project, _associated_asset_ids(project)))
            elif path == "/api/assets":
                self._send_json(200, _list_assets(project))
            elif path == "/api/delivery":
                self._send_json(200, canvas_shots.export_edit_list(
                    project, episode=self.server.active_episode))
            elif path == "/api/storyboard/export.csv":
                project, episode = self._session_snapshot()
                self._send_csv(
                    canvas_storyboard_formats.export_csv(project, episode),
                    canvas_storyboard_formats.export_filename(episode))
            elif path.startswith("/media/"):
                self.serve_media(path[len("/media/"):])
            elif path in STATIC_ROUTES:
                self._serve_static(STATIC_ROUTES[path])
            else:
                self._send_json(404, {"error": "未找到资源", "type": "NotFound"})
        except _RequestError as exc:
            self._send_json(exc.status, {"error": str(exc), "type": exc.kind})
        except canvas_project.CanvasError as exc:
            self._send_error(exc)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _session(self):
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin and origin not in self.server.allowed_origins:
            self._send_json(403, {"error": "会话只提供给同源界面",
                                  "type": "ForbiddenOrigin"})
            return
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if site and site not in ("same-origin", "none"):
            self._send_json(403, {"error": "会话只提供给同源界面",
                                  "type": "ForbiddenOrigin"})
            return
        host = (self.headers.get("Host") or "").strip().lower()
        self._send_json(200, {
            "token": self.server.token,
            "token_header": "X-Canvas-Token",
            "origin": f"http://{host}",
            "project": self.server.project.name,
            "create_project": self.server.project_library is not None,
            "library_path": (
                os.fspath(self.server.project_library)
                if self.server.project_library is not None else None
            ),
            "active_episode": self.server.active_episode,
        })

    def _seam_query(self):
        query = parse_qs(urlsplit(self.path).query)
        left = (query.get("left") or [""])[0]
        right = (query.get("right") or [""])[0]
        if not ID_RE.fullmatch(left) or not ID_RE.fullmatch(right):
            raise canvas_seams.SeamSelectionError("接缝镜头 ID 无效")
        return left, right, query

    def _seam_response(self, seam):
        payload = dict(seam)
        pair = f"left={seam['left_shot_id']}&right={seam['right_shot_id']}"
        payload["left_frame_url"] = f"/api/seam/frame?{pair}&side=left"
        payload["right_frame_url"] = f"/api/seam/frame?{pair}&side=right"
        return payload

    def _seam_frame(self):
        left, right, query = self._seam_query()
        side = (query.get("side") or [""])[0]
        if side not in ("left", "right"):
            raise canvas_seams.InvalidSeamError("接缝边界方向必须是 left 或 right")
        seam = canvas_seams.get_seam(self.server.project, left, right)
        asset_id = (seam["left_video_asset_id"] if side == "left"
                    else seam["right_video_asset_id"])
        # Pair sides refer to shot position, not the boundary of each clip.
        clip_edge = "right" if side == "left" else "left"
        frame = canvas_seams.extract_boundary(self.server.project, asset_id, clip_edge)
        self._send_png(frame["path"])

    def _send_png(self, path):
        try:
            resolved = Path(path).resolve(strict=True)
            root = self.server.project.root.resolve(strict=True)
        except (OSError, RuntimeError):
            self._send_json(404, {"error": "边界帧不可用", "type": "SeamCacheError"})
            return
        if (resolved.suffix.lower() != ".png"
                or not canvas_project._is_within(root, resolved)
                or not resolved.is_file()):
            self._send_json(404, {"error": "边界帧不可用", "type": "SeamCacheError"})
            return
        try:
            body = resolved.read_bytes()
        except OSError:
            self._send_json(404, {"error": "边界帧不可用", "type": "SeamCacheError"})
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _serve_static(self, name):
        try:
            base = Path(self.server.web_dir).resolve(strict=True)
            resolved = (base / name).resolve(strict=True)
        except (OSError, RuntimeError):
            self._send_plain(404, "未找到资源")
            return
        if resolved.parent != base or not resolved.is_file():
            self._send_plain(404, "未找到资源")
            return
        content_type = {
            "index.html": "text/html; charset=utf-8",
            "style.css": "text/css; charset=utf-8",
            "app.js": "text/javascript; charset=utf-8",
            "image-workspace.js": "text/javascript; charset=utf-8",
        }[name]
        try:
            size = resolved.stat().st_size
        except OSError:
            self._send_plain(404, "未找到资源")
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            with resolved.open("rb") as handle:
                remaining = size
                while remaining > 0:
                    chunk = handle.read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _range_error(self, size):
        body = json.dumps({"error": "字节范围无效", "type": "InvalidRange"}).encode("utf-8")
        self.send_response(416)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Range", f"bytes */{size}")
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self.wfile.write(body)

    def _parse_range(self, value, size):
        if value is None:
            return 0, size - 1, False
        match = RANGE_RE.fullmatch(value.strip())
        if not match or size <= 0 or (not match.group(1) and not match.group(2)):
            raise ValueError("invalid range")
        first, last = match.groups()
        if not first:
            suffix = int(last)
            if suffix <= 0:
                raise ValueError("invalid range")
            start = max(0, size - suffix)
            end = size - 1
        else:
            start = int(first)
            end = int(last) if last else size - 1
            if start >= size or end < start:
                raise ValueError("invalid range")
            end = min(end, size - 1)
        return start, end, True

    def serve_media(self, asset_id=None):
        if asset_id is None:
            path = urlsplit(self.path).path
            asset_id = path[len("/media/"):] if path.startswith("/media/") else ""
        asset_id = str(asset_id).strip()
        if not ID_RE.fullmatch(asset_id):
            self._send_json(404, {"error": "媒体 ID 无效", "type": "NotFound"})
            return
        try:
            resolved = canvas_project.resolve_asset(self.server.project, asset_id)
        except canvas_project.CanvasError as exc:
            self._send_error(exc)
            return
        content_type = CONTENT_TYPES.get(resolved.suffix.lower())
        if content_type is None:
            self._send_json(404, {"error": "媒体类型不支持", "type": "NotFound"})
            return
        try:
            size = resolved.stat().st_size
        except OSError:
            self._send_json(404, {"error": "媒体文件缺失", "type": "AssetMissingError"})
            return
        try:
            start, end, partial = self._parse_range(self.headers.get("Range"), size)
        except ValueError:
            self._range_error(size)
            return
        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            with resolved.open("rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_POST(self):
        if not self._check_host() or not self._check_origin() or not self._check_token():
            self.close_connection = True
            return
        path = urlsplit(self.path).path
        try:
            if path == "/api/archive/upload":
                self.close_connection = True
                result = self._archive_upload()
            elif path == "/api/public-assets/upload":
                self.close_connection = True
                result = self._public_asset_upload()
            elif ((self._generation_task_path(path) or ("", ""))[1]
                  == "complete"
                  and (self.headers.get("Content-Type") or "").split(
                      ";")[0].strip().lower() == "multipart/form-data"):
                self.close_connection = True
                result = self._generation_complete_upload(path)
            else:
                payload = self._read_json()
                result = self._dispatch_post(path, payload)
            if isinstance(result, tuple):
                self._send_json(result[0], result[1])
            else:
                self._send_json(200, result)
        except _RequestError as exc:
            self._send_json(exc.status, {"error": str(exc), "type": exc.kind})
        except canvas_project.CanvasError as exc:
            self._send_error(exc)
        except TimeoutError:
            self.close_connection = True
            try:
                self._send_json(408, {"error": "上传超时", "type": "Timeout"})
            except OSError:
                return
        except (BrokenPipeError, ConnectionResetError):
            return

    def _dispatch_post(self, path, payload):
        project = self.server.project
        if path == "/api/generation-tasks":
            project, episode = self._generation_episode(
                payload.get("episode"))
            return canvas_generation.create_task(
                project,
                _required(payload, "target_type"),
                _required(payload, "target_id"),
                provider=payload.get("provider"),
                prompt=payload.get("prompt", ""),
                revision_note=payload.get("revision_note", ""),
                source_description=payload.get("source_description"),
                episode=episode,
            )
        matched = self._generation_task_path(path)
        if matched is not None:
            task_ref, action = matched
            project, episode = self._generation_episode(
                payload.get("episode"))
            if action == "cancel":
                return canvas_generation.cancel_task(
                    project, task_ref, episode=episode)
            relative_path = payload.get("relative_path")
            if relative_path is None:
                relative_path = payload.get("path", payload.get("file"))
            return canvas_generation.complete_task(
                project, task_ref, relative_path,
                source_tool=payload.get("source_tool"), episode=episode)
        if path == "/api/archive/inbox":
            shot_id = self._archive_shot_id(_required(payload, "shot_id"))
            episode = self._archive_text(_required(payload, "episode"), "分集 ID")
            kind = self._archive_text(_required(payload, "kind"), "归档类型")
            relative_path = self._archive_text(
                _required(payload, "relative_path"), "相对路径")
            source_tool = self._archive_text(
                payload.get("source_tool", ""), "来源工具", allow_empty=True)
            project, episode = self._archive_epoch(episode)
            return canvas_archive.archive_inbox(
                project, shot_id, episode, relative_path, kind, source_tool)
        if path == "/api/public-assets/create":
            template = payload.get("template") if "template" in payload else None
            return canvas_assets.create_public_asset(
                project, _required(payload, "category"),
                _required(payload, "name"),
                payload.get("description", ""), template=template)
        if path == "/api/public-assets/patch":
            updates = {}
            if "description" in payload:
                updates["description"] = payload["description"]
            if "template" in payload:
                updates["template"] = payload["template"]
            return canvas_assets.patch_public_asset(
                project, _required(payload, "id"), **updates)
        if path == "/api/public-assets/delete":
            return canvas_assets.delete_public_asset(
                project, _required(payload, "id"))
        if path == "/api/public-assets/extract":
            return canvas_assets.extract_public_assets(project)
        if path == "/api/public-assets/inbox":
            return canvas_assets.inbox_public_asset(
                project, _required(payload, "id"),
                _required(payload, "relative_path"),
                payload.get("source_tool", ""),
                payload.get("prompt", ""),
                payload.get("revision_note", ""))
        if path == "/api/public-assets/select":
            return canvas_assets.select_public_asset_image(
                project, _required(payload, "id"),
                _required(payload, "asset_id"))
        if path == "/api/shot/public-assets":
            shot_id = self._archive_shot_id(_required(payload, "shot_id"))
            if "public_asset_ids" in payload:
                public_asset_ids = payload["public_asset_ids"]
            elif "selected_ids" in payload:
                public_asset_ids = payload["selected_ids"]
            else:
                raise _RequestError(400, "缺少字段: public_asset_ids")
            project, episode = self._session_snapshot()
            if payload.get("episode") is not None:
                project, episode = self._archive_epoch(payload["episode"])
            shot = canvas_shots.get_shot(project, shot_id)
            if shot["episode_id"] != episode:
                raise _RequestError(409, "当前分集与镜头不一致",
                                    "EpisodeMismatch")
            return canvas_assets.set_shot_public_asset_ids(
                project, shot_id, public_asset_ids, episode=episode)
        if path == "/api/shot/image/select":
            return canvas_assets.select_shot_image(
                project, _required(payload, "shot_id"),
                _required(payload, "asset_id"),
                episode=payload.get("episode"))
        if path in ("/api/shot/image", "/api/shot/image/metadata"):
            shot_id = _required(payload, "shot_id")
            updates = {
                key: payload[key] for key in canvas_assets.METADATA_FIELDS
                if key in payload
            }
            return canvas_assets.update_shot_image_metadata(
                project, shot_id, updates, asset_id=payload.get("asset_id"))
        if path in ("/api/public-assets/image", "/api/public-assets/metadata"):
            asset_id = payload.get("asset_id", payload.get("id"))
            if asset_id is None:
                raise _RequestError(400, "缺少字段: asset_id")
            updates = {
                key: payload[key] for key in canvas_assets.METADATA_FIELDS
                if key in payload
            }
            return canvas_assets.update_image_metadata(
                project, asset_id, updates)
        if path == "/api/project/new":
            library = self.server.project_library
            if library is None:
                raise _RequestError(403, "当前演示会话未配置可写项目库",
                                    "ProjectCreateDisabled")
            project = canvas_project.new_project(library, _required(payload, "name"))
            with self.server.session_lock:
                self.server.project = project
                self.server.active_episode = canvas_shots.DEFAULT_EPISODE
            return {"created": True, "project": project.name}
        if path == "/api/episodes":
            return canvas_shots.create_episode(
                project, _required(payload, "id"))
        if path == "/api/episodes/select":
            episode = canvas_shots.require_episode(
                project, _required(payload, "id"))
            with self.server.session_lock:
                self.server.active_episode = episode
            return {"active_episode": episode}
        if path == "/api/episodes/script":
            return canvas_shots.set_episode_script(
                project, _required(payload, "episode"),
                _required(payload, "script_text"))
        if path == "/api/storyboard/patch":
            return canvas_shots.patch_storyboard(
                project, _required(payload, "episode"),
                _required(payload, "shot_id"),
                _required(payload, "fields"))
        if path == "/api/storyboard/reorder":
            return canvas_shots.reorder_storyboard(
                project, _required(payload, "episode"),
                _required(payload, "shot_ids"))
        if path == "/api/storyboard/copy":
            return canvas_shots.copy_shot(
                project, _required(payload, "episode"),
                _required(payload, "shot_id"))
        if path == "/api/storyboard/import/preview":
            episode = payload.get("episode")
            if episode is None:
                episode = self.server.active_episode
            return canvas_import.preview(
                project,
                payload.get("text"),
                episode=episode,
                filename=payload.get("filename"),
                file_base64=payload.get("file_base64"),
            )
        if path == "/api/storyboard/import/commit":
            episode = payload.get("episode")
            if episode is None:
                episode = self.server.active_episode
            result = canvas_import.commit(
                project,
                payload.get("text"),
                episode=episode,
                filename=payload.get("filename"),
                file_base64=payload.get("file_base64"),
            )
            return (200 if result["ok"] else 400), result
        if path == "/api/shots":
            return canvas_shots.create_shot(
                project, payload.get("title"),
                episode=self.server.active_episode,
                order=payload.get("order"),
                after_shot_id=payload.get("after_shot_id"),
                references=payload.get("references"),
                prompt=payload.get("prompt", ""), model=payload.get("model", ""),
                duration=payload.get("duration"), batch=payload.get("batch", ""),
                description=payload.get("description", ""))
        if path == "/api/shot/visibility":
            return canvas_shots.set_shot_visibility(
                project, _required(payload, "shot_id"),
                _required(payload, "deleted"))
        if path == "/api/shot/description":
            return canvas_shots.set_shot_description(
                project, _required(payload, "shot_id"),
                _required(payload, "description"))
        if path == "/api/shot/storyboard":
            return canvas_shots.set_shot_storyboard(
                project, _required(payload, "shot_id"),
                _required(payload, "description"),
                _required(payload, "shot_size"),
                _required(payload, "camera_move"),
                _required(payload, "planned_duration"))
        if path == "/api/seam/bridge":
            return self._seam_response(canvas_seams.record_bridge(
                project, _required(payload, "left"),
                _required(payload, "right")))
        if path == "/api/fork":
            return canvas_shots.fork_take(
                project, _required(payload, "shot_id"),
                source_take_id=payload.get("source_take_id"))
        if path == "/api/draft":
            updates = {key: payload[key] for key in
                       ("prompt", "references", "model", "duration", "batch")
                       if key in payload}
            return canvas_shots.update_draft(
                project, _required(payload, "shot_id"),
                _required(payload, "take_id"), **updates)
        if path == "/api/assets/register":
            relative_path = payload.get("relative_path", payload.get("path"))
            if relative_path is None:
                raise _RequestError(400, "缺少字段: relative_path")
            return canvas_project.register_asset(project, relative_path)
        if path == "/api/attach":
            return canvas_shots.attach_video(
                project, _required(payload, "shot_id"),
                _required(payload, "take_id"),
                _required(payload, "video_asset_id"),
                confirm_references=payload.get("confirm_references", False))
        if path == "/api/select":
            return canvas_shots.set_edit_take(
                project, _required(payload, "shot_id"),
                _required(payload, "take_id"))
        if path == "/api/review":
            return canvas_shots.mark_review(
                project, _required(payload, "shot_id"),
                _required(payload, "take_id"),
                _required(payload, "decision"), note=payload.get("note"))
        if path == "/api/delivery/snapshot":
            return canvas_shots.snapshot_delivery(
                project, payload.get("note", ""),
                episode=self.server.active_episode)
        if path == "/api/delivery/export":
            project, episode = self._archive_epoch(
                _required(payload, "episode"))
            return canvas_delivery.export_davinci(project, episode)
        raise _RequestError(404, "未知接口", "NotFound")


def _runtime_library(args):
    """Resolve the writable project library without inspecting the filesystem."""
    if args.library is not None:
        library = Path(args.library).expanduser()
    elif args.demo is None:
        library = DEFAULT_LIBRARY
    else:
        return None
    if args.demo is not None:
        production_drive = DEFAULT_LIBRARY.drive.lower()
        if (_norm(library) == _norm(DEFAULT_LIBRARY)
                or (Path(os.path.abspath(library)).drive.lower() == production_drive
                    and production_drive)):
            raise canvas_project.CanvasError("演示模式不能使用生产项目库所在磁盘")
    return library


def main(argv=None):
    parser = argparse.ArgumentParser(description="Drama Canvas 本地服务")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--new", metavar="NAME")
    group.add_argument("--open", metavar="ROOT")
    group.add_argument("--demo", metavar="ROOT", nargs="?", const="", default=None)
    parser.add_argument("--library", default=None)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    try:
        library = _runtime_library(args)
        if args.new is not None:
            project = canvas_project.new_project(library, args.new)
        elif args.open is not None:
            root = Path(args.open).expanduser()
            _refuse_library_path(root, library)
            project = canvas_project.open_project(root)
        else:
            root = (Path(args.demo).expanduser() if args.demo
                    else Path(tempfile.mkdtemp(prefix="drama-canvas-demo-")))
            _refuse_library_path(
                root, library if library is not None else DEFAULT_LIBRARY)
            project = seed_demo(root)
        server = build_server(project, port=args.port, library=library)
    except (canvas_project.CanvasError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    host, port = server.server_address[:2]
    print(f"Drama Canvas: http://{host}:{port}/ （Ctrl+C 停止）", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
