import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

import app


class LoopbackHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-http-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "demo-project"
        self.project = app.seed_demo(self.root)
        self.server = app.build_server(self.project, port=0, token="test-token")
        self.port = self.server.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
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

    def write(self, path, payload, token=True, origin=True, extra=None):
        headers = dict(extra or {})
        if token:
            headers["X-Canvas-Token"] = self.server.token
        if origin:
            headers.setdefault("Origin", self.origin)
        return self.json_request("POST", path, headers, payload)

    def shots(self):
        response, data = self.json_request("GET", "/api/shots")
        self.assertEqual(response.status, 200, data)
        return data

    def test_demo_has_two_confirmed_attached_shots(self):
        shots = self.shots()
        self.assertEqual(len(shots), 2)
        expected = [("021", "shot-021.webm"), ("022", "shot-022.webm")]
        for shot, (marker, video_name) in zip(shots, expected):
            self.assertIn(marker, shot["title"])
            response, detail = self.json_request("GET", f"/api/shots/{shot['id']}")
            self.assertEqual(response.status, 200, detail)
            self.assertEqual(len(detail["takes"]), 1)
            take = detail["takes"][0]
            self.assertEqual(take["status"], "attached")
            self.assertTrue(take["references_confirmed"])
            self.assertEqual(len(take["references"]), 2)
            self.assertTrue(all(item["available"] for item in take["references"]))
            self.assertTrue(take["video"]["available"])
            self.assertTrue(take["video"]["relative_path"].endswith(video_name))
            self.assertEqual(detail["edit_take_id"], take["id"])

        response, assets = self.json_request("GET", "/api/assets")
        self.assertEqual(response.status, 200, assets)
        self.assertTrue(assets)
        self.assertTrue(all(item["available"] for item in assets))
        self.assertTrue(all(item["relative_path"] for item in assets))

        response, inbox = self.json_request("GET", "/api/inbox")
        self.assertEqual(response.status, 200, inbox)
        self.assertEqual([item["name"] for item in inbox], ["seam-021-022.png"])

    def test_media_supports_real_byte_ranges(self):
        shot = self.shots()[0]
        _, detail = self.json_request("GET", f"/api/shots/{shot['id']}")
        video = detail["takes"][0]["video"]
        local = self.root / video["relative_path"]
        size = local.stat().st_size
        response, data = self.request(
            "GET", f"/media/{video['asset_id']}", {"Range": "bytes=0-99"}
        )
        self.assertEqual(response.status, 206)
        self.assertEqual(len(data), 100)
        self.assertEqual(response.getheader("Content-Range"), f"bytes 0-99/{size}")
        self.assertEqual(response.getheader("Accept-Ranges"), "bytes")
        self.assertEqual(data, local.read_bytes()[:100])
        response, data = self.request("GET", f"/media/{video['asset_id']}")
        self.assertEqual(response.status, 200)
        self.assertEqual(len(data), size)
        self.assertEqual(response.getheader("Accept-Ranges"), "bytes")

    def test_invalid_ranges_and_unregistered_media_rejected(self):
        shot = self.shots()[0]
        _, detail = self.json_request("GET", f"/api/shots/{shot['id']}")
        video = detail["takes"][0]["video"]
        size = (self.root / video["relative_path"]).stat().st_size
        response, _ = self.request(
            "GET", f"/media/{video['asset_id']}", {"Range": "bytes=99999999-"}
        )
        self.assertEqual(response.status, 416)
        self.assertEqual(response.getheader("Content-Range"), f"bytes */{size}")
        response, _ = self.request("GET", f"/media/{'0' * 32}")
        self.assertEqual(response.status, 404)
        response, _ = self.request("GET", "/media/%2e%2e%2f.%2e%2fcanvas_project.py")
        self.assertEqual(response.status, 404)
        response, _ = self.request("GET", "/api/assets")
        self.assertEqual(response.status, 200)
        self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))

    def test_session_only_for_same_origin_and_allowed_host(self):
        response, data = self.json_request("GET", "/api/session")
        self.assertEqual(response.status, 200, data)
        self.assertEqual(data["token"], "test-token")
        self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
        response, _ = self.json_request(
            "GET", "/api/session", {"Origin": "http://evil.example"}
        )
        self.assertEqual(response.status, 403)
        response, _ = self.json_request(
            "GET", "/api/session", {"Sec-Fetch-Site": "cross-site"}
        )
        self.assertEqual(response.status, 403)
        response, _ = self.json_request("GET", "/api/session", {"Host": "evil.example"})
        self.assertEqual(response.status, 403)

    def test_writes_require_exact_origin_and_token(self):
        response, _ = self.write("/api/shots", {"title": "x"}, token=False)
        self.assertEqual(response.status, 403)
        response, _ = self.write("/api/shots", {"title": "x"}, origin=False)
        self.assertEqual(response.status, 403)
        response, _ = self.write(
            "/api/shots", {"title": "x"}, extra={"Origin": "http://evil.example"}
        )
        self.assertEqual(response.status, 403)
        response, shot = self.write("/api/shots", {"title": "新镜头", "prompt": "demo"})
        self.assertEqual(response.status, 200, shot)
        self.assertEqual(shot["title"], "新镜头")
        self.assertEqual(shot["order"], 3)
        response, data = self.json_request("GET", "/api/shots")
        self.assertEqual(len(data), 3)

    def test_insert_after_anchor_keeps_stable_numbers_and_appends_next(self):
        original = self.shots()
        self.assertEqual([shot["shot_number"] for shot in original], ["021", "022"])
        original_ids = [shot["id"] for shot in original]
        anchor = original[1]

        response, first = self.write("/api/shots", {"after_shot_id": anchor["id"]})
        self.assertEqual(response.status, 200, first)
        self.assertEqual(first["shot_number"], "022A")
        self.assertEqual(first["title"], "镜头 022A")
        self.assertEqual(first["order"], 3)
        self.assertEqual(len(first["takes"]), 1)
        self.assertEqual(first["takes"][0]["version"], 1)
        self.assertEqual(first["takes"][0]["status"], "draft")

        response, second = self.write("/api/shots", {"after_shot_id": anchor["id"]})
        self.assertEqual(response.status, 200, second)
        self.assertEqual(second["shot_number"], "022B")
        self.assertEqual(second["title"], "镜头 022B")
        self.assertEqual(second["order"], 4)
        self.assertEqual(second["takes"][0]["version"], 1)
        self.assertEqual(second["takes"][0]["status"], "draft")

        listing = self.shots()
        self.assertEqual(
            [shot["id"] for shot in listing],
            [original_ids[0], original_ids[1], first["id"], second["id"]],
        )
        self.assertEqual(
            [shot["shot_number"] for shot in listing],
            ["021", "022", "022A", "022B"],
        )
        self.assertEqual(listing[1]["title"], "镜头 022")

        response, next_shot = self.write("/api/shots", {"title": "镜头 023"})
        self.assertEqual(response.status, 200, next_shot)
        self.assertEqual(next_shot["shot_number"], "023")
        self.assertEqual(next_shot["order"], 5)
        self.assertEqual(self.shots()[-1]["id"], next_shot["id"])

        _, detail = self.json_request("GET", f"/api/shots/{first['id']}")
        self.assertEqual(detail["shot_number"], "022A")
        self.assertEqual(len(detail["takes"]), 1)
        self.assertEqual(detail["takes"][0]["version"], 1)
        self.assertEqual(detail["takes"][0]["status"], "draft")

        response, error = self.write(
            "/api/shots", {"after_shot_id": anchor["id"], "order": 9}
        )
        self.assertEqual(response.status, 400, error)

    def test_post_workflow_matches_shot_methods(self):
        shot = self.shots()[0]
        _, detail = self.json_request("GET", f"/api/shots/{shot['id']}")
        original = detail["takes"][0]
        response, forked = self.write("/api/fork", {"shot_id": shot["id"]})
        self.assertEqual(response.status, 200, forked)
        self.assertEqual(forked["version"], 2)
        self.assertEqual(forked["parent_take_id"], original["id"])
        self.assertEqual(forked["status"], "draft")
        self.assertIsNone(forked["video"])
        response, drafted = self.write(
            "/api/draft",
            {"shot_id": shot["id"], "take_id": forked["id"], "prompt": "改尾巴"},
        )
        self.assertEqual(response.status, 200, drafted)
        self.assertEqual(drafted["prompt"], "改尾巴")
        response, attached = self.write(
            "/api/attach",
            {
                "shot_id": shot["id"],
                "take_id": forked["id"],
                "video_asset_id": original["video_asset_id"],
                "confirm_references": True,
            },
        )
        self.assertEqual(response.status, 200, attached)
        self.assertEqual(attached["status"], "attached")
        response, selected = self.write(
            "/api/select", {"shot_id": shot["id"], "take_id": forked["id"]}
        )
        self.assertEqual(selected["edit_take_id"], forked["id"])
        response, reviewed = self.write(
            "/api/review",
            {
                "shot_id": shot["id"],
                "take_id": forked["id"],
                "decision": "keep",
                "note": "ok",
            },
        )
        self.assertEqual(reviewed["review"]["decision"], "keep")
        response, registered = self.write(
            "/api/assets/register", {"relative_path": "03_待归类/seam-021-022.png"}
        )
        self.assertEqual(response.status, 200, registered)
        self.assertTrue(registered["id"])
        response, snapshot = self.write(
            "/api/delivery/snapshot", {"note": "first delivery"}
        )
        self.assertEqual(response.status, 200, snapshot)
        self.assertEqual(snapshot["version"], 1)
        self.assertEqual(len(snapshot["shots"]), 2)
        _, delivery = self.json_request("GET", "/api/delivery")
        self.assertEqual(delivery["latest_delivery"]["version"], 1)
        self.assertEqual(delivery["latest_delivery"]["note"], "first delivery")

    def seam_payload(self, left_id, right_id):
        response, data = self.json_request(
            "GET", f"/api/seam?left={left_id}&right={right_id}"
        )
        self.assertEqual(response.status, 200, data)
        return data

    def png(self, url):
        response, data = self.request("GET", url)
        self.assertEqual(response.status, 200, data[:200])
        self.assertEqual(response.getheader("Content-Type"), "image/png")
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertGreater(len(data), 8)
        return data

    def test_seam_endpoint_frames_bridge_and_staleness(self):
        shots = self.shots()
        left, right = shots[0], shots[1]
        _, left_detail = self.json_request("GET", f"/api/shots/{left['id']}")
        _, right_detail = self.json_request("GET", f"/api/shots/{right['id']}")
        left_take = left_detail["takes"][0]
        right_take = right_detail["takes"][0]

        seam = self.seam_payload(left["id"], right["id"])
        self.assertEqual(seam["bridge_status"], "none")
        self.assertIsNone(seam["binding"])
        self.assertEqual(seam["left_order"] + 1, seam["right_order"])
        self.assertEqual(
            seam["left_frame_url"],
            f"/api/seam/frame?left={left['id']}&right={right['id']}&side=left",
        )
        self.assertEqual(
            seam["right_frame_url"],
            f"/api/seam/frame?left={left['id']}&right={right['id']}&side=right",
        )
        from canvas_seams import extract_boundary

        expected_last = extract_boundary(self.project, left_take["video_asset_id"], "right")
        expected_first = extract_boundary(self.project, right_take["video_asset_id"], "left")
        self.assertEqual(self.png(seam["left_frame_url"]), Path(expected_last["path"]).read_bytes())
        self.assertEqual(self.png(seam["right_frame_url"]), Path(expected_first["path"]).read_bytes())

        response, active = self.write(
            "/api/seam/bridge", {"left": left["id"], "right": right["id"]}
        )
        self.assertEqual(response.status, 200, active)
        self.assertEqual(active["bridge_status"], "active")
        self.assertEqual(active["binding"]["left_take_id"], left_take["id"])
        self.assertEqual(active["binding"]["right_take_id"], right_take["id"])
        self.assertEqual(
            self.seam_payload(left["id"], right["id"])["bridge_status"], "active"
        )

        response, forked = self.write("/api/fork", {"shot_id": left["id"]})
        self.assertEqual(response.status, 200, forked)
        self.assertEqual(
            self.seam_payload(left["id"], right["id"])["bridge_status"], "active"
        )
        response, attached = self.write(
            "/api/attach",
            {
                "shot_id": left["id"],
                "take_id": forked["id"],
                "video_asset_id": left_take["video_asset_id"],
                "confirm_references": True,
            },
        )
        self.assertEqual(response.status, 200, attached)
        self.assertEqual(
            self.seam_payload(left["id"], right["id"])["bridge_status"], "active"
        )
        response, _ = self.write(
            "/api/select", {"shot_id": left["id"], "take_id": forked["id"]}
        )
        self.assertEqual(response.status, 200)
        stale_left = self.seam_payload(left["id"], right["id"])
        self.assertEqual(stale_left["bridge_status"], "stale")
        self.assertEqual(stale_left["left_take_id"], forked["id"])
        self.assertEqual(stale_left["binding"]["left_take_id"], left_take["id"])

        response, rebound = self.write(
            "/api/seam/bridge", {"left": left["id"], "right": right["id"]}
        )
        self.assertEqual(response.status, 200, rebound)
        self.assertEqual(rebound["bridge_status"], "active")
        response, forked_right = self.write("/api/fork", {"shot_id": right["id"]})
        self.assertEqual(response.status, 200, forked_right)
        response, attached_right = self.write(
            "/api/attach",
            {
                "shot_id": right["id"],
                "take_id": forked_right["id"],
                "video_asset_id": right_take["video_asset_id"],
                "confirm_references": True,
            },
        )
        self.assertEqual(response.status, 200, attached_right)
        self.assertEqual(
            self.seam_payload(left["id"], right["id"])["bridge_status"], "active"
        )
        response, _ = self.write(
            "/api/select", {"shot_id": right["id"], "take_id": forked_right["id"]}
        )
        self.assertEqual(response.status, 200)
        stale_right = self.seam_payload(left["id"], right["id"])
        self.assertEqual(stale_right["bridge_status"], "stale")
        self.assertEqual(stale_right["right_take_id"], forked_right["id"])
        self.assertEqual(stale_right["binding"]["right_take_id"], right_take["id"])

        for bad in (
            "/api/seam?left=..%2Fcanvas_project.py&right=missing",
            f"/api/seam/frame?left={left['id']}&right={right['id']}&side=evil",
        ):
            response, _ = self.request("GET", bad)
            self.assertEqual(response.status, 400)
        response, _ = self.write(
            "/api/seam/bridge",
            {"left": left["id"], "right": right["id"]},
            token=False,
        )
        self.assertEqual(response.status, 403)

    def test_shot_visibility_soft_delete_restore_description_and_seams(self):
        original = self.shots()
        self.assertEqual([shot["shot_number"] for shot in original], ["021", "022"])
        first, middle = original

        response, third = self.write(
            "/api/shots",
            {
                "title": "镜头 023",
                "description": "第三镜的独立描述",
                "prompt": "第三镜画面提示词",
            },
        )
        self.assertEqual(response.status, 200, third)
        self.assertEqual(third["description"], "第三镜的独立描述")
        self.assertEqual(third["takes"][0]["prompt"], "第三镜画面提示词")
        self.assertEqual(third["shot_number"], "023")
        self.assertEqual(third["order"], 3)

        _, first_detail = self.json_request("GET", f"/api/shots/{first['id']}")
        video_asset_id = first_detail["takes"][0]["video_asset_id"]
        response, attached = self.write(
            "/api/attach",
            {
                "shot_id": third["id"],
                "take_id": third["takes"][0]["id"],
                "video_asset_id": video_asset_id,
                "confirm_references": True,
            },
        )
        self.assertEqual(response.status, 200, attached)
        response, selected = self.write(
            "/api/select",
            {"shot_id": third["id"], "take_id": third["takes"][0]["id"]},
        )
        self.assertEqual(response.status, 200, selected)

        response, described = self.write(
            "/api/shot/description",
            {"shot_id": middle["id"], "description": "第二镜删除前的描述"},
        )
        self.assertEqual(response.status, 200, described)
        self.assertEqual(described["description"], "第二镜删除前的描述")
        response, error = self.write(
            "/api/shot/description",
            {"shot_id": middle["id"], "description": "x" * 10001},
        )
        self.assertEqual(response.status, 400, error)

        _, middle_detail = self.json_request("GET", f"/api/shots/{middle['id']}")
        middle_take_id = middle_detail["takes"][0]["id"]
        middle_edit_take_id = middle_detail["edit_take_id"]
        middle_prompt = middle_detail["takes"][0]["prompt"]
        self.assertEqual(middle_detail["description"], "第二镜删除前的描述")
        self.assertEqual(middle_detail["takes"][0]["prompt"], middle_prompt)

        response, before = self.write("/api/delivery/snapshot", {"note": "删除前"})
        self.assertEqual(response.status, 200, before)
        self.assertEqual(
            [item["shot_id"] for item in before["shots"]],
            [first["id"], middle["id"], third["id"]],
        )

        for _ in range(2):
            response, toggled = self.write(
                "/api/shot/visibility",
                {"shot_id": middle["id"], "deleted": True},
            )
            self.assertEqual(response.status, 200, toggled)
            self.assertEqual(toggled["shot_id"], middle["id"])
            self.assertTrue(toggled["deleted"])
        response, _ = self.write(
            "/api/shot/visibility",
            {"shot_id": middle["id"], "deleted": True},
            token=False,
        )
        self.assertEqual(response.status, 403)

        response, _ = self.json_request("GET", f"/api/shots/{middle['id']}")
        self.assertEqual(response.status, 404)
        response, _ = self.write(
            "/api/shot/description",
            {"shot_id": middle["id"], "description": "墓碑不可编辑"},
        )
        self.assertEqual(response.status, 404)

        listing = self.shots()
        self.assertEqual([shot["id"] for shot in listing], [first["id"], third["id"]])
        self.assertEqual(
            [shot["shot_number"] for shot in listing], ["021", "023"]
        )
        self.assertEqual(listing[1]["description"], "第三镜的独立描述")

        _, live = self.json_request("GET", "/api/delivery")
        self.assertEqual(
            [item["shot_id"] for item in live["shots"]], [first["id"], third["id"]]
        )
        self.assertEqual(live["missing"], [])
        self.assertEqual(live["latest_delivery"]["version"], 1)
        self.assertEqual(
            [item["shot_id"] for item in live["latest_delivery"]["shots"]],
            [first["id"], middle["id"], third["id"]],
        )
        response, after = self.write("/api/delivery/snapshot", {"note": "删除后"})
        self.assertEqual(response.status, 200, after)
        self.assertEqual(
            [item["shot_id"] for item in after["shots"]], [first["id"], third["id"]]
        )

        response, seam = self.json_request(
            "GET", f"/api/seam?left={first['id']}&right={third['id']}"
        )
        self.assertEqual(response.status, 200, seam)
        self.assertEqual(seam["left_order"], 1)
        self.assertEqual(seam["right_order"], 3)
        response, _ = self.json_request(
            "GET", f"/api/seam?left={first['id']}&right={middle['id']}"
        )
        self.assertEqual(response.status, 400)

        response, appended = self.write("/api/shots", {})
        self.assertEqual(response.status, 200, appended)
        self.assertEqual(appended["order"], 4)
        self.assertEqual(appended["shot_number"], "004")

        for _ in range(2):
            response, toggled = self.write(
                "/api/shot/visibility",
                {"shot_id": middle["id"], "deleted": False},
            )
            self.assertEqual(response.status, 200, toggled)
            self.assertFalse(toggled["deleted"])

        _, restored = self.json_request("GET", f"/api/shots/{middle['id']}")
        self.assertEqual(restored["id"], middle["id"])
        self.assertEqual(restored["shot_number"], middle["shot_number"])
        self.assertEqual(restored["order"], middle["order"])
        self.assertEqual(restored["description"], "第二镜删除前的描述")
        self.assertEqual(restored["takes"][0]["id"], middle_take_id)
        self.assertEqual(restored["takes"][0]["prompt"], middle_prompt)
        self.assertEqual(restored["edit_take_id"], middle_edit_take_id)
        self.assertEqual(len(restored["takes"]), len(middle_detail["takes"]))

        listing = self.shots()
        self.assertEqual(
            [shot["id"] for shot in listing],
            [first["id"], middle["id"], third["id"], appended["id"]],
        )
        self.assertEqual(
            [shot["shot_number"] for shot in listing],
            ["021", "022", "023", "004"],
        )

        _, live = self.json_request("GET", "/api/delivery")
        self.assertEqual(
            [item["shot_id"] for item in live["shots"]],
            [first["id"], middle["id"], third["id"], appended["id"]],
        )
        self.assertEqual(live["latest_delivery"]["version"], 2)
        self.assertEqual(
            [item["shot_id"] for item in live["latest_delivery"]["shots"]],
            [first["id"], third["id"]],
        )

        for left, right in ((first, middle), (middle, third)):
            response, seam = self.json_request(
                "GET", f"/api/seam?left={left['id']}&right={right['id']}"
            )
            self.assertEqual(response.status, 200, seam)
        response, _ = self.json_request(
            "GET", f"/api/seam?left={first['id']}&right={third['id']}"
        )
        self.assertEqual(response.status, 400)

    def test_seed_refuses_existing_data_and_library_roots(self):
        with self.assertRaises(app.canvas_project.CanvasError):
            app.seed_demo(self.root)
        with self.assertRaises(app.canvas_project.CanvasError):
            app._refuse_library_path(self.root, self.root)
        app._refuse_library_path(self.root, Path(self.tmp.name) / "other-library")
        with self.assertRaises(ValueError):
            app.build_server(self.project, host="0.0.0.0", port=0)


class OnboardingHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-onboard-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.library = self.base / "library"
        self.library.mkdir()
        self.root = self.base / "seed-project"
        self.project = app.seed_demo(self.root)
        self.server, self.port, self.origin = self.start_server(self.library)

    def start_server(self, library):
        server = app.build_server(
            self.project, port=0, token="onboard-token", library=library
        )
        port = server.server_address[1]
        origin = f"http://127.0.0.1:{port}"
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join(5)

        self.addCleanup(stop)
        return server, port, origin

    def request(self, method, path, headers=None, body=None, port=None):
        conn = http.client.HTTPConnection(
            "127.0.0.1", port or self.port, timeout=10
        )
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response, response.read()
        finally:
            conn.close()

    def json_request(self, method, path, headers=None, payload=None, port=None):
        headers = dict(headers or {})
        body = None
        if payload is not None:
            headers.setdefault("Content-Type", "application/json")
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        response, data = self.request(method, path, headers, body, port=port)
        return response, json.loads(data.decode("utf-8"))

    def write(self, path, payload, origin=None, port=None):
        return self.json_request(
            "POST",
            path,
            {
                "X-Canvas-Token": self.server.token,
                "Origin": origin or self.origin,
            },
            payload,
            port=port,
        )

    def test_create_project_swaps_session_without_cross_project_state(self):
        outside = self.base / "outside"
        response, created = self.write(
            "/api/project/new",
            {"name": "新项目", "path": str(outside)},
        )
        self.assertEqual(response.status, 200, created)
        self.assertEqual(created["project"], "新项目")
        self.assertFalse(outside.exists())
        self.assertEqual(os.listdir(self.library), ["新项目"])

        target = self.library / "新项目"
        self.assertTrue((target / app.canvas_project.GUIDE_FILENAME).is_file())
        for directory in app.canvas_project.TEMPLATE_DIRS:
            self.assertTrue((target / directory).is_dir())

        response, session = self.json_request("GET", "/api/session")
        self.assertEqual(response.status, 200, session)
        self.assertEqual(session["project"], "新项目")
        self.assertTrue(session["create_project"])

        response, shots = self.json_request("GET", "/api/shots")
        self.assertEqual(response.status, 200, shots)
        self.assertEqual(shots, [])

        response, shot = self.write("/api/shots", {"title": "新项目开场"})
        self.assertEqual(response.status, 200, shot)
        self.assertEqual(shot["title"], "新项目开场")
        self.assertEqual(len(shot["takes"]), 1)
        self.assertEqual(shot["takes"][0]["status"], "draft")
        self.assertIsNone(shot["takes"][0]["video_asset_id"])

        material = target / app.canvas_project.PENDING_DIR_NAME / "onboard.png"
        material.write_bytes(b"\x89PNG\r\n\x1a\n")
        response, registered = self.write(
            "/api/assets/register",
            {
                "relative_path": (
                    f"{app.canvas_project.PENDING_DIR_NAME}/onboard.png"
                )
            },
        )
        self.assertEqual(response.status, 200, registered)
        self.assertTrue(registered["available"])
        self.assertEqual(
            registered["relative_path"],
            f"{app.canvas_project.PENDING_DIR_NAME}/onboard.png",
        )

        response, assets = self.json_request("GET", "/api/assets")
        self.assertEqual(response.status, 200, assets)
        self.assertEqual(len(assets), 1)
        self.assertEqual(assets[0]["relative_path"], registered["relative_path"])

        response, rejected = self.write(
            "/api/assets/register", {"relative_path": str(material)}
        )
        self.assertEqual(response.status, 400, rejected)

    def test_create_project_rejects_duplicates_and_unsafe_names_without_files(self):
        response, created = self.write("/api/project/new", {"name": "重复项目"})
        self.assertEqual(response.status, 200, created)
        before = sorted(os.listdir(self.library))

        response, error = self.write("/api/project/new", {"name": "重复项目"})
        self.assertEqual(response.status, 409, error)
        self.assertEqual(error["type"], "ProjectExistsError")
        self.assertEqual(sorted(os.listdir(self.library)), before)

        unsafe = ["../逃逸", "a/b", "CON", "", " 前后空格 ", "坏*名", "."]
        for name in unsafe:
            response, error = self.write("/api/project/new", {"name": name})
            self.assertEqual(response.status, 400, (name, error))
            self.assertEqual(sorted(os.listdir(self.library)), before)
        self.assertFalse((self.base / "逃逸").exists())

    def test_demo_server_without_library_disables_project_create(self):
        server, port, origin = self.start_server(None)
        response, session = self.json_request("GET", "/api/session", port=port)
        self.assertEqual(response.status, 200, session)
        self.assertFalse(session["create_project"])
        response, error = self.write(
            "/api/project/new", {"name": "演示项目"}, origin=origin, port=port
        )
        self.assertEqual(response.status, 403, error)
        self.assertEqual(error["type"], "ProjectCreateDisabled")
        self.assertEqual(os.listdir(self.library), [])

    def test_missing_library_is_reported_only_on_explicit_create(self):
        missing = self.base / "missing-library"
        server, port, origin = self.start_server(missing)
        response, session = self.json_request("GET", "/api/session", port=port)
        self.assertEqual(response.status, 200, session)
        self.assertTrue(session["create_project"])
        self.assertFalse(missing.exists())
        response, error = self.write(
            "/api/project/new", {"name": "不可用项目"}, origin=origin, port=port
        )
        self.assertEqual(response.status, 400, error)
        self.assertEqual(error["type"], "LibraryUnavailableError")
        self.assertFalse(missing.exists())

    def test_demo_library_resolution_never_defaults_to_production(self):
        def args(**overrides):
            values = {
                "new": None,
                "open": None,
                "demo": None,
                "library": None,
            }
            values.update(overrides)
            return SimpleNamespace(**values)

        self.assertIsNone(app._runtime_library(args(demo="")))
        disposable = self.base / "disposable"
        self.assertEqual(
            app._runtime_library(args(demo="", library=str(disposable))),
            disposable,
        )
        with self.assertRaises(app.canvas_project.CanvasError):
            app._runtime_library(
                args(demo="", library=str(app.DEFAULT_LIBRARY))
            )
        self.assertEqual(
            app._runtime_library(args(new="项目")),
            app.DEFAULT_LIBRARY,
        )
        self.assertEqual(
            app._runtime_library(args(open=str(self.root), library=str(disposable))),
            disposable,
        )


if __name__ == "__main__":
    unittest.main()
