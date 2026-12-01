import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import canvas_project
import canvas_shots
import canvas_seams

DEMO = Path(__file__).resolve().parent.parent / "demo"
FFMPEG = shutil.which("ffmpeg")


class SeamTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        library = Path(self._tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "接缝测试")

    def tearDown(self):
        self._tmp.cleanup()

    def _copy_video(self, shot_name, filename, source):
        folder = self.project.root / "05_镜头视频" / shot_name
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / filename
        shutil.copyfile(source, target)
        return canvas_project.register_asset(
            self.project, target.relative_to(self.project.root).as_posix()
        )

    def _shot(self, title, order, video):
        shot = canvas_shots.create_shot(self.project, title, order=order, prompt=title)
        take = canvas_shots.attach_video(
            self.project, shot["id"], shot["takes"][0]["id"], video["id"],
            confirm_references=True,
        )
        canvas_shots.set_edit_take(self.project, shot["id"], take["id"])
        return shot

    def _second_choice(self, shot, video):
        forked = canvas_shots.fork_take(self.project, shot["id"])
        take = canvas_shots.attach_video(
            self.project, shot["id"], forked["id"], video["id"],
            confirm_references=True,
        )
        canvas_shots.set_edit_take(self.project, shot["id"], take["id"])
        return take


class SeamBindingTests(SeamTestBase):
    def test_adjacent_selected_takes_and_none_status(self):
        video_a = self._copy_video("A", "a.webm", DEMO / "shot-021.webm")
        video_b = self._copy_video("B", "b.webm", DEMO / "shot-022.webm")
        video_c = self._copy_video("C", "c.webm", DEMO / "shot-021.webm")
        shot_a = self._shot("A", 1, video_a)
        shot_b = self._shot("B", 2, video_b)
        shot_c = self._shot("C", 3, video_c)

        seam = canvas_seams.get_seam(self.project, shot_a["id"], shot_b["id"])
        self.assertEqual(seam["left_shot_id"], shot_a["id"])
        self.assertEqual(seam["right_shot_id"], shot_b["id"])
        self.assertEqual(seam["left_take_id"], shot_a["takes"][0]["id"])
        self.assertEqual(seam["right_take_id"], shot_b["takes"][0]["id"])
        self.assertEqual(seam["left_video_asset_id"], video_a["id"])
        self.assertEqual(seam["right_video_asset_id"], video_b["id"])
        self.assertEqual(seam["left_order"], 1)
        self.assertEqual(seam["right_order"], 2)
        self.assertEqual(seam["bridge_status"], "none")
        self.assertIsNone(seam["binding"])

        with self.assertRaises(canvas_seams.InvalidSeamError):
            canvas_seams.get_seam(self.project, shot_a["id"], shot_c["id"])
        with self.assertRaises(canvas_seams.InvalidSeamError):
            canvas_seams.get_seam(self.project, shot_b["id"], shot_a["id"])

    def test_bridge_survives_fork_and_stales_on_selection_change(self):
        video_a1 = self._copy_video("A", "a1.webm", DEMO / "shot-021.webm")
        video_a2 = self._copy_video("A", "a2.webm", DEMO / "shot-022.webm")
        video_b1 = self._copy_video("B", "b1.webm", DEMO / "shot-022.webm")
        video_b2 = self._copy_video("B", "b2.webm", DEMO / "shot-021.webm")
        shot_a = self._shot("A", 1, video_a1)
        shot_b = self._shot("B", 2, video_b1)
        take_a1 = shot_a["takes"][0]["id"]
        take_b1 = shot_b["takes"][0]["id"]

        recorded = canvas_seams.record_bridge(self.project, shot_a["id"], shot_b["id"])
        self.assertEqual(recorded["bridge_status"], "active")
        self.assertEqual(recorded["binding"]["left_take_id"], take_a1)
        self.assertEqual(recorded["binding"]["right_take_id"], take_b1)
        self.assertEqual(recorded["binding"]["left_video_asset_id"], video_a1["id"])
        self.assertEqual(recorded["binding"]["right_video_asset_id"], video_b1["id"])

        canvas_shots.fork_take(self.project, shot_a["id"])
        after_fork = canvas_seams.get_seam(self.project, shot_a["id"], shot_b["id"])
        self.assertEqual(after_fork["bridge_status"], "active")
        self.assertEqual(after_fork["binding"]["left_take_id"], take_a1)

        take_a2 = self._second_choice(shot_a, video_a2)
        stale_left = canvas_seams.get_seam(self.project, shot_a["id"], shot_b["id"])
        self.assertEqual(stale_left["bridge_status"], "stale")
        self.assertEqual(stale_left["binding"]["left_take_id"], take_a1)
        self.assertEqual(stale_left["left_take_id"], take_a2["id"])

        refreshed = canvas_seams.record_bridge(self.project, shot_a["id"], shot_b["id"])
        self.assertEqual(refreshed["bridge_status"], "active")
        self.assertEqual(refreshed["binding"]["left_take_id"], take_a2["id"])

        take_b2 = self._second_choice(shot_b, video_b2)
        stale_right = canvas_seams.get_seam(self.project, shot_a["id"], shot_b["id"])
        self.assertEqual(stale_right["bridge_status"], "stale")
        self.assertEqual(stale_right["binding"]["right_take_id"], take_b1)
        self.assertEqual(stale_right["right_take_id"], take_b2["id"])

    def test_bridge_requires_a_selected_video_for_both_sides(self):
        video = self._copy_video("A", "a.webm", DEMO / "shot-021.webm")
        shot_a = self._shot("A", 1, video)
        shot_b = canvas_shots.create_shot(self.project, "B", order=2)
        with self.assertRaises(canvas_seams.SeamSelectionError):
            canvas_seams.record_bridge(self.project, shot_a["id"], shot_b["id"])


