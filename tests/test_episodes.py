import contextlib
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

import app
import canvas_project
import canvas_shots


class EpisodeHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-episodes-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "demo-project"
        self.library = Path(self.tmp.name) / "not-yet-created-library"
        self.project = app.seed_demo(self.root)
        self.server = app.build_server(
            self.project, port=0, token="episode-token", library=self.library
        )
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

    def select(self, episode):
        response, data = self.write("/api/episodes/select", {"id": episode})
        self.assertEqual(response.status, 200, data)
        return data

    def test_episode_catalog_session_and_validation(self):
        response, session = self.json_request("GET", "/api/session")
        self.assertEqual(response.status, 200, session)
        self.assertEqual(session["active_episode"], "EP01")
        self.assertEqual(session["library_path"], str(self.library))
        self.assertFalse(self.library.exists())

        response, catalog = self.json_request("GET", "/api/episodes")
        self.assertEqual(response.status, 200, catalog)
        self.assertEqual(catalog["episodes"], [{"id": "EP01"}])
        self.assertEqual(catalog["active_episode"], "EP01")

        response, created = self.write("/api/episodes", {"id": "EP02"})
        self.assertEqual(response.status, 200, created)
        self.assertEqual(created["id"], "EP02")
        self.assertTrue(created["created"])
        response, created = self.write("/api/episodes", {"id": "EP02"})
        self.assertEqual(response.status, 200, created)
        self.assertFalse(created["created"])

        response, catalog = self.json_request("GET", "/api/episodes")
        self.assertEqual([item["id"] for item in catalog["episodes"]],
                         ["EP01", "EP02"])
        self.assertEqual(catalog["active_episode"], "EP01")

        self.select("EP02")
        _, session = self.json_request("GET", "/api/session")
        self.assertEqual(session["active_episode"], "EP02")
        self.assertEqual(
            self.json_request("GET", "/api/episodes")[1]["active_episode"], "EP02"
        )

        for bad in ("EP1", "EP00001", "ep01", "EP-01", "EP 01", "EP01A",
                    "EP01 ", "", "EP"):
            response, error = self.write("/api/episodes", {"id": bad})
            self.assertEqual(response.status, 400, (bad, error))
            response, error = self.write("/api/episodes/select", {"id": bad})
            self.assertEqual(response.status, 400, (bad, error))

        response, error = self.write("/api/episodes/select", {"id": "EP77"})
        self.assertEqual(response.status, 404, error)

        response, created = self.write("/api/episodes", {"id": "EP0001"})
        self.assertEqual(response.status, 200, created)
        self.assertEqual(created["id"], "EP0001")
        self.assertFalse(self.library.exists())

    def test_active_episode_filters_shots_numbers_and_inserts(self):
        ep01 = self.shots()
        self.assertEqual([shot["shot_number"] for shot in ep01], ["021", "022"])
        ep01_ids = [shot["id"] for shot in ep01]

        self.write("/api/episodes", {"id": "EP02"})
        self.select("EP02")
        self.assertEqual(self.shots(), [])

        response, shot22 = self.write("/api/shots", {"title": "镜头 022"})
        self.assertEqual(response.status, 200, shot22)
        self.assertEqual(shot22["episode_id"], "EP02")
        self.assertEqual(shot22["shot_number"], "022")
        self.assertEqual(shot22["order"], 1)
        response, shot23 = self.write("/api/shots", {"title": "镜头 023"})
        self.assertEqual(shot23["shot_number"], "023")
        self.assertEqual(shot23["order"], 2)
        response, inserted = self.write(
            "/api/shots", {"after_shot_id": shot22["id"]}
        )
        self.assertEqual(response.status, 200, inserted)
        self.assertEqual(inserted["shot_number"], "022A")
        self.assertEqual(inserted["order"], 2)

        listing = self.shots()
        self.assertEqual(
            [shot["shot_number"] for shot in listing], ["022", "022A", "023"]
        )
        self.assertEqual([shot["order"] for shot in listing], [1, 2, 3])
        self.assertEqual(listing[2]["id"], shot23["id"])
        self.assertEqual(listing[2]["title"], "镜头 023")

        response, error = self.write(
            "/api/shots", {"after_shot_id": ep01[0]["id"]}
        )
        self.assertEqual(response.status, 400, error)
        self.assertEqual(
            [shot["id"] for shot in self.shots()],
            [shot22["id"], inserted["id"], shot23["id"]],
        )

        self.select("EP01")
        listing = self.shots()
        self.assertEqual([shot["id"] for shot in listing], ep01_ids)
        self.assertEqual([shot["shot_number"] for shot in listing], ["021", "022"])
        self.assertEqual([shot["order"] for shot in listing], [1, 2])
        _, detail = self.json_request("GET", f"/api/shots/{ep01[1]['id']}")
        self.assertEqual(detail["takes"][0]["status"], "attached")
        self.assertEqual(detail["takes"][0]["prompt"], "猫笼广告的收尾")
        self.assertEqual(detail["latest_delivery"], None)

    def test_same_number_stable_across_episodes_and_legacy_defaults(self):
        ep01 = self.shots()
        legacy_created = canvas_shots.create_shot(self.project, "镜头 022")
        self.assertEqual(legacy_created["episode_id"], "EP01")
        self.assertEqual(legacy_created["shot_number"], "003")
        self.assertEqual(
            [shot["episode_id"] for shot in canvas_shots.list_shots(self.project)],
            ["EP01", "EP01", "EP01"],
        )

        canvas_shots.create_episode(self.project, "EP02")
        direct = canvas_shots.create_shot(
            self.project, "镜头 022", episode="EP02"
        )
        self.assertEqual(direct["episode_id"], "EP02")
        self.assertEqual(direct["shot_number"], "022")
        self.assertEqual(direct["order"], 1)
        self.assertEqual(
            [item["shot_number"] for item in canvas_shots.list_shots(
                self.project, episode="EP02")],
            ["022"],
        )
        self.assertEqual(
            [item["shot_number"] for item in canvas_shots.list_shots(self.project)],
            ["021", "022", "003"],
        )
        self.assertEqual(canvas_shots.list_episodes(self.project), ["EP01", "EP02"])
        with self.assertRaises(canvas_shots.InvalidShotError):
            canvas_shots.create_shot(
                self.project, after_shot_id=ep01[0]["id"], episode="EP02"
            )
        with self.assertRaises(canvas_shots.InvalidShotError):
            canvas_shots.create_shot(self.project, episode="EP1")

    def test_cross_episode_seams_rejected_and_delivery_scoped(self):
        ep01 = self.shots()
        self.write("/api/episodes", {"id": "EP02"})
        self.select("EP02")
        _, first = self.write("/api/shots", {"title": "镜头 022"})
        _, second = self.write("/api/shots", {"title": "镜头 023"})
        _, ep01_first = self.json_request("GET", f"/api/shots/{ep01[0]['id']}")
        video_asset = ep01_first["takes"][0]["video_asset_id"]
        for shot in (first, second):
            _, attached = self.write(
                "/api/attach",
                {
                    "shot_id": shot["id"],
                    "take_id": shot["takes"][0]["id"],
                    "video_asset_id": video_asset,
                    "confirm_references": True,
                },
            )
            response, _ = self.write(
                "/api/select",
                {"shot_id": shot["id"], "take_id": attached["id"]},
            )
            self.assertEqual(response.status, 200)
        response, seam = self.json_request(
            "GET", f"/api/seam?left={first['id']}&right={second['id']}"
        )
        self.assertEqual(response.status, 200, seam)
        self.assertEqual(seam["left_order"], 1)
        self.assertEqual(seam["right_order"], 2)
        response, bridge = self.write(
            "/api/seam/bridge", {"left": first["id"], "right": second["id"]}
        )
        self.assertEqual(response.status, 200, bridge)
        self.assertEqual(bridge["bridge_status"], "active")

        for left, right in (
            (ep01[0]["id"], first["id"]),
            (ep01[1]["id"], second["id"]),
            (second["id"], ep01[0]["id"]),
        ):
            response, error = self.json_request(
                "GET", f"/api/seam?left={left}&right={right}"
            )
            self.assertEqual(response.status, 400, (left, right, error))
            response, error = self.write(
                "/api/seam/bridge", {"left": left, "right": right}
            )
            self.assertEqual(response.status, 400, (left, right, error))

        _, delivery = self.json_request("GET", "/api/delivery")
        self.assertEqual([item["shot_id"] for item in delivery["shots"]],
                         [first["id"], second["id"]])
        response, snapshot = self.write("/api/delivery/snapshot", {"note": "EP02"})
        self.assertEqual(response.status, 200, snapshot)
        self.assertEqual([item["shot_id"] for item in snapshot["shots"]],
                         [first["id"], second["id"]])
        self.assertTrue(snapshot["complete"])
        ep02_snapshot_id = snapshot["id"]

        self.select("EP01")
        _, delivery = self.json_request("GET", "/api/delivery")
        self.assertEqual([item["shot_id"] for item in delivery["shots"]],
                         [shot["id"] for shot in ep01])
        self.assertIsNone(delivery["latest_delivery"])
        response, snapshot = self.write("/api/delivery/snapshot", {"note": "EP01"})
        self.assertEqual(response.status, 200, snapshot)
        self.assertEqual([item["shot_id"] for item in snapshot["shots"]],
                         [shot["id"] for shot in ep01])
        self.assertNotEqual(snapshot["id"], ep02_snapshot_id)
        _, delivery = self.json_request("GET", "/api/delivery")
        self.assertEqual(delivery["latest_delivery"]["note"], "EP01")

        self.select("EP02")
        _, delivery = self.json_request("GET", "/api/delivery")
        self.assertEqual(delivery["latest_delivery"]["note"], "EP02")
        self.assertEqual(
            [item["shot_id"] for item in delivery["latest_delivery"]["shots"]],
            [first["id"], second["id"]],
        )
        _, detail = self.json_request("GET", f"/api/shots/{first['id']}")
        self.assertEqual(detail["latest_delivery"]["note"], "EP02")


class EpisodeMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-migrate-")
        self.addCleanup(self.tmp.cleanup)
        self.library = Path(self.tmp.name) / "library"
        self.library.mkdir()
        self.project = canvas_project.new_project(self.library, "迁移项目")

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
                    ('a' || substr(hex(randomblob(15)), 1, 31), '镜头 021', '021',
                     1, '近景', '固定', 3, '2026-01-01T00:00:00+00:00', '旧描述一', 0),
                    ('b' || substr(hex(randomblob(15)), 1, 31), '镜头 022', '022',
                     2, '特写', '推', 4, '2026-01-02T00:00:00+00:00', '旧描述二', 0);
                """
            )
            rows = conn.execute(
                "SELECT id FROM shots ORDER BY order_index"
            ).fetchall()
            for position, (shot_id,) in enumerate(rows):
                conn.execute(
                    "INSERT INTO shot_takes(id, shot_id, version, status, prompt, "
                    "model, duration, batch, references_json, references_confirmed, "
                    "created_at, updated_at) VALUES (?, ?, 1, 'attached', ?, "
                    "'legacy-model', 2.5, 'legacy-batch', '[]', 1, ?, ?)",
                    (
                        f"take-{position}",
                        shot_id,
                        f"旧提示{position}",
                        "2026-01-01T00:00:00+00:00",
                        "2026-01-01T00:00:00+00:00",
                    ),
                )
                conn.execute(
                    "INSERT INTO shot_edit_state(shot_id, edit_take_id) "
                    "VALUES (?, ?)",
                    (shot_id, f"take-{position}"),
                )
            conn.execute(
                "INSERT INTO delivery_snapshots(id, version, note, created_at, "
                "payload_json) VALUES ('legacy-delivery', 1, '旧交付', "
                "'2026-01-03T00:00:00+00:00', ?)",
                (json.dumps({"shots": [], "missing": [], "complete": True}),),
            )
            conn.commit()

    def _schema_sql(self):
        with contextlib.closing(sqlite3.connect(self.project.index_path)) as conn:
            return conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='shots'"
            ).fetchone()[0]

    def test_old_schema_migrates_to_ep01_atomically(self):
        self._old_database()
        before_rows = [
            ("021", 1, "旧描述一", "近景", "固定", 3),
            ("022", 2, "旧描述二", "特写", "推", 4),
        ]
        shots = canvas_shots.list_shots(self.project)
        self.assertEqual(
            [(shot["shot_number"], shot["order"], shot["description"],
              shot["shot_size"], shot["camera_move"], shot["planned_duration"])
             for shot in shots],
            before_rows,
        )
        self.assertTrue(all(shot["episode_id"] == "EP01" for shot in shots))
        original_ids = [shot["id"] for shot in shots]
        detail = canvas_shots.get_shot(self.project, original_ids[0])
        self.assertEqual(detail["takes"][0]["prompt"], "旧提示0")
        self.assertEqual(detail["takes"][0]["model"], "legacy-model")
        self.assertEqual(detail["edit_take_id"], "take-0")
        self.assertEqual(detail["latest_delivery"]["note"], "旧交付")

        schema = self._schema_sql()
        compact = "".join(schema.lower().split())
        self.assertIn("unique(episode_id,order_index)", compact)
        self.assertNotIn("order_indexintegernotnullunique", compact)
        with contextlib.closing(sqlite3.connect(self.project.index_path)) as conn:
            indexes = {
                row[1]: row[2]
                for row in conn.execute("PRAGMA index_list(shots)")
            }
            self.assertNotIn("shots_shot_number_unique", indexes)
            columns = {
                row[1] for row in conn.execute("PRAGMA table_info(shots)")
            }
            self.assertIn("episode_id", columns)
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM delivery_snapshots "
                    "WHERE episode_id = 'EP01'"
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM shot_takes"
                ).fetchone()[0],
                2,
            )

        canvas_shots.create_episode(self.project, "EP02")
        duplicate = canvas_shots.create_shot(
            self.project, "镜头 021", order=1, episode="EP02"
        )
        self.assertEqual(duplicate["shot_number"], "021")
        self.assertEqual(duplicate["order"], 1)
        ep02 = canvas_shots.list_shots(self.project, episode="EP02")
        self.assertEqual([item["id"] for item in ep02], [duplicate["id"]])
        self.assertEqual(
            [shot["id"] for shot in canvas_shots.list_shots(self.project)],
            original_ids,
        )

    def test_early_schema_is_upgraded_and_number_backfilled(self):
        with contextlib.closing(sqlite3.connect(self.project.index_path)) as conn:
            conn.executescript(
                """
                CREATE TABLE shots (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    order_index INTEGER NOT NULL UNIQUE,
                    created_at TEXT NOT NULL
                );
                INSERT INTO shots(id, title, order_index, created_at)
                VALUES ('11111111111111111111111111111111', '镜头 015', 1,
                        '2025-01-01T00:00:00+00:00'),
                       ('22222222222222222222222222222222', '无编号', 2,
                        '2025-01-02T00:00:00+00:00');
                """
            )
            conn.commit()
        shots = canvas_shots.list_shots(self.project)
        self.assertEqual(
            [(shot["shot_number"], shot["order"], shot["description"])
             for shot in shots],
            [("015", 1, ""), ("002", 2, "")],
        )
        self.assertTrue(all(shot["episode_id"] == "EP01" for shot in shots))
        self.assertEqual(len(shots[0]["id"]), 32)
        self.assertEqual(canvas_shots.list_episodes(self.project), ["EP01"])


if __name__ == "__main__":
    unittest.main()
