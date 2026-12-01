import contextlib
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

import app
import canvas_assets
import canvas_project
import canvas_shots


class ShotPublicAssetStorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="shot-public-assets-")
        self.addCleanup(self._tmp.cleanup)
        library = Path(self._tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "镜头公共素材")
        self.shot = canvas_shots.create_shot(
            self.project, "镜头一", episode="EP01")
        canvas_shots.patch_storyboard(
            self.project, "EP01", self.shot["id"],
            {"characters": "小云、阿离，小云", "scene": "雨夜街道"},
        )
        self.umbrella = canvas_assets.create_public_asset(
            self.project, "prop", "雨伞")
        self.xiaoyun = canvas_assets.create_public_asset(
            self.project, "character", "小云")
        self.ali = canvas_assets.create_public_asset(
            self.project, "character", "阿离")
        self.street = canvas_assets.create_public_asset(
            self.project, "scene", "雨夜街道")

    def _pool(self, **kwargs):
        return canvas_assets.get_shot_public_asset_pool(
            self.project, self.shot["id"], **kwargs)

    def _set(self, ids, **kwargs):
        return canvas_assets.set_shot_public_asset_ids(
            self.project, self.shot["id"], ids, **kwargs)

    def _upload(self, owner, data=b"image-bytes"):
        return canvas_assets.upload_public_asset(
            self.project, owner["id"], "画面.png", __import__("io").BytesIO(data),
            len(data),
        )

    def _binding_rows(self):
        with contextlib.closing(sqlite3.connect(str(self.project.index_path))) as conn:
            return conn.execute(
                "SELECT public_asset_id, position FROM shot_public_assets "
                "WHERE shot_id = ? ORDER BY position",
                (self.shot["id"],),
            ).fetchall()

    def test_pool_puts_recommendations_first_and_never_auto_selects(self):
        pool = self._pool()
        self.assertEqual(pool["shot_id"], self.shot["id"])
        self.assertEqual(pool["episode_id"], "EP01")
        self.assertEqual(pool["selected_ids"], [])
        items = pool["public_assets"]
        self.assertEqual(
            [item["id"] for item in items],
            [self.xiaoyun["id"], self.ali["id"], self.street["id"],
             self.umbrella["id"]],
        )
        self.assertEqual(
            [item["recommended"] for item in items],
            [True, True, True, False],
        )
        self.assertTrue(all(item["is_selected"] is False for item in items))
        self.assertTrue(all(item["thumbnail_url"] is None for item in items))
        self.assertTrue(
            all(item["thumbnail_available"] is False for item in items))
        self.assertEqual(pool["assets"], items)
        self.assertEqual(self._binding_rows(), [])

        again = self._pool()
        self.assertEqual(again["selected_ids"], [])
        self.assertEqual(self._binding_rows(), [])

        uploaded = self._upload(self.xiaoyun)
        refreshed = self._pool()
        xiaoyun_item = next(
            item for item in refreshed["public_assets"]
            if item["id"] == self.xiaoyun["id"])
        self.assertEqual(xiaoyun_item["selected_asset_id"],
                         uploaded["asset_id"])
        self.assertEqual(xiaoyun_item["thumbnail_url"],
                         f"/media/{uploaded['asset_id']}")
        self.assertTrue(xiaoyun_item["thumbnail_available"])

        (self.project.root / uploaded["relative_path"]).unlink()
        missing = self._pool()
        missing_item = next(
            item for item in missing["public_assets"]
            if item["id"] == self.xiaoyun["id"])
        self.assertIsNone(missing_item["thumbnail_url"])
        self.assertFalse(missing_item["thumbnail_available"])

    def test_set_selection_persists_order_and_validates_before_replacement(self):
        xiaoyun = self.xiaoyun["id"]
        umbrella = self.umbrella["id"]
        before = canvas_shots.get_shot(self.project, self.shot["id"])
        before_takes = [
            (take["id"], take["updated_at"], take["references"])
            for take in before["takes"]
        ]

        selected = self._set([umbrella, xiaoyun])
        self.assertEqual(selected["selected_ids"], [umbrella, xiaoyun])
        self.assertEqual(
            self._binding_rows(), [(umbrella, 0), (xiaoyun, 1)])

        pool = self._pool()
        by_id = {item["id"]: item for item in pool["public_assets"]}
        self.assertTrue(by_id[umbrella]["is_selected"])
        self.assertEqual(by_id[umbrella]["position"], 0)
        self.assertTrue(by_id[xiaoyun]["is_selected"])
        self.assertEqual(by_id[xiaoyun]["position"], 1)
        self.assertFalse(by_id[self.ali["id"]]["is_selected"])

        reversed_order = self._set([xiaoyun, umbrella])
        self.assertEqual(reversed_order["selected_ids"], [xiaoyun, umbrella])
        detail = canvas_shots.get_shot(self.project, self.shot["id"])
        self.assertEqual(detail["selected_public_asset_ids"],
                         [xiaoyun, umbrella])
        self.assertEqual(detail["public_asset_ids"], [xiaoyun, umbrella])
        after_takes = [
            (take["id"], take["updated_at"], take["references"])
            for take in detail["takes"]
        ]
        self.assertEqual(after_takes, before_takes)

        with self.assertRaises(canvas_project.CanvasError):
            self._set([xiaoyun, xiaoyun])
        with self.assertRaises(canvas_project.CanvasError):
            self._set([xiaoyun, "not-a-uuid"])
        self.assertEqual(self._pool()["selected_ids"], [xiaoyun, umbrella])

        missing = uuid.uuid4().hex
        with self.assertRaises(canvas_assets.PublicAssetNotFoundError):
            self._set([xiaoyun, missing])
        self.assertEqual(self._pool()["selected_ids"], [xiaoyun, umbrella])

        self.assertEqual(self._set([])["selected_ids"], [])
        self.assertEqual(self._binding_rows(), [])

        with self.assertRaises(canvas_project.CanvasError):
            canvas_assets.set_shot_public_asset_ids(
                self.project, "0" * 32, [])

        canvas_shots.create_episode(self.project, "EP02")
        with self.assertRaises(canvas_project.CanvasError):
            self._set([], episode="EP02")

    def test_delete_public_asset_cleans_bindings_explicitly(self):
        xiaoyun = self.xiaoyun["id"]
        umbrella = self.umbrella["id"]
        self._set([umbrella, xiaoyun])
        with contextlib.closing(sqlite3.connect(str(self.project.index_path))) as conn:
            self.assertEqual(
                conn.execute("PRAGMA foreign_keys").fetchone()[0], 0)

        canvas_assets.delete_public_asset(self.project, umbrella)
        self.assertEqual(self._pool()["selected_ids"], [xiaoyun])
        self.assertEqual(
            canvas_shots.get_shot(
                self.project, self.shot["id"])["selected_public_asset_ids"],
            [xiaoyun],
        )
        with contextlib.closing(sqlite3.connect(str(self.project.index_path))) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM shot_public_assets "
                    "WHERE public_asset_id = ?", (umbrella,)
                ).fetchone()[0],
                0,
            )


class ShotPublicAssetHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="shot-public-http-")
        self.addCleanup(self.tmp.cleanup)
        library = Path(self.tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "镜头公共素材接口")
        self.shot = canvas_shots.create_shot(
            self.project, "接口镜头", episode="EP01")
        canvas_shots.patch_storyboard(
            self.project, "EP01", self.shot["id"],
            {"characters": "小云", "scene": "雨夜街道"},
        )
        self.xiaoyun = canvas_assets.create_public_asset(
            self.project, "character", "小云")
        self.street = canvas_assets.create_public_asset(
            self.project, "scene", "雨夜街道")
        self.server = app.build_server(
            self.project, port=0, token="shot-public-token")
        self.port = self.server.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.01},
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

    def json_request(self, method, path, payload=None, token=True):
        headers = {}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if token:
            headers["X-Canvas-Token"] = self.server.token
        if method == "POST":
            headers["Origin"] = self.origin
        response, data = self.request(method, path, headers, body)
        return response, json.loads(data.decode("utf-8"))

    def test_get_post_selection_and_session_validation(self):
        path = f"/api/shot/public-assets?shot_id={self.shot['id']}"
        response, pool = self.json_request("GET", path)
        self.assertEqual(response.status, 200, pool)
        self.assertEqual(pool["selected_ids"], [])
        self.assertEqual(
            [item["id"] for item in pool["public_assets"]],
            [self.xiaoyun["id"], self.street["id"]],
        )
        self.assertTrue(all(item["recommended"] for item in pool["public_assets"]))
        self.assertTrue(all(item["thumbnail_available"] is False
                            for item in pool["public_assets"]))

        response, selected = self.json_request(
            "POST", "/api/shot/public-assets",
            {"shot_id": self.shot["id"],
             "public_asset_ids": [self.street["id"], self.xiaoyun["id"]]},
        )
        self.assertEqual(response.status, 200, selected)
        self.assertEqual(
            selected["selected_ids"],
            [self.street["id"], self.xiaoyun["id"]],
        )

        response, pool = self.json_request("GET", path)
        self.assertEqual(response.status, 200, pool)
        self.assertEqual(
            pool["selected_ids"], [self.street["id"], self.xiaoyun["id"]])

        response, denied = self.json_request(
            "POST", "/api/shot/public-assets",
            {"shot_id": self.shot["id"], "public_asset_ids": []}, token=False)
        self.assertEqual(response.status, 403, denied)

        response, error = self.json_request("GET", "/api/shot/public-assets")
        self.assertEqual(response.status, 400, error)
        response, error = self.json_request(
            "GET", "/api/shot/public-assets?shot_id=bad")
        self.assertEqual(response.status, 400, error)
        response, error = self.json_request(
            "GET", f"/api/shot/public-assets?shot_id={'0' * 32}")
        self.assertEqual(response.status, 404, error)

        response, error = self.json_request(
            "POST", "/api/shot/public-assets", {"shot_id": self.shot["id"]})
        self.assertEqual(response.status, 400, error)
        response, error = self.json_request(
            "POST", "/api/shot/public-assets",
            {"shot_id": self.shot["id"],
             "public_asset_ids": [self.xiaoyun["id"], self.xiaoyun["id"]]})
        self.assertEqual(response.status, 400, error)
        response, error = self.json_request(
            "POST", "/api/shot/public-assets",
            {"shot_id": self.shot["id"],
             "public_asset_ids": [uuid.uuid4().hex]})
        self.assertEqual(response.status, 404, error)

        response, _ = self.json_request(
            "POST", "/api/episodes", {"id": "EP02"})
        self.assertEqual(response.status, 200)
        response, _ = self.json_request(
            "POST", "/api/episodes/select", {"id": "EP02"})
        self.assertEqual(response.status, 200)
        response, error = self.json_request("GET", path)
        self.assertEqual(response.status, 409, error)
        response, error = self.json_request(
            "POST", "/api/shot/public-assets",
            {"shot_id": self.shot["id"], "public_asset_ids": [],
             "episode": "EP01"})
        self.assertEqual(response.status, 409, error)


if __name__ == "__main__":
    unittest.main()
