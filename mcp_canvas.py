"""Local stdio MCP server for attaching candidates to Drama Canvas shots.

The server speaks newline-delimited JSON-RPC 2.0 on stdin/stdout and only
talks to a loopback Drama Canvas HTTP server on 127.0.0.1.  It never uploads
files, copies media, reads file contents, or returns the canvas token.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.error import HTTPError, URLError
from urllib.request import (
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)

DEFAULT_PORT = 30027
SUPPORTED_PROTOCOL_VERSIONS = (
    "2024-11-05",
    "2025-03-26",
    "2025-06-18",
    "2025-11-25",
)
LATEST_PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[-1]
SERVER_NAME = "drama-canvas-mcp"
SERVER_VERSION = "1.0.0"
HTTP_TIMEOUT = 10.0
MAX_RESPONSE = 4 * 1024 * 1024
ROLE_START = "start"
ROLE_END = "end"
IMAGE_SUFFIXES = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
)
VIDEO_SUFFIXES = frozenset({".mp4", ".webm", ".mov", ".m4v", ".mkv"})
ILLEGAL_PATH_CHARS = frozenset('<>:"|?*')
PREVIEW_NOTE = (
    "Preview only: no POST requests were made. Path format and extension "
    "were checked, but this is not a file-existence check; the canvas "
    "server validates and registers files only when apply=true."
)
ALREADY_PRESENT_NOTE = (
    "No writes were performed: this video is already present on the shot."
)
_MISSING = object()


class ToolError(Exception):
    """A tool-level refusal or failure reported inside a tools/call result."""

    def __init__(
        self,
        message,
        *,
        status="error",
        applied=False,
        version_created=False,
        details=None,
    ):
        super().__init__(message)
        self.status = status
        self.applied = applied
        self.version_created = version_created
        self.details = dict(details or {})


class RpcError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code = code
        self.data = data


class CanvasHttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise CanvasHttpError(code, f"画布服务要求重定向，已拒绝: {code}")


class CanvasClient:
    def __init__(self, port):
        if isinstance(port, bool) or not isinstance(port, int):
            raise ValueError("端口必须是整数")
        if not 1 <= port <= 65535:
            raise ValueError("端口必须在 1-65535 之间")
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())
        self._token = None
        self._origin = None
        self.project = None

    def _decode(self, response, raw):
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise CanvasHttpError(
                response.status, "画布服务返回了无效 JSON"
            ) from exc
        if not isinstance(value, (dict, list)):
            raise CanvasHttpError(response.status, "画布服务返回了意外 JSON 类型")
        return value

    def _open(self, method, path, payload=None, auth=True):
        headers = {"Accept": "application/json"}
        data = None
        if auth:
            self.session()
            headers["X-Canvas-Token"] = self._token
            headers["Origin"] = self._origin
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with self._opener.open(request, timeout=HTTP_TIMEOUT) as response:
                if response.status != 200:
                    raise CanvasHttpError(
                        response.status, f"画布服务返回 HTTP {response.status}"
                    )
                return self._decode(response, response.read(MAX_RESPONSE))
        except HTTPError as exc:
            message = f"HTTP {exc.code}"
            try:
                parsed = json.loads(exc.read(MAX_RESPONSE).decode("utf-8"))
                if isinstance(parsed, dict) and parsed.get("error"):
                    message = str(parsed["error"])
            except (UnicodeDecodeError, ValueError, OSError):
                pass
            raise CanvasHttpError(exc.code, message) from None
        except (URLError, TimeoutError, OSError) as exc:
            raise CanvasHttpError(
                0, f"无法连接画布服务 {self.base}: {exc}"
            ) from None

    def session(self):
        if self._token is None:
            payload = self._open("GET", "/api/session", auth=False)
            token = payload.get("token")
            project = payload.get("project")
            origin = payload.get("origin")
            if not isinstance(token, str) or not token:
                raise CanvasHttpError(0, "画布会话没有返回令牌")
            if not isinstance(project, str) or not project:
                raise CanvasHttpError(0, "画布会话没有返回项目")
            if origin != self.base:
                raise CanvasHttpError(0, "画布会话来源不是本机回环地址")
            self._token = token
            self._origin = origin
            self.project = project
        return self.project

    def get(self, path):
        return self._open("GET", path)

    def post(self, path, payload):
        return self._open("POST", path, payload)


def _required_text(arguments, name):
    value = arguments.get(name, _MISSING)
    if value is _MISSING:
        raise ToolError(f"缺少参数: {name}", status="refused")
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
    ):
        raise ToolError(f"{name} 必须是非空文本且首尾无空白", status="refused")
    return value


def _relative_path(value, label, suffixes):
    if not isinstance(value, str):
        raise ToolError(f"{label} 必须是项目内相对路径文本", status="refused")
    if not value or value != value.strip():
        raise ToolError(f"{label} 不能为空或包含首尾空白", status="refused")
    if "\x00" in value or any(ord(char) < 32 for char in value):
        raise ToolError(f"{label} 包含空字符或控制字符", status="refused")
    lowered = value.lower()
    if (
        "://" in value
        or lowered.startswith("http:")
        or lowered.startswith("https:")
        or lowered.startswith("file:")
    ):
        raise ToolError(f"{label} 必须是项目内相对路径，不能是 URL", status="refused")
    windows = PureWindowsPath(value)
    if (
        windows.drive
        or windows.is_absolute()
        or value.startswith(("/", "\\"))
    ):
        raise ToolError(
            f"{label} 必须是项目内相对路径，不能是绝对路径", status="refused"
        )
    pure = PurePosixPath(value.replace("\\", "/"))
    if pure.is_absolute():
        raise ToolError(
            f"{label} 必须是项目内相对路径，不能是绝对路径", status="refused"
        )
    parts = pure.parts
    if not parts:
        raise ToolError(f"{label} 不能为空", status="refused")
    for part in parts:
        if part in ("", ".", ".."):
            raise ToolError(f"{label} 包含不明确的路径部分", status="refused")
        if part != part.rstrip(" ."):
            raise ToolError(
                f"{label} 包含 Windows 不允许的路径部分", status="refused"
            )
        if any(char in ILLEGAL_PATH_CHARS for char in part):
            raise ToolError(f"{label} 包含非法字符", status="refused")
    if parts[0] == ".canvas":
        raise ToolError(f"{label} 不能指向索引目录", status="refused")
    suffix = Path(parts[-1]).suffix.lower()
    if suffix not in suffixes:
        allowed = ", ".join(sorted(suffixes))
        raise ToolError(
            f"{label} 扩展名不受支持: {suffix or '(无扩展名)'}; 允许: {allowed}",
            status="refused",
        )
    return pure.as_posix(), suffix


def _path_key(relative_path):
    return PurePosixPath(relative_path.replace("\\", "/")).as_posix().casefold()


def _find_shot(client, shot_number):
    shots = client.get("/api/shots")
    if not isinstance(shots, list):
        raise ToolError("画布服务返回的镜头列表无效")
    matches = [
        shot
        for shot in shots
        if isinstance(shot, dict) and shot.get("shot_number") == shot_number
    ]
    if not matches:
        available = ", ".join(
            str(shot.get("shot_number"))
            for shot in shots
            if isinstance(shot, dict) and shot.get("shot_number")
        )
        raise ToolError(
            f"镜头编号不存在: {shot_number}; 现有编号: {available or '(无)'}",
            status="refused",
        )
    if len(matches) > 1:
        raise ToolError(f"镜头编号不唯一: {shot_number}", status="refused")
    shot = matches[0]
    if not isinstance(shot.get("id"), str) or not shot["id"]:
        raise ToolError("镜头列表缺少镜头 ID")
    detail = client.get(f"/api/shots/{shot['id']}")
    if not isinstance(detail, dict) or detail.get("id") != shot["id"]:
        raise ToolError("画布服务返回的镜头详情无效")
    if detail.get("shot_number") != shot_number:
        raise ToolError(f"镜头详情编号与列表不一致: {shot_number}", status="refused")
    return detail


def _find_duplicate_video(detail, video_relative):
    key = _path_key(video_relative)
    takes = detail.get("takes")
    if not isinstance(takes, list):
        return None
    for take in takes:
        if not isinstance(take, dict):
            continue
        video = take.get("video")
        if not isinstance(video, dict):
            continue
        relative = video.get("relative_path")
        if isinstance(relative, str) and _path_key(relative) == key:
            return {
                "take_id": take.get("id"),
                "version": take.get("version"),
                "video_asset_id": (
                    take.get("video_asset_id") or video.get("asset_id")
                ),
                "relative_path": relative,
            }
    return None


def _validate_registered(result, expected_type, expected_relative, label):
    if not isinstance(result, dict):
        raise ToolError(f"{label} 登记结果无效")
    asset_id = result.get("asset_id") or result.get("id")
    if not isinstance(asset_id, str) or not asset_id:
        raise ToolError(f"{label} 登记结果缺少素材 ID")
    asset_type = result.get("asset_type")
    if asset_type != expected_type:
        raise ToolError(
            f"{label} 实际登记类型是 {asset_type!r}，不是 {expected_type!r}"
        )
    relative = result.get("relative_path")
    if not isinstance(relative, str) or _path_key(relative) != _path_key(
        expected_relative
    ):
        raise ToolError(f"{label} 登记结果路径与提交路径不一致")
    if result.get("available") is not True:
        raise ToolError(f"{label} 登记后素材不可用")
    return {
        "asset_id": asset_id,
        "asset_type": asset_type,
        "relative_path": relative,
        "available": True,
    }


def _take_ref(payload):
    if not isinstance(payload, dict):
        return None
    take_id = payload.get("id")
    version = payload.get("version")
    if (
        isinstance(take_id, str)
        and take_id
        and isinstance(version, int)
        and not isinstance(version, bool)
    ):
        return {"id": take_id, "version": version}
    return None


def _reference_pairs(take):
    references = take.get("references")
    if not isinstance(references, list):
        return None
    pairs = []
    for item in references:
        if not isinstance(item, dict):
            return None
        pairs.append((item.get("asset_id"), item.get("role")))
    return pairs


def _validate_fork(payload, shot_id):
    if not isinstance(payload, dict):
        raise ToolError("fork 返回结果无效")
    ref = _take_ref(payload)
    if ref is None:
        raise ToolError("fork 返回结果缺少版本 ID 或版本号")
    if payload.get("shot_id") not in (None, shot_id):
        raise ToolError("fork 返回的镜头与目标镜头不一致")
    if payload.get("status") != "draft":
        raise ToolError("fork 返回的新版本不是草稿")
    if payload.get("video_asset_id") is not None:
        raise ToolError("fork 返回的新版本已带有视频，拒绝覆盖")
    return ref


def _validate_draft(payload, shot_id, take_id, expected_pairs, prompt):
    if not isinstance(payload, dict):
        raise ToolError("draft 返回结果无效")
    if payload.get("id") != take_id or payload.get("shot_id") != shot_id:
        raise ToolError("draft 返回的版本与新建草稿不一致")
    if payload.get("status") != "draft":
        raise ToolError("draft 返回的版本不是草稿")
    if payload.get("video_asset_id") is not None:
        raise ToolError("draft 返回的草稿不应带有视频")
    if _reference_pairs(payload) != expected_pairs:
        raise ToolError("draft 返回的参考素材与提交内容不一致")
    if payload.get("prompt") != prompt:
        raise ToolError("draft 返回的提示词与提交内容不一致")
    if payload.get("model") != "":
        raise ToolError("draft 返回的模型未被清空")
    if payload.get("duration") is not None:
        raise ToolError("draft 返回的时长未被清空")
    if payload.get("batch") != "":
        raise ToolError("draft 返回的批次未被清空")


def _validate_attach(payload, shot_id, take_id, video_asset_id, expected_pairs):
    if not isinstance(payload, dict):
        raise ToolError("attach 返回结果无效")
    if payload.get("id") != take_id or payload.get("shot_id") != shot_id:
        raise ToolError("attach 返回的版本与候选版本不一致")
    if payload.get("status") != "attached":
        raise ToolError("attach 返回的版本状态不是 attached")
    if payload.get("video_asset_id") != video_asset_id:
        raise ToolError("attach 返回的视频素材与提交素材不一致")
    if payload.get("references_confirmed") is not True:
        raise ToolError("attach 返回的参考确认标记未生效")
    if _reference_pairs(payload) != expected_pairs:
        raise ToolError("attach 返回的参考素材与提交内容不一致")
    video = payload.get("video")
    if not isinstance(video, dict) or video.get("asset_id") != video_asset_id:
        raise ToolError("attach 返回的视频素材信息无效")
    if video.get("available") is not True:
        raise ToolError("attach 后视频素材不可用")


def list_canvas_shots(client, arguments):
    expected_project = _required_text(arguments, "expected_project")
    project = client.session()
    if project != expected_project:
        raise ToolError(
            "项目不匹配: expected_project="
            f"{expected_project!r}，画布会话项目={project!r}",
            status="refused",
        )
    shots = client.get("/api/shots")
    if not isinstance(shots, list):
        raise ToolError("画布服务返回的镜头列表无效")
    items = []
    for shot in shots:
        if not isinstance(shot, dict):
            continue
        items.append(
            {
                "id": shot.get("id"),
                "shot_number": shot.get("shot_number"),
                "title": shot.get("title"),
                "description": shot.get("description"),
                "order": shot.get("order"),
                "edit_take_id": shot.get("edit_take_id"),
                "take_count": shot.get("take_count"),
                "latest_version": shot.get("latest_version"),
                "latest_status": shot.get("latest_status"),
            }
        )
    return {
        "status": "ok",
        "project": project,
        "shots": items,
    }


def attach_shot_candidate(client, arguments):
    expected_project = _required_text(arguments, "expected_project")
    shot_number = _required_text(arguments, "shot_number")
    start_relative, _ = _relative_path(
        arguments.get("start_image"), "start_image", IMAGE_SUFFIXES
    )
    end_relative, _ = _relative_path(
        arguments.get("end_image"), "end_image", IMAGE_SUFFIXES
    )
    video_relative, _ = _relative_path(
        arguments.get("video"), "video", VIDEO_SUFFIXES
    )
    prompt = arguments.get("prompt", _MISSING)
    if prompt is not None and prompt is not _MISSING:
        if not isinstance(prompt, str):
            raise ToolError("prompt 必须是文本", status="refused")
    apply = arguments.get("apply", False)
    if not isinstance(apply, bool):
        raise ToolError("apply 必须是布尔值", status="refused")

    project = client.session()
    if project != expected_project:
        raise ToolError(
            "项目不匹配: expected_project="
            f"{expected_project!r}，画布会话项目={project!r}",
            status="refused",
        )

    detail = _find_shot(client, shot_number)
    shot_id = detail["id"]
    edit_take_before = detail.get("edit_take_id")
    duplicate = _find_duplicate_video(detail, video_relative)

    summary = {
        "project": project,
        "shot": {
            "id": shot_id,
            "shot_number": detail.get("shot_number"),
            "title": detail.get("title"),
            "order": detail.get("order"),
            "edit_take_id": edit_take_before,
        },
        "candidate": {
            "start_image": {
                "relative_path": start_relative,
                "role": ROLE_START,
                "asset_type": "image",
            },
            "end_image": {
                "relative_path": end_relative,
                "role": ROLE_END,
                "asset_type": "image",
            },
            "video": {
                "relative_path": video_relative,
                "asset_type": "video",
            },
        },
        "prompt_supplied": prompt is not _MISSING and prompt is not None,
    }

    if duplicate is not None:
        return {
            "status": "already_present",
            "applied": False,
            "dry_run": not apply,
            "writes_performed": False,
            **summary,
            "existing_take": duplicate,
            "note": ALREADY_PRESENT_NOTE,
        }

    if not apply:
        return {
            "status": "preview",
            "applied": False,
            "dry_run": True,
            "writes_performed": False,
            **summary,
            "action": "would_attach_candidate",
            "note": PREVIEW_NOTE,
        }

    registered = {}
    failed_step = "register_start_image"
    try:
        for key, role, relative, expected_type in (
            ("start_image", ROLE_START, start_relative, "image"),
            ("end_image", ROLE_END, end_relative, "image"),
            ("video", None, video_relative, "video"),
        ):
            failed_step = f"register_{key}"
            result = client.post(
                "/api/assets/register", {"relative_path": relative}
            )
            info = _validate_registered(
                result, expected_type, relative, key
            )
            if role is not None:
                info["role"] = role
            registered[key] = info
    except (ToolError, CanvasHttpError) as exc:
        raise ToolError(
            f"登记素材失败（{failed_step}）: {exc}",
            status="failed",
            applied=False,
            details={
                "failed_step": failed_step,
                "registered_assets": registered,
                "writes_performed": bool(registered),
                "version_created": False,
            },
        ) from None

    expected_pairs = [
        (registered["start_image"]["asset_id"], ROLE_START),
        (registered["end_image"]["asset_id"], ROLE_END),
    ]

    fork_response = None
    created_take = None
    completed = []
    failed_step = "fork"
    try:
        fork_response = client.post("/api/fork", {"shot_id": shot_id})
        created_take = _take_ref(fork_response)
        _validate_fork(fork_response, shot_id)
        completed.append("fork")

        failed_step = "draft"
        draft_body = {
            "shot_id": shot_id,
            "take_id": created_take["id"],
            "references": [
                {"asset_id": asset_id, "role": role}
                for asset_id, role in expected_pairs
            ],
        }
        draft_body.update(prompt="" if prompt is _MISSING or prompt is None else prompt.strip(), model="", duration=None, batch="")
        draft_response = client.post("/api/draft", draft_body)
        _validate_draft(
            draft_response,
            shot_id,
            created_take["id"],
            expected_pairs,
            draft_body["prompt"],
        )
        completed.append("draft")

        failed_step = "attach"
        attach_response = client.post(
            "/api/attach",
            {
                "shot_id": shot_id,
                "take_id": created_take["id"],
                "video_asset_id": registered["video"]["asset_id"],
                "confirm_references": True,
            },
        )
        _validate_attach(
            attach_response,
            shot_id,
            created_take["id"],
            registered["video"]["asset_id"],
            expected_pairs,
        )
        completed.append("attach")

        failed_step = "verify"
        after = client.get(f"/api/shots/{shot_id}")
        if not isinstance(after, dict) or after.get("id") != shot_id:
            raise ToolError("附加后读取镜头详情失败")
        after_take = next(
            (
                take
                for take in after.get("takes", [])
                if isinstance(take, dict)
                and take.get("id") == created_take["id"]
            ),
            None,
        )
        if after_take is None:
            raise ToolError("附加后镜头详情中缺少候选版本")
        _validate_attach(
            after_take,
            shot_id,
            created_take["id"],
            registered["video"]["asset_id"],
            expected_pairs,
        )
        if after.get("edit_take_id") != edit_take_before:
            raise ToolError("附加候选后编辑选择发生了变化")
    except (ToolError, CanvasHttpError) as exc:
        if fork_response is not None:
            raise ToolError(
                f"候选版本已创建，但后续步骤失败（{failed_step}）: {exc}",
                status="partial",
                applied=True,
                version_created=True,
                details={
                    "created_take": created_take or {},
                    "completed_steps": completed,
                    "failed_step": failed_step,
                    "registered_assets": registered,
                },
            ) from None
        raise ToolError(
            f"创建候选版本失败（{failed_step}）: {exc}",
            status="failed",
            applied=False,
            version_created=False,
            details={
                "completed_steps": completed,
                "failed_step": failed_step,
                "registered_assets": registered,
            },
        ) from None

    return {
        "status": "attached",
        "applied": True,
        "dry_run": False,
        "writes_performed": True,
        "project": project,
        "shot": {
            "id": shot_id,
            "shot_number": detail.get("shot_number"),
            "title": detail.get("title"),
            "order": detail.get("order"),
            "edit_take_id": after.get("edit_take_id"),
        },
        "take": {
            "id": created_take["id"],
            "version": created_take["version"],
            "status": after_take.get("status"),
            "video_asset_id": after_take.get("video_asset_id"),
        },
        "candidate": summary["candidate"],
        "registered_assets": registered,
        "references": [
            {
                "asset_id": registered["start_image"]["asset_id"],
                "role": ROLE_START,
                "relative_path": start_relative,
                "asset_type": "image",
            },
            {
                "asset_id": registered["end_image"]["asset_id"],
                "role": ROLE_END,
                "relative_path": end_relative,
                "asset_type": "image",
            },
        ],
        "references_confirmed": True,
        "selection": {
            "before_edit_take_id": edit_take_before,
            "after_edit_take_id": after.get("edit_take_id"),
            "changed": False,
        },
        "completed_steps": completed,
    }


TOOLS = [
    {
        "name": "list_canvas_shots",
        "description": (
            "Read the shot list from the running local Drama Canvas at "
            "127.0.0.1:30027 after verifying the exact project name. "
            "Read-only; never returns the canvas token."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "expected_project": {
                    "type": "string",
                    "description": (
                        "Exact project name required to match /api/session."
                    ),
                }
            },
            "required": ["expected_project"],
            "additionalProperties": False,
        },
    },
    {
        "name": "attach_shot_candidate",
        "description": (
            "Preview or apply a candidate attachment to one exact existing "
            "stable shot number. Files must be project-relative image/image/"
            "video paths. Preview performs no POST. Apply registers the three "
            "files, forks a new version, sets confirmed start/end references, "
            "attaches the video, and never changes the edit selection."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "expected_project": {
                    "type": "string",
                    "description": (
                        "Exact project name required to match /api/session."
                    ),
                },
                "shot_number": {
                    "type": "string",
                    "description": (
                        "Exact existing stable shot number, e.g. '021'."
                    ),
                },
                "start_image": {
                    "type": "string",
                    "description": (
                        "Project-relative image path for the confirmed start "
                        "reference. URLs and absolute paths are refused."
                    ),
                },
                "end_image": {
                    "type": "string",
                    "description": (
                        "Project-relative image path for the confirmed end "
                        "reference. URLs and absolute paths are refused."
                    ),
                },
                "video": {
                    "type": "string",
                    "description": (
                        "Project-relative video path. URLs and absolute paths "
                        "are refused."
                    ),
                },
                "prompt": {
                    "type": "string",
                    "description": (
                        "Optional replacement prompt for the new candidate "
                        "version. Omit to keep the forked prompt."
                    ),
                },
                "apply": {
                    "type": "boolean",
                    "description": (
                        "Default false. Preview only. Set true only after the "
                        "user explicitly confirms the three supplied files."
                    ),
                    "default": False,
                },
            },
            "required": [
                "expected_project",
                "shot_number",
                "start_image",
                "end_image",
                "video",
            ],
            "additionalProperties": False,
        },
    },
]


def _error_payload(exc, tool_name=None):
    payload = {
        "status": exc.status,
        "applied": exc.applied,
        "version_created": exc.version_created,
        "error": str(exc),
    }
    payload.update(exc.details)
    if tool_name:
        payload["tool"] = tool_name
    return payload


def _tool_result(payload, is_error):
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": payload,
        "isError": is_error,
    }


def _rpc_error(request_id, code, message, data=None):
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


class McpServer:
    def __init__(self, port):
        self.client = CanvasClient(port)

    def _initialize(self, params):
        requested = params.get("protocolVersion")
        if not isinstance(requested, str):
            raise RpcError(-32602, "Invalid params: protocolVersion is required")
        version = (
            requested
            if requested in SUPPORTED_PROTOCOL_VERSIONS
            else LATEST_PROTOCOL_VERSION
        )
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": (
                "Local loopback-only Drama Canvas tools. Read shots or preview "
                "a candidate by default; set apply=true only after explicit "
                "user confirmation of the supplied start/end/video roles."
            ),
        }

    def _call_tool(self, params):
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not name:
            raise RpcError(-32602, "Invalid params: tool name is required")
        if not isinstance(arguments, dict):
            raise RpcError(
                -32602, "Invalid params: arguments must be an object"
            )
        try:
            if name == "list_canvas_shots":
                payload = list_canvas_shots(self.client, arguments)
            elif name == "attach_shot_candidate":
                payload = attach_shot_candidate(self.client, arguments)
            else:
                raise RpcError(-32602, f"Unknown tool: {name}")
        except ToolError as exc:
            return _tool_result(_error_payload(exc, name), True)
        except CanvasHttpError as exc:
            error = ToolError(
                f"画布服务请求失败: {exc}", status="error", applied=False
            )
            return _tool_result(_error_payload(error, name), True)
        return _tool_result(payload, False)

    def _dispatch(self, method, params):
        if method == "initialize":
            return self._initialize(params)
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "tools/call":
            return self._call_tool(params)
        raise RpcError(-32601, f"Method not found: {method}")

    def handle_line(self, line):
        try:
            message = json.loads(line)
        except ValueError:
            return _rpc_error(None, -32700, "Parse error")
        if not isinstance(message, dict):
            return _rpc_error(None, -32600, "Invalid Request")
        if "id" not in message:
            return None
        request_id = message["id"]
        if (
            message.get("jsonrpc") != "2.0"
            or not isinstance(message.get("method"), str)
        ):
            return _rpc_error(request_id, -32600, "Invalid Request")
        params = message.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return _rpc_error(
                request_id, -32602, "Invalid params: params must be an object"
            )
        try:
            result = self._dispatch(message["method"], params)
        except RpcError as exc:
            return _rpc_error(request_id, exc.code, str(exc), exc.data)
        except Exception as exc:
            return _rpc_error(
                request_id,
                -32603,
                "Internal error",
                {"detail": str(exc)},
            )
        return {"jsonrpc": "2.0", "id": request_id, "result": result}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Drama Canvas loopback stdio MCP server"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"loopback canvas port (default {DEFAULT_PORT})",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        print("端口必须在 1-65535 之间", file=sys.stderr)
        return 2
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8")
        except AttributeError:
            pass
    server = McpServer(args.port)
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        response = server.handle_line(line)
        if response is not None:
            sys.stdout.write(
                json.dumps(
                    response, ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            )
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