class SeamExtractionTests(SeamTestBase):
    def _require_ffmpeg(self):
        if FFMPEG is None:
            self.skipTest("本地 ffmpeg 不可用")

    def _synthetic_video(self):
        self._require_ffmpeg()
        folder = self.project.root / "05_镜头视频" / "synthetic"
        folder.mkdir(parents=True)
        target = folder / "red-blue.mp4"
        command = [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=red:s=32x32:d=0.3:r=10",
            "-f", "lavfi", "-i", "color=c=blue:s=32x32:d=0.3:r=10",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0",
            "-c:v", "mpeg4", "-pix_fmt", "yuv420p", str(target),
        ]
        completed = subprocess.run(command, capture_output=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return canvas_project.register_asset(
            self.project, target.relative_to(self.project.root).as_posix()
        )

    def _first_pixel(self, png):
        command = [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(png),
            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ]
        completed = subprocess.run(command, capture_output=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertGreaterEqual(len(completed.stdout), 3)
        return tuple(completed.stdout[:3])

    def _assert_contained_png(self, path):
        resolved = Path(path).resolve(strict=True)
        canvas_root = (self.project.root / ".canvas").resolve(strict=True)
        self.assertTrue(resolved.is_relative_to(canvas_root))
        self.assertEqual(resolved.suffix, ".png")
        self.assertEqual(resolved.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        return resolved

    def test_extract_first_and_last_frames_from_video(self):
        video = self._synthetic_video()
        left = canvas_seams.extract_boundary(self.project, video["id"], "left")
        right = canvas_seams.extract_boundary(self.project, video["id"], "right")

        left_path = self._assert_contained_png(left["path"])
        right_path = self._assert_contained_png(right["path"])
        self.assertNotEqual(left_path, right_path)
        self.assertEqual(left["frame"], "first")
        self.assertEqual(right["frame"], "last")
        self.assertFalse(left["cached"])

        red = self._first_pixel(left_path)
        blue = self._first_pixel(right_path)
        self.assertGreater(red[0], 150)
        self.assertLess(red[1], 100)
        self.assertLess(red[2], 100)
        self.assertGreater(blue[2], 150)
        self.assertLess(blue[0], 100)
        self.assertLess(blue[1], 100)

        demo_png = (DEMO / "target.png").read_bytes()
        self.assertNotEqual(left_path.read_bytes(), demo_png)
        self.assertNotEqual(right_path.read_bytes(), demo_png)

        cached = canvas_seams.extract_boundary(self.project, video["id"], "left")
        self.assertTrue(cached["cached"])
        self.assertEqual(Path(cached["path"]), left_path)

    def test_extract_boundary_uses_demo_video_bytes(self):
        self._require_ffmpeg()
        video = self._copy_video("demo", "shot-021.webm", DEMO / "shot-021.webm")
        frames = {}
        for side in ("left", "right"):
            result = canvas_seams.extract_boundary(self.project, video["id"], side)
            path = self._assert_contained_png(result["path"])
            self.assertGreater(path.stat().st_size, 0)
            frames[side] = path.read_bytes()
            self.assertNotEqual(path.read_bytes(), (DEMO / "target.png").read_bytes())
        self.assertNotEqual(frames["left"], frames["right"])

    def test_extract_boundary_reports_unavailable_video_and_ffmpeg(self):
        video = self._copy_video("A", "a.webm", DEMO / "shot-021.webm")
        canvas_project.resolve_asset(self.project, video["id"]).unlink()
        with self.assertRaises(canvas_seams.SeamVideoUnavailableError):
            canvas_seams.extract_boundary(self.project, video["id"], "left")
        with self.assertRaises(canvas_seams.SeamVideoUnavailableError):
            canvas_seams.extract_boundary(self.project, "missing-asset", "left")

        self._require_ffmpeg()
        available = self._copy_video("B", "b.webm", DEMO / "shot-022.webm")
        with mock.patch("canvas_seams.shutil.which", return_value=None):
            with self.assertRaises(canvas_seams.SeamFFmpegUnavailableError) as caught:
                canvas_seams.extract_boundary(self.project, available["id"], "left")
        self.assertIn("ffmpeg", str(caught.exception).lower())

    def test_extract_boundary_rejects_bad_side(self):
        video = self._copy_video("A", "a.webm", DEMO / "shot-021.webm")
        for side in ("first", "", None):
            with self.assertRaises(canvas_seams.InvalidSeamError):
                canvas_seams.extract_boundary(self.project, video["id"], side)


if __name__ == "__main__":
    unittest.main()
