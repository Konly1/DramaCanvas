"""HTTP coverage for storyboard paste import preview and commit."""

import contextlib
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

import app


class StoryboardImportHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-import-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / "demo-project"
        self.project = app.seed_demo(root)
        self.server = app.build_server(self.project, port=0, token="import-token")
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

    def write(self, path, payload):
        return self.json_request(
            "POST",
            path,
            {"X-Canvas-Token": self.server.token, "Origin": self.origin},
            payload,
        )

    def import_preview(self, text, **extra):
        payload = {"text": text}
        payload.update(extra)
        return self.write("/api/storyboard/import/preview", payload)

    def import_commit(self, text, **extra):
        payload = {"text": text}
        payload.update(extra)
        return self.write("/api/storyboard/import/commit", payload)

    def select(self, episode):
        response, data = self.write("/api/episodes/select", {"id": episode})
        self.assertEqual(response.status, 200, data)
        return data

    def shots_for(self, episode):
        self.select(episode)
        response, data = self.json_request("GET", "/api/shots")
        self.assertEqual(response.status, 200, data)
        return data

    def counts(self):
        with contextlib.closing(
                sqlite3.connect(str(self.project.index_path))) as conn:
            return (
                conn.execute("SELECT COUNT(*) FROM shots").fetchone()[0],
                conn.execute("SELECT COUNT(*) FROM shot_takes").fetchone()[0],
                conn.execute("SELECT COUNT(*) FROM shot_edit_state").fetchone()[0],
            )

    def error_lines(self, data):
        return [item["line"] for item in data["errors"]]

    def test_preview_then_commit_mixed_formats_across_episodes(self):
        response, data = self.write("/api/episodes", {"id": "EP02"})
        self.assertEqual(response.status, 200, data)

        text = "\n".join([
            "集号|镜号|画面内容|景别|运镜|计划时长",
            "EP01|101|雨夜开场|中景|推|3",
            "EP02\t101\t同号不同集\t近景\t固定\t4",
            "EP02｜102｜全角分隔｜全景｜拉｜5",
            "1|103|旧格式镜头",
        ])
        before = self.counts()
        before_ep01 = self.shots_for("EP01")

        response, preview = self.import_preview(text)
        self.assertEqual(response.status, 200, preview)
        self.assertTrue(preview["ok"], preview)
        self.assertEqual(preview["errors"], [])
        self.assertEqual(
            [(row["line"], row["episode"], row["shot_number"])
             for row in preview["rows"]],
            [(2, "EP01", "101"), (3, "EP02", "101"),
             (4, "EP02", "102"), (5, "EP01", "103")],
        )
        self.assertEqual(preview["rows"][0]["shot_size"], "中景")
        self.assertEqual(preview["rows"][0]["camera_move"], "推")
        self.assertEqual(preview["rows"][0]["planned_duration"], 3)
        self.assertEqual(preview["rows"][3]["description"], "旧格式镜头")
        self.assertEqual(preview["rows"][3]["shot_size"], "")
        self.assertEqual(preview["rows"][3]["camera_move"], "")
        self.assertIsNone(preview["rows"][3]["planned_duration"])
        self.assertEqual(self.counts(), before)

        response, committed = self.import_commit(text)
        self.assertEqual(response.status, 200, committed)
        self.assertTrue(committed["ok"], committed)
        self.assertEqual(committed["errors"], [])
        self.assertEqual(committed["created_count"], 4)
        after = self.counts()
        self.assertEqual(after[0], before[0] + 4)
        self.assertEqual(after[1], before[1] + 4)
        self.assertEqual(after[2], before[2])

        ep01 = self.shots_for("EP01")
        ep02 = self.shots_for("EP02")
        self.assertEqual(
            [shot["shot_number"] for shot in ep01],
            ["021", "022", "101", "103"],
        )
        self.assertEqual(
            [shot["shot_number"] for shot in ep02], ["101", "102"]
        )
        self.assertEqual([shot["id"] for shot in ep01[:2]],
                         [shot["id"] for shot in before_ep01])
        self.assertEqual(ep01[2]["description"], "雨夜开场")
        self.assertEqual(ep01[2]["shot_size"], "中景")
        self.assertEqual(ep01[2]["camera_move"], "推")
        self.assertEqual(ep01[2]["planned_duration"], 3)
        self.assertEqual(ep01[3]["description"], "旧格式镜头")
        self.assertEqual(ep01[3]["shot_size"], "")
        self.assertEqual(ep01[3]["camera_move"], "")
        self.assertIsNone(ep01[3]["planned_duration"])
        for shot in ep01[2:] + ep02:
            self.assertEqual(shot["take_count"], 1)
            self.assertEqual(shot["latest_status"], "draft")
            self.assertIsNone(shot["edit_take_id"])

        self.select("EP01")
        response, replay = self.import_commit(text)
        self.assertEqual(response.status, 400, replay)
        self.assertFalse(replay["ok"], replay)
        self.assertEqual(replay["created_count"], 0)
        self.assertEqual(self.error_lines(replay), [2, 3, 4, 5])
        self.assertEqual(self.counts(), after)

    def test_bad_duplicate_and_decimal_duration_write_nothing(self):
        response, data = self.write("/api/episodes", {"id": "EP02"})
        self.assertEqual(response.status, 200, data)
        text = "\n".join([
            "EP01|111|合法但不提交|中景|推|3",
            "EP01|111|集内重复|近景|拉|4",
            "EP02|111|小数时长|特写|摇|2.5",
        ])
        before = self.counts()

        response, preview = self.import_preview(text)
        self.assertEqual(response.status, 200, preview)
        self.assertFalse(preview["ok"], preview)
        self.assertEqual(self.error_lines(preview), [2, 3])
        self.assertEqual(len(preview["rows"]), 2)
        self.assertEqual(self.counts(), before)

        response, committed = self.import_commit(text)
        self.assertEqual(response.status, 400, committed)
        self.assertFalse(committed["ok"], committed)
        self.assertEqual(committed["created_count"], 0)
        self.assertEqual(self.error_lines(committed), [2, 3])
        self.assertEqual(self.counts(), before)

    def test_existing_and_hidden_shot_numbers_conflict(self):
        ep01 = self.shots_for("EP01")
        hidden = next(shot for shot in ep01 if shot["shot_number"] == "022")
        response, data = self.write(
            "/api/shot/visibility", {"shot_id": hidden["id"], "deleted": True}
        )
        self.assertEqual(response.status, 200, data)
        before = self.counts()

        response, preview = self.import_preview("EP01|022|不应覆盖隐藏镜头|中景|推|3")
        self.assertEqual(response.status, 200, preview)
        self.assertFalse(preview["ok"], preview)
        self.assertEqual(self.error_lines(preview), [1])

        response, committed = self.import_commit(
            "EP01|022|不应覆盖隐藏镜头|中景|推|3")
        self.assertEqual(response.status, 400, committed)
        self.assertFalse(committed["ok"], committed)
        self.assertEqual(committed["created_count"], 0)
        self.assertEqual(self.counts(), before)

    def test_unknown_episode_is_flagged_without_creating_it(self):
        before = self.counts()
        text = "\n".join([
            "EP99|001|未知分集|中景|推|3",
            "EP01|201|同批有效行|近景|固定|2",
        ])
        response, preview = self.import_preview(text)
        self.assertEqual(response.status, 200, preview)
        self.assertFalse(preview["ok"], preview)
        self.assertEqual(self.error_lines(preview), [1])
        self.assertEqual(len(preview["rows"]), 2)

        response, committed = self.import_commit(text)
        self.assertEqual(response.status, 400, committed)
        self.assertFalse(committed["ok"], committed)
        self.assertEqual(committed["created_count"], 0)
        self.assertEqual(self.counts(), before)
        response, catalog = self.json_request("GET", "/api/episodes")
        self.assertEqual(response.status, 200, catalog)
        self.assertNotIn("EP99", [item["id"] for item in catalog["episodes"]])

    def test_conflict_after_preview_rejects_whole_commit(self):
        response, data = self.write("/api/episodes", {"id": "EP02"})
        self.assertEqual(response.status, 200, data)
        text = "\n".join([
            "EP02|301|先通过预览|中景|推|3",
            "EP02|302|不应部分写入|近景|拉|4",
        ])
        response, preview = self.import_preview(text)
        self.assertEqual(response.status, 200, preview)
        self.assertTrue(preview["ok"], preview)

        self.select("EP02")
        response, injected = self.write("/api/shots", {"title": "镜头 301"})
        self.assertEqual(response.status, 200, injected)
        self.assertEqual(injected["shot_number"], "301")
        before = self.counts()

        response, committed = self.import_commit(text)
        self.assertEqual(response.status, 400, committed)
        self.assertFalse(committed["ok"], committed)
        self.assertEqual(committed["created_count"], 0)
        self.assertEqual(self.error_lines(committed), [1])
        self.assertEqual(self.counts(), before)
        response, listing = self.json_request("GET", "/api/shots")
        self.assertEqual(response.status, 200, listing)
        self.assertEqual([shot["shot_number"] for shot in listing], ["301"])


if __name__ == "__main__":
    unittest.main()
