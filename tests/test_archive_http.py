import http.client
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode

import app
import canvas_archive


PNG = (app.FIXTURE_DIR / "start.png").read_bytes()
PENDING = "03_待归类/seam-021-022.png"
MISSING = object()


class ArchiveHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-archive-http-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "demo-project"
        self.project = app.seed_demo(self.root)
        self.pending_relative = "03_待归类/extra-pending.png"
        self.pending = self.root / self.pending_relative
        self.pending.write_bytes(PNG)
        self.server = app.build_server(self.project, port=0, token="test-token")
        self.port = self.server.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )
        self.thread.start()
        self.addCleanup(self._stop)

    def _stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def request(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response, response.read()
        finally:
            conn.close()

    def json_request(self, method, path, headers=None, payload=None):
        headers = dict(headers or {})
        body = None
        if payload is not None:
            headers.setdefault("Content-Type", "application/json")
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        response, data = self.request(method, path, headers, body)
        return response, json.loads(data.decode("utf-8"))

    def _auth_headers(self, token=True, origin=True):
        headers = {}
        if token:
            headers["X-Canvas-Token"] = "test-token"
        if origin:
            headers["Origin"] = self.origin
        return headers

    def _shot(self):
        response, shots = self.json_request("GET", "/api/shots")
        self.assertEqual(response.status, 200, shots)
        return shots[0]

    def _archive(self, shot_id):
        response, data = self.json_request(
            "GET", "/api/archive?" + urlencode({"shot_id": shot_id})
        )
        self.assertEqual(response.status, 200, data)
        return data

    def _upload_query(self, shot_id, episode="EP01", filename="upload.png",
                      kind="image", source_tool="unit-http"):
        return urlencode({
            "shot_id": shot_id,
            "episode": episode,
            "filename": filename,
            "kind": kind,
            "source_tool": source_tool,
        })

    def upload(self, shot_id, data=PNG, token=True, origin=True, **query):
        headers = self._auth_headers(token, origin)
        headers["Content-Type"] = "application/octet-stream"
        path = "/api/archive/upload?" + self._upload_query(shot_id, **query)
        response, body = self.request("POST", path, headers, data)
        return response, json.loads(body.decode("utf-8"))

    def inbox(self, shot_id, episode="EP01", relative_path=None,
              token=True, origin=True, source_tool="unit-http"):
        if relative_path is None:
            relative_path = self.pending_relative
        payload = {
            "shot_id": shot_id,
            "episode": episode,
            "kind": "image",
            "relative_path": relative_path,
        }
        if source_tool is not MISSING:
            payload["source_tool"] = source_tool
        headers = self._auth_headers(token, origin)
        return self.json_request("POST", "/api/archive/inbox", headers, payload)

    def raw_upload(self, extra_headers, body=b""):
        query = self._upload_query(self._shot()["id"])
        lines = [
            f"POST /api/archive/upload?{query} HTTP/1.1",
            f"Host: 127.0.0.1:{self.port}",
            f"Origin: {self.origin}",
            "X-Canvas-Token: test-token",
            "Connection: close",
        ] + extra_headers
        request = "\r\n".join(lines) + "\r\n\r\n"
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        try:
            sock.sendall(request.encode("ascii") + body)
            sock.shutdown(socket.SHUT_WR)
            chunks = []
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            sock.close()
        raw = b"".join(chunks)
        head, _, payload = raw.partition(b"\r\n\r\n")
        status = int(head.split(b"\r\n", 1)[0].split()[1])
        return status, json.loads(payload.decode("utf-8"))

    def test_upload_allows_missing_or_empty_source_tool(self):
        shot = self._shot()
        headers = self._auth_headers()
        headers["Content-Type"] = "application/octet-stream"
        base = {
            "shot_id": shot["id"],
            "episode": "EP01",
            "kind": "image",
        }
        for index, extra in enumerate(({}, {"source_tool": ""}), start=1):
            query = urlencode({**base, "filename": f"optional-{index}.png", **extra})
            response, body = self.request(
                "POST", "/api/archive/upload?" + query, headers, PNG
            )
            data = json.loads(body.decode("utf-8"))
            self.assertEqual(response.status, 200, data)
            self.assertEqual(data["source_tool"], "")
            self.assertTrue((self.root / data["relative_path"]).is_file())

    def test_upload_and_get_archive(self):
        shot = self._shot()
        self.assertEqual(self._archive(shot["id"]), [])

        response, result = self.upload(shot["id"])
        self.assertEqual(response.status, 200, result)
        self.assertEqual(result["shot_id"], shot["id"])
        self.assertEqual(result["episode"], "EP01")
        self.assertEqual(result["source_tool"], "unit-http")
        self.assertEqual(result["original_filename"], "upload.png")
        self.assertTrue((self.root / result["relative_path"]).is_file())

        listed = self._archive(shot["id"])
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["asset_id"], result["asset_id"])
        self.assertEqual(listed[0]["relative_path"], result["relative_path"])
        self.assertEqual(listed[0]["source_tool"], "unit-http")
        self.assertEqual(listed[0]["original_filename"], "upload.png")

        response, data = self.json_request("GET", "/api/archive")
        self.assertEqual(response.status, 400, data)

    def test_inbox_archives_pending_file(self):
        shot = self._shot()
        response, result = self.inbox(shot["id"])
        self.assertEqual(response.status, 200, result)
        self.assertTrue(result["source_removed"])
        self.assertFalse(self.pending.exists())

        listed = self._archive(shot["id"])
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["asset_id"], result["asset_id"])
        self.assertEqual(listed[0]["original_filename"], "extra-pending.png")

    def test_inbox_allows_missing_or_empty_source_tool(self):
        shot = self._shot()
        for index, source_tool in enumerate((MISSING, ""), start=1):
            relative_path = f"03_待归类/optional-inbox-{index}.png"
            pending = self.root / relative_path
            pending.write_bytes(PNG)
            response, result = self.inbox(
                shot["id"], relative_path=relative_path,
                source_tool=source_tool)
            self.assertEqual(response.status, 200, result)
            self.assertEqual(result["source_tool"], "")
            self.assertFalse(pending.exists())
            self.assertTrue((self.root / result["relative_path"]).is_file())

    def test_upload_and_inbox_require_token_and_origin(self):
        shot = self._shot()
        response, _ = self.upload(shot["id"], token=False)
        self.assertEqual(response.status, 403)
        response, _ = self.upload(shot["id"], origin=False)
        self.assertEqual(response.status, 403)
        response, _ = self.inbox(shot["id"], token=False)
        self.assertEqual(response.status, 403)
        response, _ = self.inbox(shot["id"], origin=False)
        self.assertEqual(response.status, 403)
        self.assertEqual(self._archive(shot["id"]), [])
        self.assertTrue(self.pending.is_file())

    def test_episode_mismatch_rejected(self):
        shot = self._shot()
        self.assertEqual(self.server.active_episode, "EP01")

        response, data = self.upload(shot["id"], episode="EP02")
        self.assertEqual(response.status, 409, data)
        self.assertEqual(data["type"], "EpisodeMismatch")
        response, data = self.inbox(shot["id"], episode="EP02")
        self.assertEqual(response.status, 409, data)
        self.assertEqual(data["type"], "EpisodeMismatch")

        self.assertEqual(self._archive(shot["id"]), [])
        self.assertTrue(self.pending.is_file())

    def test_upload_rejects_bad_framing_and_content_type(self):
        query = self._upload_query(self._shot()["id"])
        base = [
            f"POST /api/archive/upload?{query} HTTP/1.1",
            f"Host: 127.0.0.1:{self.port}",
            f"Origin: {self.origin}",
            "X-Canvas-Token: test-token",
            "Connection: close",
        ]

        status, data = self.raw_upload([
            "Transfer-Encoding: chunked",
            "Content-Type: application/octet-stream",
        ])
        self.assertEqual(status, 400, data)
        self.assertEqual(data["type"], "UnsupportedTransferEncoding")

        status, data = self.raw_upload([
            "Content-Length: 1",
            "Content-Length: 1",
            "Content-Type: application/octet-stream",
        ])
        self.assertEqual(status, 400, data)
        self.assertEqual(data["type"], "InvalidContentLength")

        status, data = self.raw_upload(["Content-Length: 0"])
        self.assertEqual(status, 400, data)
        self.assertEqual(data["type"], "InvalidContentLength")

        status, data = self.raw_upload([
            f"Content-Length: {canvas_archive.MAX_ARCHIVE_BYTES + 1}",
            "Content-Type: application/octet-stream",
        ])
        self.assertEqual(status, 413, data)
        self.assertEqual(data["type"], "PayloadTooLarge")

        status, data = self.raw_upload([
            "Content-Length: 1",
            "Content-Type: text/plain",
        ])
        self.assertEqual(status, 415, data)
        self.assertEqual(data["type"], "UnsupportedType")

        self.assertEqual(self._archive(self._shot()["id"]), [])
        self.assertEqual(len(base), 5)


if __name__ == "__main__":
    unittest.main()
