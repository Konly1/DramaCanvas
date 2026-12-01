"""HTTP coverage for editable storyboard fields on existing shots."""

import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

import app


class StoryboardHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-storyboard-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / "demo-project"
        self.project = app.seed_demo(root)
        self.server = app.build_server(self.project, port=0, token="story-token")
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

    def write(self, payload):
        return self.json_request(
            "POST",
            "/api/shot/storyboard",
            {"X-Canvas-Token": self.server.token, "Origin": self.origin},
            payload,
        )

    def shots(self):
        response, data = self.json_request("GET", "/api/shots")
        self.assertEqual(response.status, 200, data)
        return data

    def detail(self, shot_id):
        response, data = self.json_request("GET", f"/api/shots/{shot_id}")
        self.assertEqual(response.status, 200, data)
        return data

    def first_shot(self):
        return self.shots()[0]

    def valid_payload(self, shot_id, **overrides):
        payload = {
            "shot_id": shot_id,
            "description": "新的镜头描述",
            "shot_size": "中景",
            "camera_move": "推",
            "planned_duration": 12,
        }
        payload.update(overrides)
        return payload

    def take_snapshot(self, detail):
        return [
            {
                "id": take["id"],
                "version": take["version"],
                "status": take["status"],
                "prompt": take["prompt"],
                "duration": take["duration"],
                "video_asset_id": take["video_asset_id"],
            }
            for take in detail["takes"]
        ]

    def assert_defaults(self, item):
        self.assertEqual(item.get("shot_size"), "")
        self.assertEqual(item.get("camera_move"), "")
        self.assertIsNone(item.get("planned_duration"))

    def assert_storyboard(self, item, description, shot_size, camera_move,
                          planned_duration):
        self.assertEqual(item["description"], description)
        self.assertEqual(item["shot_size"], shot_size)
        self.assertEqual(item["camera_move"], camera_move)
        if planned_duration is None:
            self.assertIsNone(item["planned_duration"])
        else:
            self.assertAlmostEqual(item["planned_duration"], planned_duration)

    def test_list_and_detail_expose_defaults_for_existing_shots(self):
        shots = self.shots()
        self.assertTrue(shots)
        for shot in shots:
            self.assert_defaults(shot)
            self.assert_defaults(self.detail(shot["id"]))

    def test_write_then_reread_list_and_detail_and_keep_take(self):
        shot = self.first_shot()
        before = self.detail(shot["id"])
        before_takes = self.take_snapshot(before)

        response, data = self.write(self.valid_payload(shot["id"]))
        self.assertEqual(response.status, 200, data)
        self.assertEqual(data["shot_id"], shot["id"])
        self.assert_storyboard(data, "新的镜头描述", "中景", "推", 12)

        listed = next(item for item in self.shots() if item["id"] == shot["id"])
        detail = self.detail(shot["id"])
        for item in (listed, detail):
            self.assert_storyboard(item, "新的镜头描述", "中景", "推", 12)
        self.assertEqual(detail["id"], shot["id"])
        self.assertEqual(detail["shot_number"], shot["shot_number"])
        self.assertEqual(detail["order"], shot["order"])
        self.assertEqual(self.take_snapshot(detail), before_takes)
        self.assertEqual(detail["edit_take_id"], before["edit_take_id"])

    def test_empty_choices_and_null_planned_duration_are_stored(self):
        shot = self.first_shot()
        response, data = self.write(self.valid_payload(
            shot["id"], description="", shot_size="空", camera_move="空",
            planned_duration=None))
        self.assertEqual(response.status, 200, data)
        self.assert_storyboard(data, "", "空", "空", None)
        detail = self.detail(shot["id"])
        self.assert_storyboard(detail, "", "空", "空", None)

    def test_all_fields_are_required(self):
        shot = self.first_shot()
        base = self.valid_payload(shot["id"])
        for field in ("shot_id", "description", "shot_size", "camera_move",
                      "planned_duration"):
            payload = dict(base)
            del payload[field]
            response, data = self.write(payload)
            self.assertEqual(response.status, 400, (field, data))
        detail = self.detail(shot["id"])
        self.assertEqual(detail["description"], shot["description"])
        self.assert_defaults(detail)

    def test_invalid_values_are_refused_atomically(self):
        shot = self.first_shot()
        response, data = self.write(self.valid_payload(shot["id"]))
        self.assertEqual(response.status, 200, data)
        current = self.detail(shot["id"])

        bad_fields = (
            {"shot_size": "特"},
            {"shot_size": None},
            {"camera_move": "飞"},
            {"camera_move": 1},
            {"planned_duration": 0},
            {"planned_duration": -1},
            {"planned_duration": 0.1},
            {"planned_duration": 2.5},
            {"planned_duration": 3600.5},
            {"planned_duration": True},
            {"planned_duration": "5"},
            {"planned_duration": float("inf")},
            {"planned_duration": float("nan")},
        )
        for overrides in bad_fields:
            response, data = self.write(self.valid_payload(
                shot["id"], description="不应写入", **overrides))
            self.assertEqual(response.status, 400, (overrides, data))
            detail = self.detail(shot["id"])
            self.assert_storyboard(
                detail, current["description"], current["shot_size"],
                current["camera_move"], current["planned_duration"])

    def test_planned_duration_boundaries_and_unknown_shot(self):
        shot = self.first_shot()
        for value in (1, 2, 3, 3600):
            response, data = self.write(self.valid_payload(
                shot["id"], planned_duration=value))
            self.assertEqual(response.status, 200, (value, data))
            self.assertAlmostEqual(
                self.detail(shot["id"])["planned_duration"], value)

        response, data = self.write(self.valid_payload("does-not-exist"))
        self.assertEqual(response.status, 404, data)

    def test_deleted_shot_cannot_be_edited(self):
        shot = self.first_shot()
        response, data = self.json_request(
            "POST",
            "/api/shot/visibility",
            {"X-Canvas-Token": self.server.token, "Origin": self.origin},
            {"shot_id": shot["id"], "deleted": True},
        )
        self.assertEqual(response.status, 200, data)
        response, data = self.write(self.valid_payload(shot["id"]))
        self.assertEqual(response.status, 404, data)
        self.assertNotIn(shot["id"], [item["id"] for item in self.shots()])


if __name__ == "__main__":
    unittest.main()
