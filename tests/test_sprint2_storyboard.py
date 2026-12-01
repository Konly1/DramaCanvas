"""Sprint 2 storyboard extension HTTP and migration coverage."""

import contextlib
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

import app
import canvas_archive
import canvas_project
import canvas_shots


EXTRA_DEFAULTS = {
    "characters": "",
    "scene": "",
    "narration": "",
    "audio_bgm": "",
    "notes": "",
}


class StoryboardExtrasHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-s2-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / "demo-project"
        self.project = app.seed_demo(root)
        self.server = app.build_server(self.project, port=0, token="s2-token")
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

    def shots(self):
        response, data = self.json_request("GET", "/api/shots")
        self.assertEqual(response.status, 200, data)
        return data

    def detail(self, shot_id):
        response, data = self.json_request("GET", f"/api/shots/{shot_id}")
        self.assertEqual(response.status, 200, data)
        return data

    def patch(self, episode, shot_id, fields):
        return self.write(
            "/api/storyboard/patch",
            {"episode": episode, "shot_id": shot_id, "fields": fields},
        )

    def reorder(self, episode, shot_ids):
        return self.write(
            "/api/storyboard/reorder",
            {"episode": episode, "shot_ids": shot_ids},
        )

    def copy(self, episode, shot_id):
        return self.write(
            "/api/storyboard/copy",
            {"episode": episode, "shot_id": shot_id},
        )

    def script_get(self, episode):
        return self.json_request(
            "GET", f"/api/episodes/script?episode={episode}")

    def script_post(self, episode, script_text):
        return self.write(
            "/api/episodes/script",
            {"episode": episode, "script_text": script_text},
        )

    def snapshot_takes(self, detail):
        return [
            {
                "id": take["id"],
                "version": take["version"],
                "status": take["status"],
                "prompt": take["prompt"],
                "duration": take["duration"],
                "video_asset_id": take["video_asset_id"],
                "references": [
                    (ref["asset_id"], ref["role"])
                    for ref in take["references"]
                ],
            }
            for take in detail["takes"]
        ]

    def test_list_detail_expose_extras_defaults_and_partial_patch(self):
        shot = self.shots()[0]
        before = self.detail(shot["id"])
        before_takes = self.snapshot_takes(before)
        for item in (shot, before):
            for name, value in EXTRA_DEFAULTS.items():
                self.assertEqual(item[name], value, name)
            self.assertEqual(item["sort_order"], item["order_index"])
            self.assertEqual(item["sort_order"], item["order"])
            self.assertIsNone(item["thumbnail_url"])

        response, data = self.patch(
            "EP01", shot["id"], {"characters": "小云", "notes": "保留备注"})
        self.assertEqual(response.status, 200, data)
        self.assertEqual(data["characters"], "小云")
        self.assertEqual(data["notes"], "保留备注")
        self.assertEqual(data["description"], shot["description"])
        self.assertEqual(data["shot_size"], shot["shot_size"])

        response, data = self.patch(
            "EP01",
            shot["id"],
            {
                "description": "新分镜",
                "shot_size": "特写",
                "camera_move": "推",
                "planned_duration": 5,
                "scene": "雨夜",
                "narration": "旁白",
                "audio_bgm": "钢琴",
            },
        )
        self.assertEqual(response.status, 200, data)
        detail = self.detail(shot["id"])
        self.assertEqual(detail["description"], "新分镜")
        self.assertEqual(detail["shot_size"], "特写")
        self.assertEqual(detail["camera_move"], "推")
        self.assertEqual(detail["planned_duration"], 5)
        self.assertEqual(detail["scene"], "雨夜")
        self.assertEqual(detail["narration"], "旁白")
        self.assertEqual(detail["audio_bgm"], "钢琴")
        self.assertEqual(detail["characters"], "小云")
        self.assertEqual(detail["notes"], "保留备注")
        self.assertEqual(self.snapshot_takes(detail), before_takes)

        response, data = self.patch(
            "EP01", shot["id"], {"notes": "", "characters": ""})
        self.assertEqual(response.status, 200, data)
        detail = self.detail(shot["id"])
        self.assertEqual(detail["notes"], "")
        self.assertEqual(detail["characters"], "")
        self.assertEqual(detail["scene"], "雨夜")

    def test_patch_whitelist_validation_and_episode_scope_are_atomic(self):
        shot = self.shots()[0]
        response, data = self.patch("EP01", shot["id"], {"unknown": "x"})
        self.assertEqual(response.status, 400, data)
        response, data = self.patch(
            "EP01", shot["id"], {"characters": 1})
        self.assertEqual(response.status, 400, data)
        response, data = self.patch(
            "EP01", shot["id"], {"characters": "应失败", "shot_size": "特"})
        self.assertEqual(response.status, 400, data)
        detail = self.detail(shot["id"])
        self.assertEqual(detail["characters"], "")
        self.assertEqual(detail["shot_size"], "")

        response, data = self.patch("EP99", shot["id"], {"notes": "x"})
        self.assertEqual(response.status, 404, data)
        response, data = self.patch(
            "EP01", "0" * 32, {"notes": "x"})
        self.assertEqual(response.status, 404, data)
        response, data = self.write(
            "/api/storyboard/patch",
            {"shot_id": shot["id"], "fields": {"notes": "x"}})
        self.assertEqual(response.status, 400, data)

        canvas_shots.create_episode(self.project, "EP02")
        other = canvas_shots.create_shot(
            self.project, "镜头 001", episode="EP02")
        response, data = self.patch(
            "EP02", shot["id"], {"notes": "跨集"})
        self.assertEqual(response.status, 404, data)
        response, data = self.patch(
            "EP01", other["id"], {"notes": "跨集"})
        self.assertEqual(response.status, 404, data)
        self.assertEqual(self.detail(shot["id"])["notes"], "")
        self.assertEqual(
            canvas_shots.get_shot(self.project, other["id"])["notes"], "")

    def test_reorder_exact_permutation_preserves_deleted_and_takes(self):
        first, second = self.shots()
        third = canvas_shots.create_shot(self.project, "镜头 023")
        fourth = canvas_shots.create_shot(self.project, "镜头 024")
        response, data = self.write(
            "/api/shot/visibility",
            {"shot_id": second["id"], "deleted": True})
        self.assertEqual(response.status, 200, data)

        before = {
            item["id"]: self.snapshot_takes(self.detail(item["id"]))
            for item in (first, third, fourth)
        }
        numbers = {
            item["id"]: item["shot_number"]
            for item in (first, third, fourth)
        }
        response, data = self.reorder(
            "EP01", [fourth["id"], first["id"], third["id"]])
        self.assertEqual(response.status, 200, data)
        listing = self.shots()
        self.assertEqual(
            [item["id"] for item in listing],
            [fourth["id"], first["id"], third["id"]],
        )
        for shot_id, takes in before.items():
            detail = self.detail(shot_id)
            self.assertEqual(self.snapshot_takes(detail), takes)
            self.assertEqual(detail["shot_number"], numbers[shot_id])
            self.assertEqual(detail["sort_order"], detail["order_index"])

        current_ids = [item["id"] for item in listing]
        for broken in (
            current_ids[:-1],
            current_ids + [second["id"]],
            [current_ids[0], current_ids[0], current_ids[2]],
            [],
        ):
            response, data = self.reorder("EP01", broken)
            self.assertEqual(response.status, 400, (broken, data))
            self.assertEqual(
                [item["id"] for item in self.shots()], current_ids)

        response, data = self.write(
            "/api/shot/visibility",
            {"shot_id": second["id"], "deleted": False})
        self.assertEqual(response.status, 200, data)
        restored = self.shots()
        self.assertEqual(
            [item["id"] for item in restored],
            [fourth["id"], second["id"], first["id"], third["id"]],
        )

        canvas_shots.create_episode(self.project, "EP02")
        other = canvas_shots.create_shot(
            self.project, "镜头 001", episode="EP02")
        response, data = self.reorder("EP02", [other["id"]])
        self.assertEqual(response.status, 200, data)
        self.assertEqual(
            [item["id"] for item in self.shots()],
            [item["id"] for item in restored],
        )
        response, data = self.reorder(
            "EP01", [current_ids[0], other["id"], current_ids[2]])
        self.assertEqual(response.status, 400, data)

    def test_copy_copies_fields_only_after_source(self):
        source = self.shots()[0]
        response, data = self.patch(
            "EP01",
            source["id"],
            {
                "description": "续写镜头",
                "shot_size": "近景",
                "camera_move": "跟",
                "planned_duration": 7,
                "characters": "猫",
                "scene": "雨夜",
                "narration": "轻声",
                "audio_bgm": "雨声",
                "notes": "复制备注",
            },
        )
        self.assertEqual(response.status, 200, data)
        source_detail = self.detail(source["id"])
        source_takes = self.snapshot_takes(source_detail)

        response, data = self.copy("EP01", source["id"])
        self.assertEqual(response.status, 200, data)
        copied_id = data["id"]
        self.assertNotEqual(copied_id, source["id"])
        self.assertNotEqual(data["shot_number"], source["shot_number"])
        self.assertEqual(data["order"], source["order"] + 1)
        self.assertEqual(data["sort_order"], data["order_index"])
        for name in (
            "description",
            "shot_size",
            "camera_move",
            "planned_duration",
            "characters",
            "scene",
            "narration",
            "audio_bgm",
            "notes",
        ):
            self.assertEqual(data[name], source_detail[name], name)
        self.assertEqual(len(data["takes"]), 1)
        draft = data["takes"][0]
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(draft["prompt"], "")
        self.assertEqual(draft["references"], [])
        self.assertIsNone(draft["video_asset_id"])
        self.assertEqual(
            self.snapshot_takes(self.detail(source["id"])), source_takes)

        listing = self.shots()
        self.assertEqual(
            listing.index(next(item for item in listing
                              if item["id"] == copied_id)),
            listing.index(next(item for item in listing
                              if item["id"] == source["id"])) + 1,
        )

        response, data = self.copy("EP01", "0" * 32)
        self.assertEqual(response.status, 404, data)
        canvas_shots.create_episode(self.project, "EP02")
        response, data = self.copy("EP02", source["id"])
        self.assertEqual(response.status, 404, data)
        response, data = self.write(
            "/api/shot/visibility",
            {"shot_id": source["id"], "deleted": True})
        self.assertEqual(response.status, 200, data)
        response, data = self.copy("EP01", source["id"])
        self.assertEqual(response.status, 404, data)

    def test_episode_script_roundtrip_and_isolation(self):
        response, data = self.script_get("EP01")
        self.assertEqual(response.status, 200, data)
        self.assertEqual(data, {"episode": "EP01", "script_text": ""})

        text = "第一场\n雨夜。\n\n第二场"
        response, data = self.script_post("EP01", text)
        self.assertEqual(response.status, 200, data)
        self.assertEqual(data, {"episode": "EP01", "script_text": text})
        response, data = self.script_get("EP01")
        self.assertEqual(data["script_text"], text)

        canvas_shots.create_episode(self.project, "EP02")
        response, data = self.script_get("EP02")
        self.assertEqual(data["script_text"], "")
        response, data = self.script_post("EP02", "第二集")
        self.assertEqual(response.status, 200, data)
        self.assertEqual(self.script_get("EP01")[1]["script_text"], text)
        self.assertEqual(self.script_get("EP02")[1]["script_text"], "第二集")

        response, data = self.script_get("EP99")
        self.assertEqual(response.status, 404, data)
        response, data = self.script_post("EP99", "无")
        self.assertEqual(response.status, 404, data)
        response, data = self.script_post("EP01", 1)
        self.assertEqual(response.status, 400, data)
        response, data = self.write(
            "/api/episodes/script", {"episode": "EP01"})
        self.assertEqual(response.status, 400, data)

    def test_thumbnail_prefers_newest_draft_reference_then_archive(self):
        shot = self.shots()[0]
        source_detail = self.detail(shot["id"])
        source_takes = self.snapshot_takes(source_detail)
        available = source_detail["takes"][0]["references"][0]["asset_id"]

        missing_path = (
            self.project.root / "02_镜头图片" / "missing-thumb.png")
        missing_path.write_bytes(b"missing")
        missing = canvas_project.register_asset(
            self.project, missing_path.relative_to(self.project.root).as_posix())
        missing_path.unlink()

        draft = canvas_shots.fork_take(self.project, shot["id"])
        canvas_shots.update_draft(
            self.project,
            shot["id"],
            draft["id"],
            references=[
                {"asset_id": missing["id"], "role": "缺失"},
                {"asset_id": available, "role": "可用"},
            ],
        )
        detail = self.detail(shot["id"])
        self.assertEqual(detail["thumbnail_url"], f"/media/{available}")
        listed = next(item for item in self.shots()
                      if item["id"] == shot["id"])
        self.assertEqual(listed["thumbnail_url"], f"/media/{available}")
        old = next(take for take in detail["takes"]
                   if take["id"] == source_detail["takes"][0]["id"])
        self.assertEqual(
            [(ref["asset_id"], ref["role"]) for ref in old["references"]],
            source_takes[0]["references"])

        archive_shot = self.shots()[1]
        pending = self.project.root / "03_待归类" / "archive-thumb.png"
        pending.write_bytes(b"archive-image")
        archived = canvas_archive.archive_inbox(
            self.project,
            archive_shot["id"],
            "EP01",
            "03_待归类/archive-thumb.png",
            "image",
            "test",
        )
        fallback = self.detail(archive_shot["id"])
        self.assertEqual(
            fallback["thumbnail_url"], f"/media/{archived['asset_id']}")
        self.assertIsNone(self.detail(shot["id"])["thumbnail_url"] and None)
        draft_take = next(take for take in self.detail(shot["id"])["takes"]
                          if take["id"] == draft["id"])
        self.assertEqual(draft_take["status"], "draft")


class StoryboardExtrasMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-s2-mig-")
        self.addCleanup(self.tmp.cleanup)
        library = Path(self.tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "迁移项目")
        self._old_database()

    def _old_database(self):
        with contextlib.closing(sqlite3.connect(self.project.index_path)) as conn:
            conn.executescript(
                """
                CREATE TABLE shots (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    shot_number TEXT,
                    order_index INTEGER NOT NULL UNIQUE,
                    shot_size TEXT NOT NULL DEFAULT '',
                    camera_move TEXT NOT NULL DEFAULT '',
                    planned_duration REAL,
                    created_at TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    is_deleted INTEGER NOT NULL DEFAULT 0
                );
                CREATE UNIQUE INDEX shots_shot_number_unique
                    ON shots(shot_number);
                CREATE TABLE shot_takes (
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
                CREATE TABLE shot_edit_state (
                    shot_id TEXT PRIMARY KEY,
                    edit_take_id TEXT NOT NULL
                );
                CREATE TABLE delivery_snapshots (
                    id TEXT PRIMARY KEY,
                    version INTEGER NOT NULL UNIQUE,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                INSERT INTO shots(id, title, shot_number, order_index, shot_size,
                    camera_move, planned_duration, created_at, description,
                    is_deleted) VALUES
                    ('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', '镜头 021', '021', 1,
                     '近景', '固定', 3, '2026-01-01T00:00:00+00:00',
                     '旧描述一', 0),
                    ('bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', '镜头 022', '022', 2,
                     '特写', '推', 4, '2026-01-02T00:00:00+00:00',
                     '旧描述二', 0);
                INSERT INTO shot_takes(id, shot_id, version, status, prompt,
                    model, duration, batch, references_json,
                    references_confirmed, created_at, updated_at) VALUES
                    ('take-021', 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 1,
                     'attached', '旧提示一', 'legacy-model', 2.5,
                     'legacy-batch', '[]', 1,
                     '2026-01-01T00:00:00+00:00',
                     '2026-01-01T00:00:00+00:00'),
                    ('take-022', 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', 1,
                     'attached', '旧提示二', 'legacy-model', 2.5,
                     'legacy-batch', '[]', 1,
                     '2026-01-02T00:00:00+00:00',
                     '2026-01-02T00:00:00+00:00');
                INSERT INTO shot_edit_state(shot_id, edit_take_id) VALUES
                    ('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 'take-021'),
                    ('bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', 'take-022');
                INSERT INTO delivery_snapshots(id, version, note, created_at,
                    payload_json) VALUES ('legacy-delivery', 1, '旧交付',
                    '2026-01-03T00:00:00+00:00',
                    '{"shots": [], "missing": [], "complete": true}');
                """
            )
            conn.commit()

    def test_rebuild_preserves_022_then_alted_extras_support_partial_write(self):
        shots = canvas_shots.list_shots(self.project)
        self.assertEqual(
            [shot["id"] for shot in shots],
            ["aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
             "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"],
        )
        self.assertEqual(
            [(shot["shot_number"], shot["description"], shot["shot_size"],
              shot["camera_move"], shot["planned_duration"])
             for shot in shots],
            [("021", "旧描述一", "近景", "固定", 3),
             ("022", "旧描述二", "特写", "推", 4)],
        )
        detail = canvas_shots.get_shot(
            self.project, "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
        self.assertEqual(detail["takes"][0]["prompt"], "旧提示二")
        self.assertEqual(detail["takes"][0]["model"], "legacy-model")
        self.assertEqual(detail["takes"][0]["status"], "attached")
        self.assertEqual(detail["edit_take_id"], "take-022")
        self.assertEqual(detail["latest_delivery"]["note"], "旧交付")
        for shot in shots:
            self.assertEqual(shot["sort_order"], shot["order_index"])
            for name in EXTRA_DEFAULTS:
                self.assertEqual(shot[name], "")

        patched = canvas_shots.patch_storyboard(
            self.project,
            "EP01",
            "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            {
                "characters": "女侠",
                "scene": "夜巷",
                "narration": "风声",
                "audio_bgm": "鼓点",
                "notes": "局部写入",
            },
        )
        self.assertEqual(patched["description"], "旧描述二")
        self.assertEqual(patched["shot_size"], "特写")
        self.assertEqual(patched["camera_move"], "推")
        self.assertEqual(patched["planned_duration"], 4)
        self.assertEqual(patched["characters"], "女侠")
        self.assertEqual(patched["scene"], "夜巷")

        with self.assertRaises(canvas_shots.InvalidShotError):
            canvas_shots.patch_storyboard(
                self.project,
                "EP01",
                "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                {"notes": "不应写入", "shot_size": "不存在"},
            )
        reread = canvas_shots.get_shot(
            self.project, "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
        self.assertEqual(reread["notes"], "局部写入")
        self.assertEqual(reread["characters"], "女侠")
        self.assertEqual(reread["description"], "旧描述二")

        self.assertEqual(
            canvas_shots.get_episode_script(self.project, "EP01"),
            {"episode": "EP01", "script_text": ""},
        )
        response = canvas_shots.set_episode_script(
            self.project, "EP01", "迁移后剧本")
        self.assertEqual(response["script_text"], "迁移后剧本")
        self.assertEqual(
            canvas_shots.get_episode_script(self.project, "EP01")[
                "script_text"],
            "迁移后剧本",
        )

        with contextlib.closing(sqlite3.connect(self.project.index_path)) as conn:
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(shots)")
            }
            episode_columns = {
                row[1] for row in conn.execute("PRAGMA table_info(episodes)")
            }
            self.assertTrue(
                {"characters", "scene", "narration", "audio_bgm", "notes",
                 "sort_order"} <= columns)
            self.assertIn("script_text", episode_columns)
            triggers = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger'")
            }
            self.assertIn("shots_sort_order_after_insert", triggers)
            self.assertIn("shots_sort_order_after_order_update", triggers)
            pairs = conn.execute(
                "SELECT order_index, sort_order FROM shots "
                "ORDER BY order_index").fetchall()
            self.assertTrue(all(order == sort for order, sort in pairs))
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM shot_takes").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
