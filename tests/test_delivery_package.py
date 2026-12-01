import csv
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import canvas_delivery
import canvas_project
import canvas_shots


class DeliveryPackageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        library = Path(self._tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "交付测试")
        self.videos = self.project.root / "05_镜头视频"
        self.videos.mkdir(exist_ok=True)
        self.delivery = self.project.root / canvas_delivery.DELIVERY_DIR_NAME

    def tearDown(self):
        self._tmp.cleanup()

    def _asset(self, name, data=None):
        path = self.videos / name
        path.write_bytes(data if data is not None else f"bytes-{name}".encode("utf-8"))
        return canvas_project.register_asset(
            self.project, path.relative_to(self.project.root).as_posix()
        )

    def _shot(self, title, order, description="", duration=5.0, episode="EP01"):
        if episode not in canvas_shots.list_episodes(self.project):
            canvas_shots.create_episode(self.project, episode)
        return canvas_shots.create_shot(
            self.project,
            title,
            episode=episode,
            order=order,
            description=description,
            duration=duration,
        )

    def _select(self, shot, asset):
        take = canvas_shots.attach_video(
            self.project,
            shot["id"],
            shot["takes"][0]["id"],
            asset["id"],
            confirm_references=True,
        )
        canvas_shots.set_edit_take(self.project, shot["id"], take["id"])
        return take

    def _manifest(self, result):
        path = Path(result["output_path"]) / canvas_delivery.MANIFEST_FILENAME
        raw = path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return list(csv.reader(handle))

    def test_exports_selected_takes_in_shot_order_and_marks_missing_rows(self):
        first = self._shot("002", 1, description="=SUM(1,1)|坏字段", duration=4.5)
        second = self._shot("001", 2, description="正常描述", duration=6)
        third = self._shot("003", 3, description="未选择", duration=2)
        fourth = self._shot("004", 4, description="文件丢失", duration=3)
        canvas_shots.set_shot_storyboard(
            self.project, first["id"], "=SUM(1,1)|坏字段", "中景", "固定", 5
        )
        canvas_shots.set_shot_storyboard(
            self.project, second["id"], "正常描述", "近景", "固定", 6
        )
        asset_a = self._asset("a.mp4", b"AAAA")
        asset_b = self._asset("b.WEBM", b"BBBB")
        asset_c = self._asset("c.mov", b"CCCC")
        unused = self._asset("unused.mp4", b"UNUSED")
        self._select(first, asset_a)
        self._select(second, asset_b)
        canvas_shots.attach_video(
            self.project,
            third["id"],
            third["takes"][0]["id"],
            unused["id"],
            confirm_references=True,
        )
        self._select(fourth, asset_c)
        (self.videos / "c.mov").unlink()

        result = canvas_delivery.export_davinci(self.project, "EP01")

        self.assertEqual(
            set(result),
            {"relative_path", "output_path", "packaged_count", "missing_count"},
        )
        self.assertEqual(result["packaged_count"], 2)
        self.assertEqual(result["missing_count"], 2)
        package = Path(result["output_path"])
        self.assertEqual(package.parent, self.delivery)
        self.assertEqual(result["relative_path"], package.relative_to(self.project.root).as_posix())
        self.assertTrue(package.name.startswith("EP01_交付包_"))
        self.assertEqual((package / "001_EP01_002.mp4").read_bytes(), b"AAAA")
        self.assertEqual((package / "002_EP01_001.WEBM").read_bytes(), b"BBBB")
        self.assertFalse(any(item.name.startswith("003_") for item in package.iterdir()))
        self.assertFalse(any(item.name.startswith("004_") for item in package.iterdir()))
        self.assertEqual((self.videos / "a.mp4").read_bytes(), b"AAAA")
        self.assertEqual((self.videos / "unused.mp4").read_bytes(), b"UNUSED")

        rows = self._manifest(result)
        self.assertEqual(
            rows[0],
            ["序号", "镜号", "描述", "计划秒数", "片段输出名", "来源工具", "原始归档相对路径"],
        )
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[1][0], "001")
        self.assertEqual(rows[1][1], "002")
        self.assertEqual(rows[1][3], "5")
        self.assertEqual(rows[1][4], "001_EP01_002.mp4")
        self.assertTrue(rows[1][2].startswith("'="))
        self.assertEqual(rows[2][0], "002")
        self.assertEqual(rows[2][4], "002_EP01_001.WEBM")
        self.assertEqual(rows[3][4], "[缺片]")
        self.assertEqual(rows[4][4], "[缺片]")
        self.assertEqual(rows[2][5], "")
        self.assertEqual(rows[2][6], "05_镜头视频/b.WEBM")

        checklist = (package / canvas_delivery.CHECKLIST_FILENAME).read_text(encoding="utf-8")
        self.assertIn("[缺片]", checklist)
        self.assertIn("\\|", checklist)
        self.assertIn("001_EP01_002.mp4", checklist)

    def test_episode_scope_and_duplicate_export_are_isolated(self):
        ep1_shot = self._shot("001", 1)
        ep1_asset = self._asset("ep1.mp4", b"EP1")
        self._select(ep1_shot, ep1_asset)
        ep2_shot = self._shot("001", 1, episode="EP02")
        ep2_asset = self._asset("ep2.mp4", b"EP2")
        self._select(ep2_shot, ep2_asset)

        first = canvas_delivery.export_davinci(self.project, "EP01")
        second = canvas_delivery.export_davinci(self.project, "EP02")
        repeated = canvas_delivery.export_davinci(self.project, "EP01")

        first_dir = Path(first["output_path"])
        second_dir = Path(second["output_path"])
        repeated_dir = Path(repeated["output_path"])
        self.assertEqual(first["packaged_count"], 1)
        self.assertEqual(second["packaged_count"], 1)
        self.assertEqual(
            [item.name for item in first_dir.iterdir() if item.suffix == ".mp4"],
            ["001_EP01_001.mp4"],
        )
        self.assertEqual(
            [item.name for item in second_dir.iterdir() if item.suffix == ".mp4"],
            ["001_EP02_001.mp4"],
        )
        self.assertEqual((first_dir / "001_EP01_001.mp4").read_bytes(), b"EP1")
        self.assertEqual((second_dir / "001_EP02_001.mp4").read_bytes(), b"EP2")
        self.assertNotEqual(first["relative_path"], repeated["relative_path"])
        self.assertNotEqual(first["output_path"], repeated["output_path"])
        self.assertEqual((repeated_dir / "001_EP01_001.mp4").read_bytes(), b"EP1")
        self.assertEqual((self.videos / "ep1.mp4").read_bytes(), b"EP1")
        self.assertEqual((self.videos / "ep2.mp4").read_bytes(), b"EP2")

    def test_package_with_no_available_clips_still_lists_missing_rows(self):
        self._shot("001", 1, description="没有素材", duration=2)

        result = canvas_delivery.export_davinci(self.project, "EP01")

        self.assertEqual(result["packaged_count"], 0)
        self.assertEqual(result["missing_count"], 1)
        package = Path(result["output_path"])
        self.assertEqual(
            {item.name for item in package.iterdir()},
            {canvas_delivery.MANIFEST_FILENAME, canvas_delivery.CHECKLIST_FILENAME},
        )
        rows = self._manifest(result)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][0], "001")
        self.assertEqual(rows[1][4], "[缺片]")

    def test_copy_failure_removes_only_the_created_package(self):
        shot = self._shot("001", 1)
        asset = self._asset("source.mp4", b"ORIGINAL")
        self._select(shot, asset)

        with mock.patch(
            "canvas_delivery.shutil.copyfileobj", side_effect=OSError("boom")
        ):
            with self.assertRaises(canvas_delivery.DeliveryError):
                canvas_delivery.export_davinci(self.project, "EP01")

        self.assertEqual(list(self.delivery.iterdir()), [])
        self.assertEqual((self.videos / "source.mp4").read_bytes(), b"ORIGINAL")
        result = canvas_delivery.export_davinci(self.project, "EP01")
        self.assertEqual(result["packaged_count"], 1)

    def test_delivery_root_link_is_rejected(self):
        shot = self._shot("001", 1)
        asset = self._asset("source.mp4", b"ORIGINAL")
        self._select(shot, asset)
        outside = Path(self._tmp.name) / "outside"
        outside.mkdir()
        shutil.rmtree(self.delivery)
        try:
            os.symlink(outside, self.delivery, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("当前环境无法创建目录链接")

        with self.assertRaises(canvas_delivery.DeliveryError):
            canvas_delivery.export_davinci(self.project, "EP01")

        self.assertEqual(list(outside.iterdir()), [])

    def test_unsafe_relative_path_is_rejected_before_writing(self):
        listing = {
            "episode_id": "EP01",
            "shots": [
                {
                    "shot_id": "shot-1",
                    "title": "越界",
                    "shot_number": "001",
                    "order": 1,
                    "video_asset_id": "asset-1",
                    "video_relative_path": "../escape.mp4",
                    "available": True,
                    "missing": False,
                }
            ],
            "missing": [],
            "complete": True,
        }
        with mock.patch.object(
            canvas_shots, "export_edit_list", return_value=listing
        ):
            with self.assertRaises(canvas_delivery.DeliveryError):
                canvas_delivery.export_davinci(self.project, "EP01")
        self.assertEqual(list(self.delivery.iterdir()), [])

    def test_archive_metadata_supplies_source_tool_and_legacy_falls_back_empty(self):
        shot = self._shot("001", 1)
        asset = self._asset("legacy.webm", b"LEGACY")
        self._select(shot, asset)
        fake = types.ModuleType("canvas_archive")
        fake.get_archive_metadata = lambda project, asset_id: {
            "source_tool": "=TOOL",
            "original_relative_path": "05_镜头视频/archived.webm",
        }

        with mock.patch.dict(sys.modules, {"canvas_archive": fake}):
            result = canvas_delivery.export_davinci(self.project, "EP01")

        rows = self._manifest(result)
        self.assertEqual(rows[1][5], "'=TOOL")
        self.assertEqual(rows[1][6], "05_镜头视频/archived.webm")

        legacy = canvas_delivery.export_davinci(self.project, "EP01")
        legacy_rows = self._manifest(legacy)
        self.assertEqual(legacy_rows[1][5], "")
        self.assertEqual(legacy_rows[1][6], "05_镜头视频/legacy.webm")


if __name__ == "__main__":
    unittest.main()
