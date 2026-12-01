import contextlib
import hashlib
import os
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

import canvas_project

TEMPLATE_DIRS = {
    "01_共享素材",
    "02_镜头图片",
    "03_待归类",
    "04_交付",
    "05_镜头视频",
    "06_制作说明",
    ".canvas",
}
GUIDE_NAME = "00_项目说明.md"


def snapshot(root, skip_canvas=False):
    root = Path(root)
    entries = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        rel_dir = Path(dirpath).relative_to(root)
        if skip_canvas and rel_dir.parts and rel_dir.parts[0] == canvas_project.INDEX_DIR_NAME:
            dirnames[:] = []
            continue
        if skip_canvas and not rel_dir.parts:
            dirnames[:] = [name for name in dirnames if name != canvas_project.INDEX_DIR_NAME]
        for name in dirnames:
            entries[(rel_dir / name).as_posix()] = ("dir", "")
        for name in filenames:
            path = Path(dirpath) / name
            entries[(rel_dir / name).as_posix()] = (
                "file",
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
    return entries


def make_dir_link(target, link):
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if os.name == "nt":
        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=False,
        )
        return completed.returncode == 0 and os.path.lexists(link)
    return False


class ProjectCreationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.library = self.tmp / "library"
        self.library.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_new_project_scaffolds_standard_template_and_guide(self):
        project = canvas_project.new_project(self.library, "猫笼广告")

        self.assertTrue(project.root.is_dir())
        self.assertEqual(project.root.parent, self.library.resolve())
        self.assertEqual(set(os.listdir(project.root)), TEMPLATE_DIRS | {GUIDE_NAME})
        for name in TEMPLATE_DIRS:
            self.assertTrue((project.root / name).is_dir(), name)

        guide_path = project.root / GUIDE_NAME
        guide = guide_path.read_text(encoding="utf-8")
        self.assertIn("猫笼广告", guide)
        self.assertIn("## 项目规则", guide)
        self.assertIn("## 项目专属说明", guide)
        self.assertIn("02_镜头图片", guide)

        index_path = project.root / canvas_project.INDEX_DIR_NAME / "index.sqlite3"
        self.assertTrue(index_path.is_file())
        with contextlib.closing(sqlite3.connect(index_path)) as conn:
            self.assertEqual(
                conn.execute("PRAGMA user_version").fetchone()[0],
                canvas_project.SCHEMA_VERSION,
            )
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        self.assertIn("assets", tables)
        self.assertIn("meta", tables)
        self.assertEqual([path.name for path in self.library.iterdir()], ["猫笼广告"])

    def test_new_projects_have_independent_guides_and_roots(self):
        first = canvas_project.new_project(self.library, "项目一")
        first.guide_path.write_text(
            first.guide_path.read_text(encoding="utf-8") + "\n项目一专属备注\n",
            encoding="utf-8",
        )
        second = canvas_project.new_project(self.library, "项目二")

        first_text = first.guide_path.read_text(encoding="utf-8")
        second_text = second.guide_path.read_text(encoding="utf-8")
        self.assertNotEqual(first.root, second.root)
        self.assertNotEqual(first_text, second_text)
        self.assertIn("项目一专属备注", first_text)
        self.assertNotIn("项目一专属备注", second_text)
        self.assertNotIn("项目一", second_text)
        self.assertIn("项目二", second_text)
        self.assertEqual({path.name for path in self.library.iterdir()}, {"项目一", "项目二"})

    def test_new_project_rejects_unsafe_and_multi_component_names(self):
        names = [
            "",
            "   ",
            ".",
            "..",
            "a/b",
            "a\\b",
            "C:\\temp",
            "C:",
            "CON",
            "con.txt",
            "PRN",
            "AUX",
            "NUL",
            "COM1",
            "lpt9.txt",
            "name.",
            "name ",
            "bad?name",
            "bad|name",
            'bad"name',
            "bad<name>",
            "bad:name",
            "bad*name",
            "x" * 256,
        ]
        before = snapshot(self.library)
        for name in names:
            with self.subTest(name=name):
                with self.assertRaises(canvas_project.InvalidProjectNameError):
                    canvas_project.new_project(self.library, name)
        self.assertEqual(snapshot(self.library), before)

    def test_new_project_rejects_missing_or_file_library_parent(self):
        missing = self.tmp / "absent-library"
        with self.assertRaises(canvas_project.LibraryUnavailableError):
            canvas_project.new_project(missing, "项目")
        self.assertFalse(missing.exists())

        parent_file = self.tmp / "parent-file"
        parent_file.write_bytes(b"not-a-directory")
        with self.assertRaises(canvas_project.LibraryUnavailableError):
            canvas_project.new_project(parent_file, "项目")
        self.assertEqual(parent_file.read_bytes(), b"not-a-directory")

    def test_new_project_rejects_duplicate_without_changes(self):
        canvas_project.new_project(self.library, "重复项目")
        before = snapshot(self.library)
        with self.assertRaises(canvas_project.ProjectExistsError):
            canvas_project.new_project(self.library, "重复项目")
        self.assertEqual(snapshot(self.library), before)

    def test_open_existing_preserves_visible_tree_and_initializes_index(self):
        root = self.tmp / "legacy"
        root.mkdir()
        custom_guide = "# 旧项目\n自定义内容\n"
        (root / GUIDE_NAME).write_text(custom_guide, encoding="utf-8")
        (root / "03_待归类").mkdir()
        (root / "03_待归类" / "旧素材.mp4").write_bytes(b"old-video")
        (root / "我的资料").mkdir()
        (root / "我的资料" / "备注.txt").write_text("自定义", encoding="utf-8")

        before = snapshot(root)
        project = canvas_project.open_project(root)

        self.assertEqual(project.root, root.resolve())
        self.assertTrue(project.index_path.is_file())
        self.assertEqual(snapshot(root, skip_canvas=True), before)
        self.assertEqual((root / GUIDE_NAME).read_text(encoding="utf-8"), custom_guide)
        self.assertFalse((root / "01_共享素材").exists())

        reopened = canvas_project.open_project(root)
        self.assertEqual(reopened.root, project.root)
        self.assertEqual(snapshot(root, skip_canvas=True), before)

    def test_open_empty_legacy_dir_only_creates_index(self):
        root = self.tmp / "empty-legacy"
        root.mkdir()
        project = canvas_project.open_project(root)

        self.assertEqual(snapshot(root, skip_canvas=True), {})
        self.assertEqual(sorted(os.listdir(project.index_dir)), ["index.sqlite3"])
        self.assertEqual(canvas_project.list_inbox(project), [])

        missing = self.tmp / "no-such-project"
        with self.assertRaises(canvas_project.ProjectNotFoundError):
            canvas_project.open_project(missing)
        self.assertFalse(missing.exists())

        root_file = self.tmp / "root-file"
        root_file.write_bytes(b"x")
        with self.assertRaises(canvas_project.ProjectNotFoundError):
            canvas_project.open_project(root_file)

    def test_redirected_index_dir_is_rejected_and_target_stays_unchanged(self):
        root = self.tmp / "重定向索引"
        root.mkdir()
        target = self.tmp / "索引目标"
        target.mkdir()
        (target / "保留.txt").write_bytes(b"keep")
        link = root / canvas_project.INDEX_DIR_NAME
        if not make_dir_link(target, link):
            self.skipTest("cannot create a directory link in this environment")

        before = snapshot(target)
        with self.assertRaises(canvas_project.CanvasError):
            canvas_project.open_project(root)
        self.assertEqual(snapshot(target), before)

    def test_register_asset_round_trips_unicode_relative_paths(self):
        project = canvas_project.new_project(self.library, "媒体项目")
        image_dir = project.root / "02_镜头图片" / "shot-021_开场"
        image_dir.mkdir(parents=True)
        image_path = image_dir / "第一帧.PNG"
        image_path.write_bytes(b"png-bytes")
        video_dir = project.root / "05_镜头视频" / "shot-022_收尾"
        video_dir.mkdir()
        video_path = video_dir / "片尾.WebM"
        video_path.write_bytes(b"webm-bytes")

        visible_before = snapshot(project.root, skip_canvas=True)
        relative = "02_镜头图片/shot-021_开场/第一帧.PNG"
        record = canvas_project.register_asset(project, relative)

        self.assertEqual(len(record["id"]), 32)
        int(record["id"], 16)
        self.assertEqual(record["relative_path"], relative)
        self.assertEqual(record["asset_type"], "image")
        self.assertTrue(record["available"])
        self.assertEqual(canvas_project.resolve_asset(project, record["id"]), image_path.resolve())

        same = canvas_project.register_asset(project, relative.replace("/", "\\"))
        self.assertEqual(same["id"], record["id"])
        same_via_root = canvas_project.register_asset(project.root, relative)
        self.assertEqual(same_via_root["id"], record["id"])

        video_record = canvas_project.register_asset(
            project, "05_镜头视频/shot-022_收尾/片尾.WebM"
        )
        self.assertEqual(video_record["asset_type"], "video")
        self.assertEqual(
            canvas_project.resolve_asset(project, video_record["id"]),
            video_path.resolve(),
        )

        self.assertEqual(snapshot(project.root, skip_canvas=True), visible_before)
        with contextlib.closing(sqlite3.connect(project.index_path)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        self.assertEqual(count, 2)

    def test_register_asset_rejects_unsupported_and_unresolved_paths(self):
        project = canvas_project.new_project(self.library, "校验项目")
        pending = project.root / "03_待归类"
        (pending / "说明.txt").write_text("x", encoding="utf-8")
        (pending / "图标.svg").write_text("<svg/>", encoding="utf-8")

        with self.assertRaises(canvas_project.UnsupportedAssetTypeError):
            canvas_project.register_asset(project, "03_待归类/说明.txt")
        with self.assertRaises(canvas_project.UnsupportedAssetTypeError):
            canvas_project.register_asset(project, "03_待归类/图标.svg")
        with self.assertRaises(canvas_project.InvalidAssetPathError):
            canvas_project.register_asset(project, "03_待归类/不存在.png")
        with self.assertRaises(canvas_project.InvalidAssetPathError):
            canvas_project.register_asset(project, "03_待归类")
        for bad in ["", "   ", ".", "..", "03_待归类/../说明.txt", "../说明.txt"]:
            with self.subTest(path=bad):
                with self.assertRaises(canvas_project.InvalidAssetPathError):
                    canvas_project.register_asset(project, bad)
        with self.assertRaises(canvas_project.AssetNotFoundError):
            canvas_project.resolve_asset(project, "0" * 32)

        with contextlib.closing(sqlite3.connect(project.index_path)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        self.assertEqual(count, 0)

    def test_register_asset_rejects_paths_outside_project(self):
        project = canvas_project.new_project(self.library, "边界项目")
        other = self.library / "其他项目"
        other.mkdir()
        sibling_file = other / "图.png"
        sibling_file.write_bytes(b"sibling")
        outside_file = self.tmp / "外部.png"
        outside_file.write_bytes(b"outside")

        for bad in [
            str(sibling_file),
            str(outside_file),
            "../其他项目/图.png",
            "03_待归类/../../外部.png",
        ]:
            with self.subTest(path=bad):
                with self.assertRaises(canvas_project.InvalidAssetPathError):
                    canvas_project.register_asset(project, bad)

        with contextlib.closing(sqlite3.connect(project.index_path)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        self.assertEqual(count, 0)

    def test_resolve_asset_reports_missing_without_substitution(self):
        project = canvas_project.new_project(self.library, "移动项目")
        original = project.root / "03_待归类" / "待定.mp4"
        original.write_bytes(b"video")
        record = canvas_project.register_asset(project, "03_待归类/待定.mp4")

        moved = project.root / "04_交付" / "待定.mp4"
        original.rename(moved)
        with self.assertRaises(canvas_project.AssetMissingError):
            canvas_project.resolve_asset(project, record["id"])

        (project.root / "05_镜头视频" / "待定.mp4").write_bytes(b"other-video")
        with self.assertRaises(canvas_project.AssetMissingError):
            canvas_project.resolve_asset(project, record["id"])

        reopened = canvas_project.open_project(project.root)
        with self.assertRaises(canvas_project.AssetMissingError):
            canvas_project.resolve_asset(reopened, record["id"])

        with contextlib.closing(sqlite3.connect(project.index_path)) as conn:
            count = conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
        self.assertEqual(count, 1)

    def test_list_inbox_lists_supported_pending_files_without_moving(self):
        project = canvas_project.new_project(self.library, "收集项目")
        pending = project.root / "03_待归类"
        contents = {
            "候选A.mp4": b"a",
            "子目录/候选B.WEBM": b"b",
            "图片.png": b"c",
            "备注.txt": b"d",
            "脚本.svg": b"e",
        }
        for relative, data in contents.items():
            path = pending / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (pending / "空目录").mkdir()

        visible_before = snapshot(project.root, skip_canvas=True)
        items = canvas_project.list_inbox(project)
        paths = {item["relative_path"] for item in items}
        expected = {
            "03_待归类/候选A.mp4",
            "03_待归类/子目录/候选B.WEBM",
            "03_待归类/图片.png",
        }
        self.assertEqual(paths, expected)
        for item in items:
            self.assertIsNone(item["asset_id"])
            self.assertTrue(item["available"])
            self.assertIn(item["asset_type"], {"image", "video"})
            self.assertTrue((project.root / item["relative_path"]).is_file())
        self.assertEqual(
            {item["relative_path"]: item["asset_type"] for item in items},
            {
                "03_待归类/候选A.mp4": "video",
                "03_待归类/子目录/候选B.WEBM": "video",
                "03_待归类/图片.png": "image",
            },
        )

        record = canvas_project.register_asset(project, "03_待归类/候选A.mp4")
        items_after = canvas_project.list_inbox(project)
        by_path = {item["relative_path"]: item for item in items_after}
        self.assertEqual(by_path["03_待归类/候选A.mp4"]["asset_id"], record["id"])
        self.assertIsNone(by_path["03_待归类/图片.png"]["asset_id"])

        filtered = canvas_project.list_inbox(project, {record["id"]})
        filtered_paths = {item["relative_path"] for item in filtered}
        self.assertEqual(filtered_paths, expected - {"03_待归类/候选A.mp4"})

        self.assertEqual(snapshot(project.root, skip_canvas=True), visible_before)

    def test_junction_escape_is_rejected_and_not_listed(self):
        project = canvas_project.new_project(self.library, "链接项目")
        outside = self.tmp / "外部目录"
        outside.mkdir()
        outside_file = outside / "逃逸.png"
        outside_file.write_bytes(b"outside")
        link = project.root / "03_待归类" / "外部"
        if not make_dir_link(outside, link):
            self.skipTest("cannot create a directory link in this environment")

        with self.assertRaises(canvas_project.InvalidAssetPathError):
            canvas_project.register_asset(project, "03_待归类/外部/逃逸.png")

        items = canvas_project.list_inbox(project)
        self.assertFalse(
            any(item["relative_path"].startswith("03_待归类/外部/") for item in items)
        )
        self.assertTrue(outside_file.is_file())

    def test_internal_directory_link_canonicalizes(self):
        project = canvas_project.new_project(self.library, "别名项目")
        real_dir = project.root / "02_镜头图片" / "镜头001_开场"
        real_dir.mkdir(parents=True)
        real_file = real_dir / "首帧.png"
        real_file.write_bytes(b"png")
        link = project.root / "02_镜头图片" / "别名"
        if not make_dir_link(real_dir, link):
            self.skipTest("cannot create a directory link in this environment")

        record = canvas_project.register_asset(project, "02_镜头图片/别名/首帧.png")
        self.assertEqual(record["relative_path"], "02_镜头图片/镜头001_开场/首帧.png")
        self.assertEqual(canvas_project.resolve_asset(project, record["id"]), real_file.resolve())

    def test_symlinked_file_escape_is_rejected(self):
        project = canvas_project.new_project(self.library, "符号链接项目")
        outside_file = self.tmp / "外部图片.png"
        outside_file.write_bytes(b"outside")
        link = project.root / "03_待归类" / "别名.png"
        try:
            os.symlink(outside_file, link)
        except (OSError, NotImplementedError):
            self.skipTest("cannot create a file symlink in this environment")

        with self.assertRaises(canvas_project.InvalidAssetPathError):
            canvas_project.register_asset(project, "03_待归类/别名.png")
        items = canvas_project.list_inbox(project)
        self.assertFalse(any(item["relative_path"].endswith("别名.png") for item in items))


if __name__ == "__main__":
    unittest.main()
