import contextlib
import http.client
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

import app
import canvas_archive
import canvas_assets
import canvas_project
import canvas_shots


class PublicAssetStorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        library = Path(self._tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "公共素材测试")
        self.shot = canvas_shots.create_shot(self.project, "公共素材镜头", episode="EP01")

    def tearDown(self):
        self._tmp.cleanup()

    def _create(self, category, name, description=""):
        return canvas_assets.create_public_asset(
            self.project, category, name, description
        )

    def _upload(self, public_id, name, data=b"image-bytes", **meta):
        return canvas_assets.upload_public_asset(
            self.project, public_id, name, io.BytesIO(data), len(data), **meta
        )

    def _pending(self, *parts, data=b"inbox-image"):
        path = self.project.root / canvas_project.PENDING_DIR_NAME
        for part in parts[:-1]:
            path = path / part
            path.mkdir(exist_ok=True)
        path = path / parts[-1]
        path.write_bytes(data)
        return path

    def test_create_list_contract_and_name_validation(self):
        asset = self._create("character", "小云", "主角")
        self.assertEqual(
            set(asset),
            {"id", "category", "name", "description", "template", "structured",
             "legacy_description", "selected_asset_id", "thumbnail_url"},
        )
        self.assertEqual(asset["category"], "character")
        self.assertIsNone(asset["selected_asset_id"])
        self.assertIsNone(asset["thumbnail_url"])
        listed = canvas_assets.list_public_assets(self.project)
        self.assertEqual([item["name"] for item in listed], ["小云"])

        with self.assertRaises(canvas_project.CanvasError):
            self._create("character", "小云")
        for bad in ("CON", "trail.", "bad/name", "bad:name", "COM1", "LPT9", ""):
            with self.assertRaises(canvas_project.CanvasError):
                self._create("prop", bad)
        with self.assertRaises(canvas_project.CanvasError):
            self._create("unknown", "合法")

    def test_structured_template_aggregation_retains_legacy_description(self):
        asset = self._create("character", "小云", "旧描述")
        self.assertEqual(
            asset["template"],
            {"appearance": "", "personality": "", "notes": ""},
        )
        self.assertFalse(asset["structured"])
        self.assertEqual(asset["legacy_description"], "旧描述")

        with self.assertRaises(canvas_project.CanvasError):
            canvas_assets.patch_public_asset(
                self.project, asset["id"],
                template={"environment": "室内"},
            )

        patched = canvas_assets.patch_public_asset(
            self.project, asset["id"],
            template={
                "appearance": "银发",
                "personality": "冷静",
                "notes": "",
            },
        )
        self.assertTrue(patched["structured"])
        self.assertEqual(
            patched["template"],
            {"appearance": "银发", "personality": "冷静", "notes": ""},
        )
        self.assertEqual(patched["description"], "外貌：银发\n性格：冷静")
        self.assertEqual(patched["legacy_description"], "旧描述")
        self.assertEqual(
            canvas_assets.list_public_assets(self.project)[0]["description"],
            "外貌：银发\n性格：冷静",
        )

        kept = canvas_assets.patch_public_asset(
            self.project, asset["id"], description="补充自由描述"
        )
        self.assertEqual(kept["description"], "外貌：银发\n性格：冷静")
        self.assertEqual(kept["legacy_description"], "补充自由描述")

        cleared = canvas_assets.patch_public_asset(
            self.project, asset["id"],
            template={"appearance": "", "personality": "", "notes": ""},
        )
        self.assertFalse(cleared["structured"])
        self.assertEqual(cleared["description"], "补充自由描述")

        created = canvas_assets.create_public_asset(
            self.project, "scene", "街道", "旧场景",
            template={
                "environment": "雨夜",
                "style": "冷色",
                "notes": "地面积水",
            },
        )
        self.assertTrue(created["structured"])
        self.assertEqual(
            created["description"], "环境：雨夜\n风格：冷色\n备注：地面积水"
        )
        self.assertEqual(created["legacy_description"], "旧场景")

    def test_extract_uses_all_active_episodes_and_is_idempotent(self):
        canvas_shots.create_episode(self.project, "EP02")
        canvas_shots.patch_storyboard(
            self.project, "EP01", self.shot["id"],
            {"characters": "小云，阿离、阿明/小雨 小云", "scene": " 雨夜街道 "},
        )
        other = canvas_shots.create_shot(self.project, "第二镜头", episode="EP02")
        canvas_shots.patch_storyboard(
            self.project, "EP02", other["id"],
            {"characters": "阿离", "scene": "雨夜街道"},
        )
        deleted = canvas_shots.create_shot(self.project, "删除镜头", episode="EP02")
        canvas_shots.patch_storyboard(
            self.project, "EP02", deleted["id"],
            {"characters": "幽灵", "scene": "不存在"},
        )
        canvas_shots.set_shot_visibility(self.project, deleted["id"], True)

        result = canvas_assets.extract_public_assets(self.project)
        self.assertEqual(result["created_count"], 5)
        names = {(item["category"], item["name"]) for item in result["assets"]}
        self.assertEqual(
            names,
            {
                ("character", "小云"), ("character", "阿离"),
                ("character", "阿明"), ("character", "小雨"),
                ("scene", "雨夜街道"),
            },
        )
        scene = next(item for item in result["assets"] if item["category"] == "scene")
        canvas_assets.patch_public_asset(self.project, scene["id"], "保留描述")
        again = canvas_assets.extract_public_assets(self.project)
        self.assertEqual(again["created_count"], 0)
        self.assertEqual(len(again["assets"]), 5)
        self.assertEqual(
            next(item for item in again["assets"] if item["id"] == scene["id"])["description"],
            "保留描述",
        )

    def test_upload_metadata_selection_and_delete_keep_file(self):
        owner = self._create("scene", "街道")
        first = self._upload(owner["id"], "../../街景.png", b"one", source_tool="tool-a")
        self.assertEqual(
            first["relative_path"], "01_共享素材/场景/街道/街景.png"
        )
        self.assertEqual(first["selected_asset_id"], first["asset_id"])
        self.assertTrue((self.project.root / first["relative_path"]).is_file())

        second = self._upload(owner["id"], "街景.png", b"two")
        self.assertEqual(
            second["relative_path"], "01_共享素材/场景/街道/街景_v2.png"
        )
        self.assertEqual(
            canvas_assets.list_public_assets(self.project)[0]["selected_asset_id"],
            first["asset_id"],
        )
        selected = canvas_assets.select_public_asset_image(
            self.project, owner["id"], second["asset_id"]
        )
        self.assertEqual(selected["selected_asset_id"], second["asset_id"])
        self.assertEqual(selected["thumbnail_url"], f"/media/{second['asset_id']}")

        other_owner = self._create("prop", "雨伞")
        other = self._upload(other_owner["id"], "雨伞.png", b"umbrella")
        with self.assertRaises(canvas_project.CanvasError):
            canvas_assets.select_public_asset_image(
                self.project, owner["id"], other["asset_id"]
            )

        canvas_assets.update_image_metadata(
            self.project, second["asset_id"], prompt="雨夜街景"
        )
        canvas_assets.update_image_metadata(
            self.project, second["asset_id"], revision_note="调整灯光"
        )
        metadata = canvas_assets.get_image_metadata(
            self.project, second["asset_id"]
        )
        self.assertEqual(metadata["prompt"], "雨夜街景")
        self.assertEqual(metadata["revision_note"], "调整灯光")
        self.assertEqual(metadata["source_tool"], "")
        self.assertEqual(metadata["public_asset_id"], owner["id"])

        canvas_assets.delete_public_asset(self.project, owner["id"])
        self.assertTrue((self.project.root / first["relative_path"]).is_file())
        self.assertTrue((self.project.root / second["relative_path"]).is_file())
        self.assertEqual(
            [item["name"] for item in canvas_assets.list_public_assets(self.project)],
            ["雨伞"],
        )
        with contextlib.closing(sqlite3.connect(str(self.project.index_path))) as conn:
            self.assertIsNotNone(
                conn.execute(
                    "SELECT 1 FROM assets WHERE id = ?", (second["asset_id"],)
                ).fetchone()
            )

    def test_upload_rejects_non_image_and_oversized(self):
        owner = self._create("character", "小云")
        with self.assertRaises(canvas_project.CanvasError):
            self._upload(owner["id"], "clip.mp4", b"video")
        with self.assertRaises(canvas_project.CanvasError):
            canvas_assets.upload_public_asset(
                self.project, owner["id"], "huge.png", io.BytesIO(b""),
                canvas_archive.MAX_ARCHIVE_BYTES + 1,
            )

    def test_inbox_only_accepts_images_from_pending_and_preserves_source(self):
        owner = self._create("character", "小云")
        source = self._pending("nested", "小云 头像.png")
        result = canvas_assets.inbox_public_asset(
            self.project, owner["id"], source.relative_to(self.project.root).as_posix(),
            source_tool="inbox",
        )
        self.assertFalse(source.exists())
        self.assertTrue(result["source_removed"])
        self.assertEqual(
            result["relative_path"], "01_共享素材/人物/小云/小云 头像.png"
        )
        self.assertEqual(result["source_tool"], "inbox")

        outside = self.project.root / canvas_archive.IMAGE_DIR_NAME / "outside.png"
        outside.write_bytes(b"outside")
        with self.assertRaises(canvas_project.CanvasError):
            canvas_assets.inbox_public_asset(
                self.project, owner["id"],
                outside.relative_to(self.project.root).as_posix(),
            )
        self.assertTrue(outside.exists())

        video = self._pending("clip.mp4", data=b"video")
        with self.assertRaises(canvas_project.CanvasError):
            canvas_assets.inbox_public_asset(
                self.project, owner["id"], video.relative_to(self.project.root).as_posix(),
            )
        self.assertTrue(video.exists())

        registered = self._pending("registered.png")
        canvas_project.register_asset(
            self.project, registered.relative_to(self.project.root).as_posix()
        )
        with self.assertRaises(canvas_project.CanvasError):
            canvas_assets.inbox_public_asset(
                self.project, owner["id"],
                registered.relative_to(self.project.root).as_posix(),
            )
        self.assertTrue(registered.exists())

    def _archive_image(self, shot, filename="main.png", data=b"main-image"):
        pending = self._pending(filename, data=data)
        return canvas_archive.archive_inbox(
            self.project,
            shot["id"],
            shot.get("episode_id", "EP01"),
            pending.relative_to(self.project.root).as_posix(),
            "image",
            "test",
        )

    def test_matched_public_assets_do_not_supply_shot_thumbnail(self):
        canvas_shots.patch_storyboard(
            self.project, "EP01", self.shot["id"],
            {"characters": "小云、阿离", "scene": "雨夜街道"},
        )
        xiaoyun = self._create("character", "小云")
        scene = self._create("scene", "雨夜街道")
        self._upload(xiaoyun["id"], "小云.png", b"xy")
        self._upload(scene["id"], "街道.png", b"street")

        detail = canvas_shots.get_shot(self.project, self.shot["id"])
        self.assertEqual(
            [(item["category"], item["name"]) for item in detail["public_assets"]],
            [("character", "小云"), ("scene", "雨夜街道")],
        )
        self.assertIsNone(detail["thumbnail_url"])
        self.assertIsNone(detail["selected_image"])
        listed = canvas_shots.list_shots(self.project, episode="EP01")[0]
        self.assertIsNone(listed["thumbnail_url"])

        archived = self._archive_image(self.shot)
        selected = canvas_assets.select_shot_image(
            self.project, self.shot["id"], archived["asset_id"]
        )
        self.assertEqual(selected["shot_id"], self.shot["id"])
        self.assertEqual(selected["selected_asset_id"], archived["asset_id"])
        self.assertEqual(
            selected["thumbnail_url"], f"/media/{archived['asset_id']}"
        )

        detail = canvas_shots.get_shot(self.project, self.shot["id"])
        self.assertEqual(
            detail["thumbnail_url"], f"/media/{archived['asset_id']}")
        self.assertEqual(
            detail["selected_image"]["asset_id"], archived["asset_id"])
        self.assertEqual(
            detail["selected_image"]["thumbnail_url"],
            f"/media/{archived['asset_id']}",
        )
        self.assertEqual(detail["selected_image"]["prompt"], "")
        self.assertEqual(detail["selected_image_id"], archived["asset_id"])

    def test_shot_selection_is_independent_of_takes_and_draft_references(self):
        archived = self._archive_image(self.shot)
        before = canvas_shots.get_shot(self.project, self.shot["id"])
        canvas_assets.select_shot_image(
            self.project, self.shot["id"], archived["asset_id"])
        after = canvas_shots.get_shot(self.project, self.shot["id"])
        self.assertEqual(after["takes"], before["takes"])
        self.assertEqual(after["edit_take_id"], before["edit_take_id"])

        draft = next(take for take in after["takes"] if take["status"] == "draft")
        public = self._upload(self._create("prop", "雨伞")["id"], "雨伞.png", b"x")
        canvas_shots.update_draft(
            self.project, self.shot["id"], draft["id"],
            references=[{"asset_id": public["asset_id"], "role": "reference"}],
        )
        detail = canvas_shots.get_shot(self.project, self.shot["id"])
        self.assertEqual(
            detail["thumbnail_url"], f"/media/{archived['asset_id']}")
        self.assertEqual(
            detail["selected_image"]["asset_id"], archived["asset_id"])

        canvas_assets.update_shot_image_metadata(
            self.project, self.shot["id"], prompt="主参考",
            revision_note="保持构图", source_tool="manual",
        )
        metadata = canvas_assets.get_shot_image_metadata(
            self.project, shot_id=self.shot["id"])
        self.assertEqual(metadata["prompt"], "主参考")
        self.assertEqual(metadata["revision_note"], "保持构图")
        self.assertEqual(metadata["source_tool"], "manual")
        self.assertEqual(metadata["asset_id"], archived["asset_id"])
        detail = canvas_shots.get_shot(self.project, self.shot["id"])
        self.assertEqual(detail["selected_image"]["prompt"], "主参考")

    def test_shot_selection_validates_shot_image_media_episode_and_owner(self):
        other = canvas_shots.create_shot(self.project, "第二镜头", episode="EP01")
        other_image = self._archive_image(other, "other.png")

        public_image = self._upload(
            self._create("prop", "雨伞")["id"], "雨伞.png", b"public")
        video = self.project.root / "05_镜头视频" / "clip.mp4"
        video.write_bytes(b"video")
        video_asset = canvas_project.register_asset(
            self.project, video.relative_to(self.project.root).as_posix())
        loose = self.project.root / "02_镜头图片" / "loose.png"
        loose.write_bytes(b"loose")
        loose_asset = canvas_project.register_asset(
            self.project, loose.relative_to(self.project.root).as_posix())

        for asset_id in (
            other_image["asset_id"],
            public_image["asset_id"],
            video_asset["asset_id"],
            loose_asset["asset_id"],
        ):
            with self.assertRaises(canvas_project.CanvasError):
                canvas_assets.select_shot_image(
                    self.project, self.shot["id"], asset_id)
        self.assertIsNone(
            canvas_shots.get_shot(self.project, self.shot["id"])["selected_image"])

        canvas_shots.create_episode(self.project, "EP02")
        ep2 = canvas_shots.create_shot(self.project, "跨集镜头", episode="EP02")
        ep2_image = self._archive_image(ep2, "ep2.png")
        with self.assertRaises(canvas_project.CanvasError):
            canvas_assets.select_shot_image(
                self.project, self.shot["id"], ep2_image["asset_id"])

        own = self._archive_image(self.shot, "own.png", b"own")
        (self.project.root / own["relative_path"]).unlink()
        with self.assertRaises(canvas_project.CanvasError):
            canvas_assets.select_shot_image(
                self.project, self.shot["id"], own["asset_id"])

    def test_shot_selection_accepts_confirmed_existing_image_reference(self):
        ref = self.project.root / "02_镜头图片" / "approved.png"
        ref.write_bytes(b"approved")
        ref_asset = canvas_project.register_asset(
            self.project, ref.relative_to(self.project.root).as_posix())
        video = self.project.root / "05_镜头视频" / "approved.mp4"
        video.write_bytes(b"video")
        video_asset = canvas_project.register_asset(
            self.project, video.relative_to(self.project.root).as_posix())
        take = self.shot["takes"][0]
        canvas_shots.update_draft(
            self.project, self.shot["id"], take["id"],
            references=[{"asset_id": ref_asset["id"], "role": "approved"}],
        )
        canvas_shots.attach_video(
            self.project, self.shot["id"], take["id"],
            video_asset["id"], confirm_references=True)
        selected = canvas_assets.select_shot_image(
            self.project, self.shot["id"], ref_asset["id"])
        self.assertEqual(selected["asset_id"], ref_asset["id"])

        unconfirmed = canvas_shots.create_shot(self.project, "未确认镜头")
        loose = self.project.root / "02_镜头图片" / "unconfirmed.png"
        loose.write_bytes(b"unconfirmed")
        loose_asset = canvas_project.register_asset(
            self.project, loose.relative_to(self.project.root).as_posix())
        canvas_shots.update_draft(
            self.project, unconfirmed["id"], unconfirmed["takes"][0]["id"],
            references=[{"asset_id": loose_asset["id"], "role": "draft"}],
        )
        with self.assertRaises(canvas_project.CanvasError):
            canvas_assets.select_shot_image(
                self.project, unconfirmed["id"], loose_asset["id"])


class PublicAssetHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="public-assets-http-")
        self.addCleanup(self.tmp.cleanup)
        library = Path(self.tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "公共素材接口")
        self.shot = canvas_shots.create_shot(
            self.project, "公共素材镜头", episode="EP01")
        self.server = app.build_server(self.project, port=0, token="public-token")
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

    def json_request(self, method, path, payload=None, token=True,
                     content_type="application/json"):
        headers = {}
        body = None
        if payload is not None:
            headers["Content-Type"] = content_type
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if token:
            headers["X-Canvas-Token"] = self.server.token
        if method == "POST":
            headers["Origin"] = self.origin
        response, data = self.request(method, path, headers, body)
        return response, json.loads(data.decode("utf-8"))

    def test_public_asset_routes_and_protection(self):
        response, data = self.json_request("GET", "/api/public-assets")
        self.assertEqual(response.status, 200, data)
        self.assertEqual(data, {"assets": []})

        response, created = self.json_request(
            "POST", "/api/public-assets/create",
            {"category": "character", "name": "小云", "description": "主角"},
        )
        self.assertEqual(response.status, 200, created)
        response, listed = self.json_request("GET", "/api/public-assets")
        self.assertEqual(
            listed,
            {"assets": [{
                "id": created["id"], "category": "character", "name": "小云",
                "description": "主角",
                "template": {"appearance": "", "personality": "", "notes": ""},
                "structured": False, "legacy_description": "主角",
                "selected_asset_id": None, "thumbnail_url": None,
            }]},
        )

        response, patched = self.json_request(
            "POST", "/api/public-assets/patch",
            {"id": created["id"], "description": "新描述"},
        )
        self.assertEqual(response.status, 200, patched)
        self.assertEqual(patched["description"], "新描述")

        response, extracted = self.json_request(
            "POST", "/api/public-assets/extract", {})
        self.assertEqual(response.status, 200, extracted)
        self.assertEqual(extracted["created_count"], 0)
        self.assertEqual(len(extracted["assets"]), 1)

        response, image = self.json_request(
            "POST", "/api/public-assets/upload",
            {"id": created["id"], "relative_path": "03_待归类/不存在.png"},
        )
        self.assertIn(response.status, (400, 404, 415))

        response, denied = self.json_request(
            "POST", "/api/public-assets/create",
            {"category": "prop", "name": "雨伞"}, token=False,
        )
        self.assertEqual(response.status, 403, denied)

        response, deleted = self.json_request(
            "POST", "/api/public-assets/delete", {"id": created["id"]})
        self.assertEqual(response.status, 200, deleted)
        self.assertTrue(deleted["deleted"])

    def test_upload_select_and_image_metadata_routes(self):
        response, owner = self.json_request(
            "POST", "/api/public-assets/create",
            {"category": "scene", "name": "街道"},
        )
        self.assertEqual(response.status, 200, owner)
        body = b"http-image"
        query = (
            f"?id={owner['id']}&filename=street.png&source_tool=ui"
            "&prompt=rain&revision_note=first"
        )
        headers = {
            "Content-Type": "application/octet-stream",
            "Content-Length": str(len(body)),
            "Origin": self.origin,
            "X-Canvas-Token": self.server.token,
        }
        response, raw = self.request(
            "POST", "/api/public-assets/upload" + query, headers, body)
        uploaded = json.loads(raw.decode("utf-8"))
        self.assertEqual(response.status, 200, uploaded)
        asset_id = uploaded["asset_id"]
        self.assertEqual(uploaded["relative_path"], "01_共享素材/场景/街道/street.png")

        response, selected = self.json_request(
            "POST", "/api/public-assets/select",
            {"id": owner["id"], "asset_id": asset_id},
        )
        self.assertEqual(response.status, 200, selected)
        self.assertEqual(selected["selected_asset_id"], asset_id)
        self.assertEqual(selected["thumbnail_url"], f"/media/{asset_id}")

        response, metadata = self.json_request(
            "GET", f"/api/public-assets/image?asset_id={asset_id}")
        self.assertEqual(response.status, 200, metadata)
        self.assertEqual(metadata["prompt"], "rain")
        self.assertEqual(metadata["revision_note"], "first")
        self.assertEqual(metadata["source_tool"], "ui")
        self.assertTrue(metadata["is_selected"])

        response, metadata = self.json_request(
            "POST", "/api/public-assets/image",
            {"asset_id": asset_id, "revision_note": "second"},
        )
        self.assertEqual(response.status, 200, metadata)
        self.assertEqual(metadata["prompt"], "rain")
        self.assertEqual(metadata["revision_note"], "second")
        self.assertTrue(metadata["is_selected"])

    def _archive_image(self, shot_id, filename="main.png", data=b"http-main"):
        pending = self.project.root / "03_待归类" / filename
        pending.write_bytes(data)
        return canvas_archive.archive_inbox(
            self.project, shot_id, "EP01",
            f"03_待归类/{filename}", "image", "http-test")

    def test_shot_image_selection_metadata_and_candidate_routes(self):
        response, owner = self.json_request(
            "POST", "/api/public-assets/create",
            {"category": "scene", "name": "街道"},
        )
        self.assertEqual(response.status, 200, owner)
        public = canvas_assets.upload_public_asset(
            self.project, owner["id"], "street.png", io.BytesIO(b"street"),
            6, prompt="public-prompt")

        response, public_images = self.json_request(
            "GET", f"/api/public-assets/images?id={owner['id']}")
        self.assertEqual(response.status, 200, public_images)
        self.assertEqual(public_images["id"], owner["id"])
        self.assertEqual(
            [item["asset_id"] for item in public_images["images"]],
            [public["asset_id"]],
        )
        self.assertEqual(public_images["images"][0]["prompt"], "public-prompt")
        self.assertTrue(public_images["images"][0]["is_selected"])

        archived = self._archive_image(self.shot["id"])
        response, candidates = self.json_request(
            "GET", f"/api/shot/images?shot_id={self.shot['id']}")
        self.assertEqual(response.status, 200, candidates)
        self.assertIsNone(candidates["selected_asset_id"])
        self.assertEqual(
            [item["asset_id"] for item in candidates["images"]],
            [archived["asset_id"]],
        )
        self.assertEqual(candidates["images"][0]["original_filename"], "main.png")
        self.assertFalse(candidates["images"][0]["is_selected"])

        response, selected = self.json_request(
            "POST", "/api/shot/image/select",
            {"shot_id": self.shot["id"], "asset_id": archived["asset_id"]})
        self.assertEqual(response.status, 200, selected)
        self.assertEqual(selected["selected_asset_id"], archived["asset_id"])
        self.assertEqual(
            selected["thumbnail_url"], f"/media/{archived['asset_id']}")

        response, denied = self.json_request(
            "POST", "/api/shot/image/select",
            {"shot_id": self.shot["id"], "asset_id": public["asset_id"]})
        self.assertIn(response.status, (400, 404, 415))

        response, metadata = self.json_request(
            "GET", f"/api/shot/image?shot_id={self.shot['id']}")
        self.assertEqual(response.status, 200, metadata)
        self.assertEqual(metadata["asset_id"], archived["asset_id"])
        self.assertEqual(metadata["prompt"], "")

        response, metadata = self.json_request(
            "POST", "/api/shot/image",
            {"shot_id": self.shot["id"], "prompt": "主参考",
             "revision_note": "保持构图"})
        self.assertEqual(response.status, 200, metadata)
        self.assertEqual(metadata["prompt"], "主参考")
        self.assertEqual(metadata["revision_note"], "保持构图")

        response, detail = self.json_request(
            "GET", f"/api/shots/{self.shot['id']}")
        self.assertEqual(response.status, 200, detail)
        self.assertEqual(
            detail["thumbnail_url"], f"/media/{archived['asset_id']}")
        self.assertEqual(detail["selected_image"]["prompt"], "主参考")
        self.assertEqual(detail["selected_image"]["revision_note"], "保持构图")

        response, candidates = self.json_request(
            "GET", f"/api/shot/images?shot_id={self.shot['id']}")
        self.assertEqual(response.status, 200, candidates)
        self.assertEqual(candidates["selected_asset_id"], archived["asset_id"])
        self.assertTrue(candidates["images"][0]["is_selected"])
        self.assertEqual(candidates["images"][0]["prompt"], "主参考")

        response, denied = self.json_request(
            "POST", "/api/shot/image/select",
            {"shot_id": self.shot["id"], "asset_id": archived["asset_id"]},
            token=False)
        self.assertEqual(response.status, 403, denied)


if __name__ == "__main__":
    unittest.main()
