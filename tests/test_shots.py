import tempfile
import unittest
from pathlib import Path

import canvas_project
import canvas_shots


class ShotLifecycleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        library = Path(self._tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "镜头流程")
        self.images = self.project.root / "02_镜头图片" / "shot-001"
        self.videos = self.project.root / "05_镜头视频" / "shot-001"
        self.images.mkdir(parents=True)
        self.videos.mkdir(parents=True)
        self.start = self._asset(self.images / "start.png")
        self.target = self._asset(self.images / "target.png")
        self.tail = self._asset(self.images / "tail.png")
        self.video1 = self._asset(self.videos / "take-001.webm")
        self.video2 = self._asset(self.videos / "take-002.webm")

    def tearDown(self):
        self._tmp.cleanup()

    def _asset(self, path):
        path.write_bytes(b"fixture-" + path.name.encode("utf-8"))
        return canvas_project.register_asset(
            self.project, path.relative_to(self.project.root).as_posix()
        )

    def _refs(self, *pairs):
        return [{"asset_id": asset["id"], "role": role} for asset, role in pairs]

    def _shot(self, title, order, prompt):
        return canvas_shots.create_shot(
            self.project,
            title,
            order=order,
            prompt=prompt,
            model="model-local",
            duration=2.0,
            batch="batch-1",
            references=self._refs((self.start, "start"), (self.target, "target")),
        )

    def test_fork_replaces_tail_without_touching_source_or_edit_choice(self):
        shot = self._shot("021", 1, "原始提示")
        v1 = shot["takes"][0]
        v1_attached = canvas_shots.attach_video(
            self.project, shot["id"], v1["id"], self.video1["id"], confirm_references=True
        )
        self.assertTrue(v1_attached["references_confirmed"])
        canvas_shots.set_edit_take(self.project, shot["id"], v1["id"])

        forked = canvas_shots.fork_take(self.project, shot["id"])
        self.assertEqual(forked["status"], "draft")
        self.assertIsNone(forked["video_asset_id"])
        self.assertEqual(forked["parent_take_id"], v1["id"])
        self.assertEqual(forked["prompt"], "原始提示")
        self.assertEqual([ref["role"] for ref in forked["references"]], ["start", "target"])

        edited = canvas_shots.update_draft(
            self.project,
            shot["id"],
            forked["id"],
            prompt="新提示",
            references=self._refs((self.start, "start"), (self.tail, "target")),
        )
        self.assertEqual(edited["prompt"], "新提示")
        self.assertEqual(
            [ref["asset_id"] for ref in edited["references"]],
            [self.start["id"], self.tail["id"]],
        )

        detail = canvas_shots.get_shot(self.project, shot["id"])
        old = next(take for take in detail["takes"] if take["id"] == v1["id"])
        self.assertEqual(old["prompt"], "原始提示")
        self.assertEqual(old["video_asset_id"], self.video1["id"])
        self.assertEqual(
            [ref["asset_id"] for ref in old["references"]],
            [self.start["id"], self.target["id"]],
        )
        self.assertEqual(detail["edit_take_id"], v1["id"])

        v2_attached = canvas_shots.attach_video(
            self.project, shot["id"], forked["id"], self.video2["id"], confirm_references=True
        )
        detail = canvas_shots.get_shot(self.project, shot["id"])
        self.assertEqual(v2_attached["version"], 2)
        self.assertEqual(detail["edit_take_id"], v1["id"])
        self.assertEqual(
            next(take for take in detail["takes"] if take["id"] == v1["id"])["video_asset_id"],
            self.video1["id"],
        )

    def test_reopen_preserves_order_inputs_and_locked_snapshot(self):
        second = self._shot("B", 2, "第二镜")
        first = self._shot("A", 1, "第一镜")
        self.assertEqual(
            [shot["id"] for shot in canvas_shots.list_shots(self.project)],
            [first["id"], second["id"]],
        )

        take = canvas_shots.attach_video(
            self.project,
            first["id"],
            first["takes"][0]["id"],
            self.video1["id"],
            confirm_references=True,
        )
        canvas_shots.set_edit_take(self.project, first["id"], take["id"])
        snap = canvas_shots.snapshot_delivery(self.project, note="首次交付")
        self.assertEqual(snap["version"], 1)

        reopened = canvas_project.open_project(self.project.root)
        self.assertEqual(
            [shot["id"] for shot in canvas_shots.list_shots(reopened)],
            [first["id"], second["id"]],
        )
        detail = canvas_shots.get_shot(reopened, first["id"])
        stored = detail["takes"][0]
        self.assertEqual([ref["role"] for ref in stored["references"]], ["start", "target"])
        self.assertEqual([ref["position"] for ref in stored["references"]], [0, 1])
        self.assertEqual(stored["snapshot"]["inputs"]["prompt"], "第一镜")
        self.assertTrue(stored["references_confirmed"])
        self.assertEqual(detail["edit_take_id"], take["id"])
        self.assertEqual(detail["latest_delivery"]["version"], 1)

        with self.assertRaises(canvas_shots.LockedTakeError):
            canvas_shots.update_draft(reopened, first["id"], take["id"], prompt="不能改")
        self.assertEqual(
            canvas_shots.get_shot(reopened, first["id"])["takes"][0]["prompt"], "第一镜"
        )

    def test_cross_shot_pointer_and_media_types_rejected(self):
        first = self._shot("A", 1, "第一镜")
        second = self._shot("B", 2, "第二镜")
        take = canvas_shots.attach_video(
            self.project,
            first["id"],
            first["takes"][0]["id"],
            self.video1["id"],
            confirm_references=True,
        )

        with self.assertRaises(canvas_shots.CrossShotError):
            canvas_shots.set_edit_take(self.project, second["id"], take["id"])
        with self.assertRaises(canvas_shots.CrossShotError):
            canvas_shots.attach_video(
                self.project, second["id"], take["id"], self.video2["id"]
            )
        with self.assertRaises(canvas_shots.CrossShotError):
            canvas_shots.mark_review(self.project, second["id"], take["id"], "rejected")

        draft = canvas_shots.fork_take(self.project, first["id"])
        with self.assertRaises(canvas_shots.InvalidMediaTypeError):
            canvas_shots.attach_video(
                self.project, first["id"], draft["id"], self.start["id"]
            )
        with self.assertRaises(canvas_shots.InvalidMediaTypeError):
            canvas_shots.update_draft(
                self.project,
                first["id"],
                draft["id"],
                references=[{"asset_id": self.video1["id"], "role": "start"}],
            )

    def test_edit_delivery_and_unconfirmed_refs_stay_independent(self):
        shot = self._shot("021", 1, "原始提示")
        v1 = canvas_shots.attach_video(
            self.project, shot["id"], shot["takes"][0]["id"], self.video1["id"]
        )
        self.assertFalse(v1["references_confirmed"])
        self.assertEqual(v1["references_status"], "unconfirmed")
        self.assertEqual(len(v1["references"]), 2)

        forked = canvas_shots.fork_take(self.project, shot["id"])
        canvas_shots.update_draft(
            self.project,
            shot["id"],
            forked["id"],
            prompt="尾部修订",
            references=self._refs((self.start, "start"), (self.tail, "target")),
        )
        v2 = canvas_shots.attach_video(
            self.project, shot["id"], forked["id"], self.video2["id"], confirm_references=True
        )
        self.assertTrue(v2["references_confirmed"])

        canvas_shots.set_edit_take(self.project, shot["id"], v1["id"])
        snap = canvas_shots.snapshot_delivery(self.project, note="交付 v1")
        self.assertEqual(snap["shots"][0]["edit_take_id"], v1["id"])

        canvas_shots.set_edit_take(self.project, shot["id"], v2["id"])
        marked = canvas_shots.mark_review(
            self.project, shot["id"], v2["id"], "rejected", "尾部不匹配"
        )
        marked = canvas_shots.mark_review(
            self.project, shot["id"], v2["id"], "needs_work", "调整尾部后复审"
        )
        self.assertEqual(marked["review"]["decision"], "needs_work")
        self.assertEqual(marked["review"]["note"], "调整尾部后复审")
        self.assertTrue(marked["review"]["updated_at"])

        reopened = canvas_project.open_project(self.project.root)
        detail = canvas_shots.get_shot(reopened, shot["id"])
        self.assertEqual(detail["edit_take_id"], v2["id"])
        self.assertEqual(detail["latest_delivery"]["version"], 1)
        self.assertEqual(
            detail["latest_delivery"]["shots"][0]["edit_take_id"], v1["id"]
        )
        persisted = next(take for take in detail["takes"] if take["id"] == v2["id"])
        self.assertEqual(persisted["review"]["decision"], "needs_work")
        self.assertEqual(persisted["review"]["note"], "调整尾部后复审")

        missing = self._shot("022", 2, "第二镜")
        listing = canvas_shots.export_edit_list(reopened)
        self.assertEqual(listing["shots"][0]["edit_take_id"], v2["id"])
        self.assertFalse(listing["shots"][0]["missing"])
        self.assertTrue(listing["shots"][1]["missing"])
        self.assertEqual(listing["missing"], [missing["id"]])
        self.assertFalse(listing["complete"])


if __name__ == "__main__":
    unittest.main()
