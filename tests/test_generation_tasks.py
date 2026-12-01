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
import canvas_generation
import canvas_project
import canvas_shots


class GenerationTaskStorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="generation-tasks-")
        self.addCleanup(self._tmp.cleanup)
        library = Path(self._tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "生成任务")
        self.shot = canvas_shots.create_shot(
            self.project, "镜头一", episode="EP01")
        canvas_shots.patch_storyboard(
            self.project, "EP01", self.shot["id"],
            {"characters": "小云、阿离", "scene": "雨夜街道"},
        )
        self.xiaoyun = canvas_assets.create_public_asset(
            self.project, "character", "小云", "主角")
        self.ali = canvas_assets.create_public_asset(
            self.project, "character", "阿离")
        self.street = canvas_assets.create_public_asset(
            self.project, "scene", "雨夜街道")
        self.umbrella = canvas_assets.create_public_asset(
            self.project, "prop", "雨伞")

    def _upload(self, owner, name="画面.png", data=b"image-bytes", **meta):
        return canvas_assets.upload_public_asset(
            self.project, owner["id"], name, io.BytesIO(data), len(data),
            **meta)

    def _inbox(self, name="新图.png", data=b"inbox-image"):
        path = self.project.root / canvas_project.PENDING_DIR_NAME / name
        path.write_bytes(data)
        return path

    def test_public_asset_snapshot_handoff_and_manual_dispatch(self):
        uploaded = self._upload(
            self.xiaoyun, prompt="镜头提示", revision_note="修正")
        task = canvas_generation.create_task(
            self.project, "public_asset", self.xiaoyun["id"],
            prompt="生成小云", revision_note="保持笑容", episode="EP01")
        self.assertEqual(task["id"], "T001")
        self.assertEqual(task["task_id"], "T001")
        self.assertEqual(task["number"], 1)
        self.assertEqual(task["status"], "pending")
        self.assertEqual(task["provider"], "manual")
        self.assertEqual(task["episode"], "EP01")
        self.assertEqual(task["source_description"], "主角")
        self.assertEqual(
            task["destination_dir"], "01_共享素材/人物/小云")
        self.assertEqual(task["selected_paths"], [uploaded["relative_path"]])
        self.assertEqual(task["references"][0]["type"], "selected_image")
        self.assertIn("T001", task["handoff"])
        self.assertIn("主角", task["handoff"])
        self.assertIn(uploaded["relative_path"], task["handoff"])
        self.assertIn("manual", task["handoff"])
        self.assertEqual(task["handoff_text"], task["handoff"])
        self.assertEqual(task["target_dir"], task["destination_dir"])
        self.assertEqual(task["ref_asset_paths"], task["selected_paths"])
        self.assertEqual(task["ref_asset_paths"], [uploaded["relative_path"]])
        self.assertIsNone(task["result_media_id"])
        self.assertEqual(task["snapshot"]["status"], "pending")
        self.assertFalse(task["dispatch"]["dispatched"])

        (self.project.root / uploaded["relative_path"]).unlink()
        missing = canvas_generation.create_task(
            self.project, "public_asset", self.xiaoyun["id"],
            episode="EP01")
        self.assertEqual(missing["selected_paths"], [])
        self.assertEqual(missing["ref_asset_paths"], [])
        self.assertIsNone(missing["result_media_id"])
        self.assertIn("无可用参考图片", missing["handoff"])

    def test_shot_snapshot_orders_selected_and_ignores_unavailable(self):
        xiaoyun = self._upload(self.xiaoyun, "小云.png")
        ali = self._upload(self.ali, "阿离.png")
        self._upload(self.street, "街道.png")
        umbrella = self._upload(self.umbrella, "雨伞.png")
        canvas_assets.set_shot_public_asset_ids(
            self.project, self.shot["id"],
            [self.xiaoyun["id"], self.umbrella["id"], self.ali["id"]],
            episode="EP01")
        (self.project.root / xiaoyun["relative_path"]).unlink()
        (self.project.root / umbrella["relative_path"]).unlink()

        self._upload(self.ali, "阿离二.png")
        task = canvas_generation.create_task(
            self.project, "shot_ref", self.shot["id"], episode="EP01")
        self.assertEqual(task["destination_dir"], "02_镜头图片/EP01/001")
        self.assertEqual(task["target_dir"], task["destination_dir"])
        self.assertEqual(task["selected_paths"], [ali["relative_path"]])
        self.assertEqual(task["ref_asset_paths"], task["selected_paths"])
        self.assertEqual(len(task["references"]), 1)
        self.assertEqual(task["references"][0]["public_asset_id"],
                         self.ali["id"])
        self.assertNotIn(self.street["id"],
                         [ref["public_asset_id"] for ref in task["references"]])
        self.assertIn(ali["relative_path"], task["handoff"])

        canvas_shots.create_episode(self.project, "EP02")
        with self.assertRaises(canvas_generation.InvalidGenerationTaskError):
            canvas_generation.create_task(
                self.project, "shot_ref", self.shot["id"], episode="EP02")
        with self.assertRaises(canvas_assets.PublicAssetNotFoundError):
            canvas_generation.create_task(
                self.project, "public_asset", "0" * 32, episode="EP01")

    def test_cancel_and_mock_dispatch_once(self):
        class MockProvider(canvas_generation.BaseImageProvider):
            def __init__(self):
                self.calls = []

            def dispatch(self, task):
                self.calls.append(task["id"])
                return {"accepted": True}

        provider = MockProvider()
        canvas_generation.register_provider("mock", provider)
        self.addCleanup(canvas_generation.PROVIDERS.pop, "mock", None)
        task = canvas_generation.create_task(
            self.project, "public_asset", self.xiaoyun["id"],
            provider="mock", episode="EP01")
        self.assertEqual(provider.calls, ["T001"])
        self.assertTrue(task["dispatch"]["accepted"])
        self.assertTrue(task["dispatch"]["dispatched"])

        cancelled = canvas_generation.cancel_task(
            self.project, "T001", episode="EP01")
        self.assertEqual(cancelled["status"], "cancelled")
        again = canvas_generation.cancel_task(self.project, "T001")
        self.assertEqual(again["status"], "cancelled")
        self.assertEqual(provider.calls, ["T001"])

        completed = canvas_generation.create_task(
            self.project, "public_asset", self.xiaoyun["id"], episode="EP01")
        canvas_generation.complete_upload(
            self.project, completed["id"], "完成.png", io.BytesIO(b"done"), 4)
        with self.assertRaises(canvas_generation.GenerationTaskStateError):
            canvas_generation.cancel_task(self.project, completed["id"])
        with self.assertRaises(canvas_generation.InvalidGenerationTaskError):
            canvas_generation.create_task(
                self.project, "public_asset", self.xiaoyun["id"],
                provider="missing", episode="EP01")

    def test_completion_from_inbox_claims_metadata_and_is_idempotent(self):
        task = canvas_generation.create_task(
            self.project, "public_asset", self.xiaoyun["id"],
            prompt="生成提示", revision_note="修改意见", episode="EP01")
        self.assertIsNone(task["result_media_id"])
        source = self._inbox("成品.png", b"claim-me")
        completed = canvas_generation.complete_task(
            self.project, task["id"], source.relative_to(self.project.root)
            .as_posix())
        self.assertEqual(completed["status"], "completed")
        self.assertTrue(completed["result"]["source_removed"])
        self.assertFalse(source.exists())
        result = completed["result"]
        self.assertEqual(completed["result_media_id"], result["asset_id"])
        self.assertEqual(completed["target_dir"], completed["destination_dir"])
        self.assertEqual(completed["ref_asset_paths"],
                         completed["selected_paths"])
        self.assertTrue(result["relative_path"].startswith(
            "01_共享素材/人物/小云/"))
        with contextlib.closing(
                sqlite3.connect(str(self.project.index_path))) as conn:
            row = conn.execute(
                "SELECT prompt, revision_note, source_tool "
                "FROM public_asset_images WHERE asset_id = ?",
                (result["asset_id"],),
            ).fetchone()
        self.assertEqual(row, ("生成提示", "修改意见", "manual"))

        retry = canvas_generation.complete_task(
            self.project, "T001", "ignored.png")
        self.assertEqual(retry["status"], "completed")
        self.assertEqual(retry["result"]["asset_id"], result["asset_id"])
        self.assertEqual(retry["result_media_id"], result["asset_id"])
        self.assertEqual(retry["handoff_text"], retry["handoff"])
        self.assertEqual(
            canvas_generation.list_tasks(
                self.project, episode="EP01", status="completed")[0]["id"],
            "T001",
        )

    def test_target_directory_claim_rejects_unsafe_or_indexed_files(self):
        before = canvas_shots.get_shot(self.project, self.shot["id"])
        before_takes = [
            (take["id"], take["updated_at"]) for take in before["takes"]
        ]
        task = canvas_generation.create_task(
            self.project, "shot_ref", self.shot["id"], episode="EP01")
        directory = self.project.root / task["destination_dir"]
        dropped = directory / "成品.png"
        dropped.write_bytes(b"target-file")
        completed = canvas_generation.complete_task(
            self.project, task["id"], f"{task['destination_dir']}/成品.png")
        self.assertEqual(completed["status"], "completed")
        self.assertTrue(dropped.is_file())
        with contextlib.closing(
                sqlite3.connect(str(self.project.index_path))) as conn:
            archive = conn.execute(
                "SELECT shot_id, episode, kind, original_filename "
                "FROM archive_metadata WHERE asset_id = ?",
                (completed["result"]["asset_id"],),
            ).fetchone()
        self.assertEqual(archive, (self.shot["id"], "EP01", "image", "成品.png"))
        after = canvas_shots.get_shot(self.project, self.shot["id"])
        self.assertEqual(
            [(take["id"], take["updated_at"]) for take in after["takes"]],
            before_takes)
        self.assertIsNone(after["selected_image"])

        pending = canvas_generation.create_task(
            self.project, "shot_ref", self.shot["id"], episode="EP01")
        for bad in (
            str(dropped),
            "../outside.png",
            "03_待归类/../成品.png",
            f"02_镜头图片/EP01/001/{completed['result']['relative_path']
                                       .rsplit('/', 1)[-1]}",
        ):
            with self.assertRaises(canvas_project.CanvasError):
                canvas_generation.complete_task(
                    self.project, pending["id"], bad)
        self.assertEqual(
            canvas_generation.get_task(
                self.project, pending["id"])["status"], "pending")

    def test_shot_completion_carries_metadata_to_candidate_and_selection(self):
        before = canvas_shots.get_shot(self.project, self.shot["id"])
        before_takes = [
            (take["id"], take["updated_at"]) for take in before["takes"]
        ]
        task = canvas_generation.create_task(
            self.project, "shot_ref", self.shot["id"],
            prompt="生成镜头提示", revision_note="保持雨夜光线", episode="EP01")
        completed = canvas_generation.complete_upload(
            self.project, task["id"], "候选.png", io.BytesIO(b"candidate"), 9)
        asset_id = completed["result"]["asset_id"]

        unchanged = canvas_shots.get_shot(self.project, self.shot["id"])
        self.assertIsNone(unchanged["selected_image"])
        self.assertEqual(
            [(take["id"], take["updated_at"]) for take in unchanged["takes"]],
            before_takes)

        candidates = canvas_assets.list_shot_image_candidates(
            self.project, self.shot["id"], episode="EP01")
        candidate = next(
            image for image in candidates["images"]
            if image["asset_id"] == asset_id)
        self.assertFalse(candidate["is_selected"])
        self.assertEqual(candidate["prompt"], "生成镜头提示")
        self.assertEqual(candidate["revision_note"], "保持雨夜光线")

        selected = canvas_assets.select_shot_image(
            self.project, self.shot["id"], asset_id, episode="EP01")
        self.assertEqual(selected["asset_id"], asset_id)
        self.assertEqual(selected["prompt"], "生成镜头提示")
        self.assertEqual(selected["revision_note"], "保持雨夜光线")
        self.assertEqual(selected["source_tool"], "manual")
        after = canvas_shots.get_shot(self.project, self.shot["id"])
        self.assertEqual(
            [(take["id"], take["updated_at"]) for take in after["takes"]],
            before_takes)
        self.assertEqual(after["selected_image"]["prompt"], "生成镜头提示")
        self.assertEqual(
            after["selected_image"]["revision_note"], "保持雨夜光线")


class GenerationTaskHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="generation-http-")
        self.addCleanup(self.tmp.cleanup)
        library = Path(self.tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "生成任务接口")
        self.asset = canvas_assets.create_public_asset(
            self.project, "character", "小云", "主角")
        self.server = app.build_server(
            self.project, port=0, token="generation-token")
        self.port = self.server.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01}, daemon=True)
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

    def test_create_list_filter_cancel_and_guards(self):
        response, task = self.json_request(
            "POST", "/api/generation-tasks",
            {"target_type": "public_asset", "target_id": self.asset["id"],
             "prompt": "接口提示"})
        self.assertEqual(response.status, 200, task)
        self.assertEqual(task["id"], "T001")
        self.assertEqual(task["destination_dir"], "01_共享素材/人物/小云")

        response, listing = self.json_request("GET", "/api/generation-tasks")
        self.assertEqual(response.status, 200, listing)
        self.assertEqual([item["id"] for item in listing["tasks"]], ["T001"])
        self.assertEqual(listing["episode"], "EP01")
        response, filtered = self.json_request(
            "GET", "/api/generation-tasks?status=pending&target_type=public_asset")
        self.assertEqual(response.status, 200, filtered)
        self.assertEqual(len(filtered["tasks"]), 1)
        response, empty = self.json_request(
            "GET", "/api/generation-tasks?status=cancelled")
        self.assertEqual(empty["tasks"], [])

        response, denied = self.json_request(
            "POST", "/api/generation-tasks",
            {"target_type": "public_asset", "target_id": self.asset["id"]},
            token=False)
        self.assertEqual(response.status, 403, denied)
        response, error = self.json_request(
            "POST", "/api/generation-tasks", {"target_type": "bad",
                                              "target_id": self.asset["id"]})
        self.assertEqual(response.status, 400, error)
        response, error = self.json_request(
            "POST", "/api/generation-tasks",
            {"target_type": "public_asset", "target_id": "0" * 32})
        self.assertEqual(response.status, 404, error)

        response, cancelled = self.json_request(
            "POST", "/api/generation-tasks/T001/cancel", {})
        self.assertEqual(response.status, 200, cancelled)
        self.assertEqual(cancelled["status"], "cancelled")
        response, error = self.json_request(
            "POST", "/api/generation-tasks/T999/cancel", {})
        self.assertEqual(response.status, 404, error)

        canvas_shots.create_episode(self.project, "EP02")
        response, _ = self.json_request(
            "POST", "/api/episodes/select", {"id": "EP02"})
        self.assertEqual(response.status, 200)
        response, listing = self.json_request("GET", "/api/generation-tasks")
        self.assertEqual(listing["tasks"], [])
        response, error = self.json_request(
            "POST", "/api/generation-tasks",
            {"target_type": "public_asset", "target_id": self.asset["id"],
             "episode": "EP01"})
        self.assertEqual(response.status, 409, error)

    def test_complete_json_and_multipart_upload(self):
        response, task = self.json_request(
            "POST", "/api/generation-tasks",
            {"target_type": "public_asset", "target_id": self.asset["id"],
             "prompt": "提示"})
        self.assertEqual(response.status, 200, task)
        inbox = (
            self.project.root / canvas_project.PENDING_DIR_NAME / "接口图.png")
        inbox.write_bytes(b"json-complete")
        response, completed = self.json_request(
            "POST", "/api/generation-tasks/T001/complete",
            {"relative_path": f"{canvas_project.PENDING_DIR_NAME}/接口图.png"})
        self.assertEqual(response.status, 200, completed)
        self.assertEqual(completed["status"], "completed")
        self.assertTrue(completed["result"]["relative_path"].startswith(
            "01_共享素材/人物/小云/"))
        self.assertFalse(inbox.exists())
        response, retry = self.json_request(
            "POST", "/api/generation-tasks/T001/complete", {})
        self.assertEqual(response.status, 200, retry)
        self.assertEqual(
            retry["result"]["asset_id"], completed["result"]["asset_id"])

        response, second = self.json_request(
            "POST", "/api/generation-tasks",
            {"target_type": "public_asset", "target_id": self.asset["id"]})
        self.assertEqual(response.status, 200, second)
        boundary = "----generation-test"
        body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; '
            'filename="上传.png"\r\nContent-Type: image/png\r\n\r\n'
        ).encode("utf-8") + b"multipart-image" + (
            f"\r\n--{boundary}--\r\n"
        ).encode("utf-8")
        response, data = self.request(
            "POST", f"/api/generation-tasks/{second['id']}/complete",
            {
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(body)),
                "X-Canvas-Token": self.server.token,
                "Origin": self.origin,
            },
            body,
        )
        uploaded = json.loads(data.decode("utf-8"))
        self.assertEqual(response.status, 200, uploaded)
        self.assertEqual(uploaded["status"], "completed")
        self.assertTrue(uploaded["result"]["relative_path"].startswith(
            "01_共享素材/人物/小云/"))
        self.assertEqual(
            self.project.root.joinpath(
                *uploaded["result"]["relative_path"].split("/")).read_bytes(),
            b"multipart-image",
        )


if __name__ == "__main__":
    unittest.main()
