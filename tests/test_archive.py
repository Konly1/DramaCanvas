import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import canvas_archive
import canvas_project
import canvas_shots


class ArchiveStorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        library = Path(self._tmp.name) / "library"
        library.mkdir()
        self.project = canvas_project.new_project(library, "归档测试")
        self.shot = canvas_shots.create_shot(self.project, "归档镜头", episode="EP01")
        with contextlib.closing(sqlite3.connect(str(self.project.index_path))) as conn:
            row = conn.execute(
                "SELECT episode_id, shot_number FROM shots WHERE id = ?",
                (self.shot["id"],),
            ).fetchone()
        self.episode, self.shot_number = row
        self.image_dir = (
            self.project.root / "02_镜头图片" / self.episode / self.shot_number
        )
        self.video_dir = (
            self.project.root / "05_镜头视频" / self.episode / self.shot_number
        )

    def tearDown(self):
        self._tmp.cleanup()

    def _upload(self, name, data=b"media", kind="image", source_tool="tester"):
        stream = io.BytesIO(data)
        return canvas_archive.archive_upload(
            self.project,
            self.shot["id"],
            self.episode,
            name,
            kind,
            source_tool,
            stream,
            len(data),
        )

    def _pending(self, *parts):
        path = self.project.root / canvas_project.PENDING_DIR_NAME
        for part in parts[:-1]:
            path = path / part
            path.mkdir(exist_ok=True)
        path = path / parts[-1]
        path.write_bytes(b"from-inbox")
        return path

    def test_metadata_is_empty_before_migration(self):
        self.assertEqual(canvas_archive.list_archive(self.project, self.shot["id"], self.episode), [])
        self.assertEqual(canvas_archive.get_archive_metadata(self.project, "missing"), {})

    def test_upload_uses_canonical_path_and_collision_suffixes(self):
        first = self._upload("../../剧照.png", b"one")
        self.assertEqual(first["relative_path"], "02_镜头图片/{}/{}/剧照.png".format(self.episode, self.shot_number))
        self.assertEqual((self.image_dir / "剧照.png").read_bytes(), b"one")

        second = self._upload("剧照.png", b"two")
        third = self._upload("剧照.png", b"three")
        self.assertEqual(second["relative_path"], "02_镜头图片/{}/{}/剧照_v2.png".format(self.episode, self.shot_number))
        self.assertEqual(third["relative_path"], "02_镜头图片/{}/{}/剧照_v3.png".format(self.episode, self.shot_number))
        self.assertEqual((self.image_dir / "剧照_v2.png").read_bytes(), b"two")
        self.assertEqual((self.image_dir / "剧照_v3.png").read_bytes(), b"three")

        listed = canvas_archive.list_archive(self.project, self.shot["id"], self.episode)
        self.assertEqual(len(listed), 3)
        self.assertEqual(
            set(listed[0]),
            {"asset_id", "relative_path", "asset_type", "source_tool", "original_filename"},
        )
        self.assertEqual({item["asset_type"] for item in listed}, {"image"})
        self.assertEqual({item["source_tool"] for item in listed}, {"tester"})

    def test_metadata_is_recorded_for_uploaded_asset(self):
        result = self._upload("clip.MP4", b"video", kind="video", source_tool="uploader")
        metadata = canvas_archive.get_archive_metadata(self.project, result["asset_id"])
        self.assertEqual(metadata["asset_id"], result["asset_id"])
        self.assertEqual(metadata["shot_id"], self.shot["id"])
        self.assertEqual(metadata["episode"], self.episode)
        self.assertEqual(metadata["source_tool"], "uploader")
        self.assertEqual(metadata["original_filename"], "clip.MP4")
        self.assertEqual(metadata["relative_path"], "05_镜头视频/{}/{}/clip.MP4".format(self.episode, self.shot_number))
        self.assertTrue((self.video_dir / "clip.MP4").is_file())

    def test_upload_rejects_oversized_stream_without_file(self):
        stream = io.BytesIO(b"")
        with self.assertRaises(canvas_project.CanvasError):
            canvas_archive.archive_upload(
                self.project,
                self.shot["id"],
                self.episode,
                "huge.png",
                "image",
                "tester",
                stream,
                canvas_archive.MAX_ARCHIVE_BYTES + 1,
            )
        self.assertFalse((self.image_dir / "huge.png").exists())

    def test_upload_size_mismatch_removes_created_file(self):
        with self.assertRaises(canvas_project.CanvasError):
            canvas_archive.archive_upload(
                self.project,
                self.shot["id"],
                self.episode,
                "short.png",
                "image",
                "tester",
                io.BytesIO(b"abc"),
                10,
            )
        self.assertFalse(any(self.image_dir.glob("short*.png")))

    def test_upload_rollback_removes_created_file_and_metadata(self):
        kept = self._upload("kept.png", b"keep")
        with contextlib.closing(sqlite3.connect(str(self.project.index_path))) as conn:
            conn.execute(
                "CREATE TRIGGER fail_archive_metadata BEFORE INSERT ON archive_metadata "
                "BEGIN SELECT RAISE(ABORT, 'boom'); END"
            )
        with self.assertRaises(canvas_project.CanvasError):
            self._upload("rolled-back.png", b"rollback")
        self.assertFalse((self.image_dir / "rolled-back.png").exists())
        listed = canvas_archive.list_archive(self.project, self.shot["id"], self.episode)
        self.assertEqual([item["asset_id"] for item in listed], [kept["asset_id"]])

    def test_upload_rejects_wrong_episode_and_directory_escape(self):
        with self.assertRaises(canvas_project.CanvasError):
            canvas_archive.archive_upload(
                self.project,
                self.shot["id"],
                "EP99",
                "wrong.png",
                "image",
                "tester",
                io.BytesIO(b"x"),
                1,
            )
        with self.assertRaises(canvas_project.CanvasError):
            canvas_archive.archive_upload(
                self.project,
                self.shot["id"],
                "..",
                "escape.png",
                "image",
                "tester",
                io.BytesIO(b"x"),
                1,
            )

    def test_inbox_moves_source_only_after_commit(self):
        source = self._pending("nested", "素材 01.png")
        result = canvas_archive.archive_inbox(
            self.project,
            self.shot["id"],
            self.episode,
            source.relative_to(self.project.root).as_posix(),
            "image",
            "inbox",
        )
        self.assertFalse(source.exists())
        self.assertTrue(result["source_removed"])
        destination = self.project.root / result["relative_path"]
        self.assertEqual(destination.read_bytes(), b"from-inbox")
        metadata = canvas_archive.get_archive_metadata(self.project, result["asset_id"])
        self.assertEqual(metadata["original_filename"], "素材 01.png")
        self.assertEqual(metadata["source_tool"], "inbox")

    def test_inbox_refuses_registered_source(self):
        source = self._pending("registered.png")
        canvas_project.register_asset(
            self.project, source.relative_to(self.project.root).as_posix()
        )
        with self.assertRaises(canvas_project.CanvasError):
            canvas_archive.archive_inbox(
                self.project,
                self.shot["id"],
                self.episode,
                source.relative_to(self.project.root).as_posix(),
                "image",
                "inbox",
            )
        self.assertTrue(source.exists())
        self.assertEqual(canvas_archive.list_archive(self.project, self.shot["id"], self.episode), [])

    def test_inbox_rejects_outside_pending_directory(self):
        outside = self.project.root / "01_共享素材" / "outside.png"
        outside.write_bytes(b"outside")
        with self.assertRaises(canvas_project.CanvasError):
            canvas_archive.archive_inbox(
                self.project,
                self.shot["id"],
                self.episode,
                outside.relative_to(self.project.root).as_posix(),
                "image",
                "inbox",
            )
        self.assertTrue(outside.exists())

    def test_inbox_keeps_source_modified_during_commit(self):
        source = self._pending("changed.png")
        original_insert = canvas_archive._insert_archive

        def mutate_then_insert(*args, **kwargs):
            source.write_bytes(b"newer-source")
            return original_insert(*args, **kwargs)

        with mock.patch.object(
            canvas_archive, "_insert_archive", side_effect=mutate_then_insert
        ):
            result = canvas_archive.archive_inbox(
                self.project,
                self.shot["id"],
                self.episode,
                source.relative_to(self.project.root).as_posix(),
                "image",
                "inbox",
            )
        self.assertTrue(source.exists())
        self.assertEqual(source.read_bytes(), b"newer-source")
        self.assertFalse(result["source_removed"])
        self.assertIn("warning", result)
        destination = self.project.root / result["relative_path"]
        self.assertEqual(destination.read_bytes(), b"from-inbox")

    def test_inbox_db_failure_retains_source_and_removes_destination(self):
        source = self._pending("db-fail.png")
        with canvas_project._open_db(self.project) as conn:
            canvas_shots._ensure_tables(conn)
            canvas_archive._ensure_metadata_table(conn)
            conn.execute(
                "CREATE TRIGGER fail_inbox_metadata BEFORE INSERT ON archive_metadata "
                "BEGIN SELECT RAISE(ABORT, 'boom'); END"
            )
            conn.commit()
        with self.assertRaises(canvas_project.CanvasError):
            canvas_archive.archive_inbox(
                self.project,
                self.shot["id"],
                self.episode,
                source.relative_to(self.project.root).as_posix(),
                "image",
                "inbox",
            )
        self.assertTrue(source.exists())
        self.assertEqual(source.read_bytes(), b"from-inbox")
        self.assertFalse(any(self.image_dir.glob("db-fail*")))
        self.assertEqual(
            canvas_archive.list_archive(self.project, self.shot["id"], self.episode),
            [],
        )

    def test_inbox_warns_when_source_removal_fails(self):
        source = self._pending("locked.png")
        real_unlink = os.unlink

        def flaky_unlink(path, *args, **kwargs):
            if Path(path) == source:
                raise OSError("locked")
            return real_unlink(path, *args, **kwargs)

        with mock.patch.object(canvas_archive.os, "unlink", side_effect=flaky_unlink):
            result = canvas_archive.archive_inbox(
                self.project,
                self.shot["id"],
                self.episode,
                source.relative_to(self.project.root).as_posix(),
                "image",
                "inbox",
            )
        self.assertTrue(source.exists())
        self.assertFalse(result["source_removed"])
        self.assertIn("warning", result)
        self.assertTrue((self.project.root / result["relative_path"]).is_file())


if __name__ == "__main__":
    unittest.main()
