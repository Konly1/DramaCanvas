"""Stdio MCP regression tests using a disposable seeded canvas server."""

import http.client
import json
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app

PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
TOKEN = "mcp-test-token"


class McpCanvasStdioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-mcp-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "demo-project"
        self.project = app.seed_demo(self.root)
        self.token = TOKEN
        self.server = app.build_server(self.project, port=0, token=self.token)
        self.port = self.server.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self.server_thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )
        self.server_thread.start()
        self.addCleanup(self._stop_server)

        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(ROOT / "mcp_canvas.py"),
                "--port",
                str(self.port),
            ],
            cwd=str(ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self.addCleanup(self._stop_proc)
        self.stdout_queue = queue.Queue()
        self.stderr_tail = deque(maxlen=100)
        self.stdout_thread = threading.Thread(target=self._read_stdout, daemon=True)
        self.stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self.stdout_thread.start()
        self.stderr_thread.start()
        self.next_id = 1

    def _stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(5)

    def _stop_proc(self):
        proc = self.proc
        if proc.poll() is None:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
        for stream in (proc.stdout, proc.stderr):
            try:
                stream.close()
            except (OSError, ValueError):
                pass

    def _read_stdout(self):
        try:
            for line in self.proc.stdout:
                self.stdout_queue.put(line)
        finally:
            self.stdout_queue.put(None)

    def _read_stderr(self):
        try:
            for line in self.proc.stderr:
                self.stderr_tail.append(line.rstrip())
        except (OSError, ValueError):
            pass

    def _stderr_text(self):
        return "\n".join(self.stderr_tail)

    def _send(self, message):
        if self.proc.poll() is not None:
            self.fail(f"MCP process exited early: {self._stderr_text()}")
        try:
            self.proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            self.fail(f"MCP stdin closed: {self._stderr_text()}")

    def _receive(self, timeout=15):
        try:
            line = self.stdout_queue.get(timeout=timeout)
        except queue.Empty:
            self.fail(
                "Timed out waiting for MCP response; "
                f"process={self.proc.poll()}; stderr={self._stderr_text()}"
            )
        if line is None:
            self.fail(f"MCP stdout closed; stderr={self._stderr_text()}")
        line = line.strip()
        if not line:
            return self._receive(timeout)
        return json.loads(line)

    def _request(self, method, params=None, request_id=None):
        if request_id is None:
            request_id = self.next_id
            self.next_id += 1
        self._send(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": method,
                "params": params or {},
            }
        )
        return self._receive()

    def _initialize(self, version=PROTOCOL_VERSIONS[-1]):
        response = self._request(
            "initialize",
            {
                "protocolVersion": version,
                "capabilities": {},
                "clientInfo": {"name": "mcp-canvas-tests", "version": "1"},
            },
        )
        self.assertIn("result", response, response)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return response

    def _call_tool(self, name, arguments):
        response = self._request(
            "tools/call", {"name": name, "arguments": arguments}
        )
        self.assertNotIn("error", response, response)
        result = response["result"]
        text = "".join(
            item.get("text", "")
            for item in result.get("content", [])
            if item.get("type") == "text"
        )
        return result, json.loads(text), text

    def _get_json(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            body = response.read()
        finally:
            conn.close()
        self.assertEqual(response.status, 200, body[:500])
        return json.loads(body.decode("utf-8"))

    def _shot(self, number):
        matches = [
            shot
            for shot in self._get_json("/api/shots")
            if shot["shot_number"] == number
        ]
        self.assertEqual(len(matches), 1, matches)
        return matches[0]

    def _write_candidates(self):
        image_dir = self.root / "02_镜头图片" / "021_开场"
        video_dir = self.root / "05_镜头视频" / "021_开场"
        start = image_dir / "candidate-start.png"
        end = image_dir / "candidate-end.png"
        video = video_dir / "candidate-take.webm"
        start.write_bytes(b"\x89PNG\r\n\x1a\nmcp-start")
        end.write_bytes(b"\x89PNG\r\n\x1a\nmcp-end")
        video.write_bytes(b"mcp-video-fixture")
        return (
            start.relative_to(self.root).as_posix(),
            end.relative_to(self.root).as_posix(),
            video.relative_to(self.root).as_posix(),
        )

    def _attach_args(self, start, end, video, **overrides):
        arguments = {
            "expected_project": "demo-project",
            "shot_number": "021",
            "start_image": start,
            "end_image": end,
            "video": video,
        }
        arguments.update(overrides)
        return arguments

    def test_initialize_versions_notification_ping_and_protocol_errors(self):
        for version in PROTOCOL_VERSIONS:
            response = self._request(
                "initialize",
                {
                    "protocolVersion": version,
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            )
            self.assertIn("result", response, response)
            self.assertEqual(response["result"]["protocolVersion"], version)
            self.assertIn("tools", response["result"]["capabilities"])
            self.assertEqual(
                response["result"]["serverInfo"]["name"], "drama-canvas-mcp"
            )

        response = self._request(
            "initialize", {"protocolVersion": "1999-01-01"}
        )
        self.assertEqual(
            response["result"]["protocolVersion"], PROTOCOL_VERSIONS[-1]
        )

        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        response = self._request("ping", {}, request_id=901)
        self.assertEqual(response["id"], 901)
        self.assertEqual(response["result"], {})

        response = self._request("tools/list", {})
        tools = response["result"]["tools"]
        self.assertEqual(
            [tool["name"] for tool in tools],
            ["list_canvas_shots", "attach_shot_candidate"],
        )
        self.assertTrue(all(tool["inputSchema"]["type"] == "object" for tool in tools))

        response = self._request("unknown/method", {})
        self.assertEqual(response["error"]["code"], -32601)
        response = self._request(
            "tools/call", {"name": "no_such_tool", "arguments": {}}
        )
        self.assertEqual(response["error"]["code"], -32602)

    def test_list_canvas_shots_reads_exact_project(self):
        self._initialize()
        result, payload, text = self._call_tool(
            "list_canvas_shots", {"expected_project": "demo-project"}
        )
        self.assertFalse(result.get("isError", False), text)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["project"], "demo-project")
        self.assertEqual(
            [shot["shot_number"] for shot in payload["shots"]], ["021", "022"]
        )
        self.assertTrue(all(shot["edit_take_id"] for shot in payload["shots"]))
        self.assertNotIn(self.token, text)

        result, payload, text = self._call_tool(
            "list_canvas_shots", {"expected_project": "other-project"}
        )
        self.assertTrue(result.get("isError"), text)
        self.assertIn("other-project", text)
        self.assertIn("demo-project", text)

    def test_preview_default_is_non_mutating_and_not_existence_check(self):
        self._initialize()
        start, end, video = self._write_candidates()
        shot = self._shot("021")
        before_detail = self._get_json(f"/api/shots/{shot['id']}")
        before_assets = self._get_json("/api/assets")

        result, payload, text = self._call_tool(
            "attach_shot_candidate", self._attach_args(start, end, video)
        )
        self.assertFalse(result.get("isError", False), text)
        self.assertEqual(payload["status"], "preview")
        self.assertFalse(payload["applied"])
        self.assertFalse(payload["writes_performed"])
        self.assertEqual(payload["action"], "would_attach_candidate")
        self.assertIn("not a file-existence check", payload["note"])
        self.assertEqual(self._get_json(f"/api/shots/{shot['id']}"), before_detail)
        self.assertEqual(self._get_json("/api/assets"), before_assets)

        image_dir = "02_镜头图片/021_开场"
        missing = self._attach_args(
            f"{image_dir}/missing-start.png",
            f"{image_dir}/missing-end.png",
            "05_镜头视频/021_开场/missing-take.webm",
        )
        result, payload, text = self._call_tool("attach_shot_candidate", missing)
        self.assertFalse(result.get("isError", False), text)
        self.assertEqual(payload["status"], "preview")
        self.assertIn("not a file-existence check", payload["note"])
        self.assertEqual(self._get_json(f"/api/shots/{shot['id']}"), before_detail)
        self.assertEqual(self._get_json("/api/assets"), before_assets)

    def test_apply_attaches_candidate_and_keeps_selection(self):
        self._initialize()
        start, end, video = self._write_candidates()
        shot = self._shot("021")
        before = self._get_json(f"/api/shots/{shot['id']}")
        before_edit = before["edit_take_id"]

        result, payload, text = self._call_tool(
            "attach_shot_candidate",
            self._attach_args(
                start, end, video, apply=True, prompt="candidate prompt"
            ),
        )
        self.assertFalse(result.get("isError", False), text)
        self.assertEqual(payload["status"], "attached")
        self.assertTrue(payload["applied"])
        self.assertEqual(payload["take"]["version"], 2)
        self.assertTrue(payload["references_confirmed"])
        self.assertEqual(
            [ref["role"] for ref in payload["references"]], ["start", "end"]
        )
        self.assertEqual(payload["selection"]["before_edit_take_id"], before_edit)
        self.assertFalse(payload["selection"]["changed"])
        self.assertEqual(payload["shot"]["edit_take_id"], before_edit)
        self.assertNotIn(self.token, text)

        after = self._get_json(f"/api/shots/{shot['id']}")
        self.assertEqual(after["edit_take_id"], before_edit)
        self.assertEqual(len(after["takes"]), 2)
        new_take = next(
            take for take in after["takes"] if take["id"] == payload["take"]["id"]
        )
        self.assertEqual(new_take["status"], "attached")
        self.assertTrue(new_take["references_confirmed"])
        self.assertEqual(new_take["prompt"], "candidate prompt")
        self.assertEqual(
            [(ref["relative_path"], ref["role"]) for ref in new_take["references"]],
            [(start, "start"), (end, "end")],
        )
        self.assertEqual(new_take["video"]["relative_path"], video)
        self.assertTrue(new_take["video"]["available"])

    def test_apply_without_prompt_clears_inherited_generation_metadata(self):
        self._initialize()
        start, end, video = self._write_candidates()
        shot = self._shot("021")
        before = self._get_json(f"/api/shots/{shot['id']}")
        source = next(
            take
            for take in before["takes"]
            if take["id"] == before["edit_take_id"]
        )
        self.assertEqual(source["prompt"], "雨夜猫笼的开场")
        self.assertEqual(source["model"], "demo")
        self.assertEqual(source["duration"], 2.0)
        self.assertEqual(source["batch"], "demo")

        result, payload, text = self._call_tool(
            "attach_shot_candidate",
            self._attach_args(start, end, video, apply=True),
        )
        self.assertFalse(result.get("isError", False), text)
        self.assertEqual(payload["status"], "attached")

        after = self._get_json(f"/api/shots/{shot['id']}")
        candidate = next(
            take
            for take in after["takes"]
            if take["id"] == payload["take"]["id"]
        )
        self.assertEqual(candidate["prompt"], "")
        self.assertEqual(candidate["model"], "")
        self.assertIsNone(candidate["duration"])
        self.assertEqual(candidate["batch"], "")

        old = next(
            take for take in after["takes"] if take["id"] == source["id"]
        )
        for key in ("prompt", "model", "duration", "batch"):
            self.assertEqual(old[key], source[key], key)

    def test_repeat_apply_returns_already_present_without_writing(self):
        self._initialize()
        start, end, video = self._write_candidates()
        shot = self._shot("021")
        args = self._attach_args(start, end, video, apply=True)
        result, first, text = self._call_tool("attach_shot_candidate", args)
        self.assertFalse(result.get("isError", False), text)
        self.assertEqual(first["status"], "attached")

        before_detail = self._get_json(f"/api/shots/{shot['id']}")
        before_assets = self._get_json("/api/assets")
        result, second, text = self._call_tool("attach_shot_candidate", args)
        self.assertFalse(result.get("isError", False), text)
        self.assertEqual(second["status"], "already_present")
        self.assertFalse(second["applied"])
        self.assertFalse(second["writes_performed"])
        self.assertEqual(second["existing_take"]["version"], 2)
        self.assertEqual(self._get_json(f"/api/shots/{shot['id']}"), before_detail)
        self.assertEqual(self._get_json("/api/assets"), before_assets)
        self.assertNotIn(self.token, text)

    def test_wrong_project_and_invalid_paths_refused_without_mutation(self):
        self._initialize()
        start, end, video = self._write_candidates()
        shot = self._shot("021")
        before_detail = self._get_json(f"/api/shots/{shot['id']}")
        before_assets = self._get_json("/api/assets")

        cases = [
            (
                "wrong project",
                self._attach_args(
                    start, end, video, expected_project="not-this-project"
                ),
            ),
            (
                "unknown shot number",
                self._attach_args(start, end, video, shot_number="999"),
            ),
            (
                "absolute windows path",
                self._attach_args(
                    (self.root / start).as_posix(), end, video
                ),
            ),
            (
                "url",
                self._attach_args("https://example.com/start.png", end, video),
            ),
            (
                "parent traversal",
                self._attach_args("../escape.png", end, video),
            ),
            (
                "posix absolute",
                self._attach_args("/tmp/start.png", end, video),
            ),
            (
                "wrong image extension",
                self._attach_args(video, end, video),
            ),
            (
                "wrong video extension",
                self._attach_args(start, end, start),
            ),
        ]
        for label, args in cases:
            result, payload, text = self._call_tool(
                "attach_shot_candidate", args
            )
            self.assertTrue(result.get("isError"), (label, text))
            self.assertFalse(payload["applied"], (label, text))
            self.assertEqual(
                self._get_json(f"/api/shots/{shot['id']}"), before_detail, label
            )
            self.assertEqual(self._get_json("/api/assets"), before_assets, label)

        missing = self._attach_args(
            "02_镜头图片/021_开场/does-not-exist.png",
            "02_镜头图片/021_开场/also-missing.png",
            "05_镜头视频/021_开场/also-missing.webm",
            apply=True,
        )
        result, payload, text = self._call_tool(
            "attach_shot_candidate", missing
        )
        self.assertTrue(result.get("isError"), text)
        self.assertFalse(payload["applied"])
        self.assertFalse(payload["version_created"])
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(
            self._get_json(f"/api/shots/{shot['id']}"), before_detail
        )
        self.assertEqual(self._get_json("/api/assets"), before_assets)


if __name__ == "__main__":
    unittest.main()
