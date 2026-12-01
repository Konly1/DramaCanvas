import contextlib
import http.client
import io
import os
import socket
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import app
import launch_app


def run_main(argv):
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = launch_app.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class ParserTests(unittest.TestCase):
    def test_library_is_required(self):
        with self.assertRaises(SystemExit) as raised:
            launch_app.build_parser().parse_args(["--demo"])
        self.assertEqual(raised.exception.code, 2)

    def test_exactly_one_startup_mode_is_required(self):
        parser = launch_app.build_parser()
        for argv in (
            ["--library", r"C:\library"],
            ["--library", r"C:\library", "--open", r"C:\project", "--new", "x"],
            ["--library", r"C:\library", "--demo", "--new", "x"],
        ):
            with self.subTest(argv=argv):
                with self.assertRaises(SystemExit) as raised:
                    parser.parse_args(argv)
                self.assertEqual(raised.exception.code, 2)

    def test_help_documents_example_and_options(self):
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            with self.assertRaises(SystemExit) as raised:
                launch_app.main(["--help"])
        self.assertEqual(raised.exception.code, 0)
        text = stdout.getvalue()
        self.assertIn("--library", text)
        self.assertIn("--open", text)
        self.assertIn("--new", text)
        self.assertIn("--demo", text)
        self.assertIn("--port", text)
        self.assertIn("launch_app.py --library", text)


class BrowserSelectionTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "ProgramFiles(x86)": r"C:\Program Files (x86)",
            "ProgramFiles": r"C:\Program Files",
            "LOCALAPPDATA": r"C:\Users\tester\AppData\Local",
        }
        self.edge = os.path.join(
            self.env["ProgramFiles(x86)"], "Microsoft", "Edge", "Application",
            "msedge.exe")
        self.chrome = os.path.join(
            self.env["ProgramFiles"], "Google", "Chrome", "Application",
            "chrome.exe")

    def find(self, existing, path_result=None):
        existing = {os.path.normcase(item) for item in existing}

        def isfile(path):
            return os.path.normcase(path) in existing

        def which(name):
            return path_result if path_result and name.startswith("msedge") else None

        return launch_app.find_browser(
            environ=self.env, isfile=isfile, which=which,
            app_paths=lambda name: None)

    def test_edge_is_preferred_over_chrome(self):
        found = self.find([self.edge, self.chrome])
        self.assertEqual(os.path.normcase(found), os.path.normcase(self.edge))

    def test_chrome_is_used_when_edge_is_absent(self):
        found = self.find([self.chrome])
        self.assertEqual(os.path.normcase(found), os.path.normcase(self.chrome))

    def test_path_is_used_only_when_install_paths_are_absent(self):
        found = self.find([], path_result=r"C:\tools\msedge.exe")
        self.assertEqual(found, r"C:\tools\msedge.exe")

    def test_missing_browser_returns_none(self):
        self.assertIsNone(self.find([]))


class SafetyTests(unittest.TestCase):
    def test_default_formal_library_is_rejected_without_inspection(self):
        with mock.patch("os.stat", side_effect=AssertionError("path inspected")), \
                mock.patch("os.lstat", side_effect=AssertionError("path inspected")):
            code, _stdout, stderr = run_main(
                ["--library", str(app.DEFAULT_LIBRARY), "--new", "项目"])
        self.assertEqual(code, 2)
        self.assertIn("默认", stderr)

    def test_library_inside_default_formal_library_is_rejected(self):
        nested = app.DEFAULT_LIBRARY / "nested"
        code, _stdout, stderr = run_main(
            ["--library", str(nested), "--new", "项目"])
        self.assertEqual(code, 2)
        self.assertIn("重叠", stderr)

    def test_open_project_equal_to_library_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "library"
            library.mkdir()
            code, _stdout, stderr = run_main(
                ["--library", str(library), "--open", str(library)])
        self.assertEqual(code, 2)
        self.assertIn("重叠", stderr)

    def test_open_project_containing_library_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            library = project / "library"
            library.mkdir(parents=True)
            code, _stdout, stderr = run_main(
                ["--library", str(library), "--open", str(project)])
        self.assertEqual(code, 2)
        self.assertIn("重叠", stderr)

    def test_demo_project_containing_library_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "library"
            library.mkdir()
            code, _stdout, stderr = run_main(
                ["--library", str(library), "--demo", tmp])
        self.assertEqual(code, 2)
        self.assertIn("重叠", stderr)

    def test_relative_default_library_allows_separate_demo_library(self):
        self.assertFalse(app.DEFAULT_LIBRARY.is_absolute())
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "demo-library"
            launch_app._validate_library(library, demo=True)

    @unittest.skipUnless(os.name == "nt", "Windows drive semantics")
    def test_absolute_default_library_still_rejects_demo_on_production_drive(self):
        with tempfile.TemporaryDirectory() as tmp:
            default = Path(tmp) / "production" / "library"
            library = Path(tmp) / "demo-library"
            with mock.patch.object(app, "DEFAULT_LIBRARY", default):
                with self.assertRaises(launch_app.LaunchError) as raised:
                    launch_app._validate_library(library, demo=True)
        self.assertIn("磁盘", str(raised.exception))

    def test_occupied_port_is_not_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Path(tmp) / "library"
            library.mkdir()
            project = app.seed_demo(Path(tmp) / "project")
            blocker = socket.socket()
            self.addCleanup(blocker.close)
            blocker.bind(("127.0.0.1", 0))
            blocker.listen()
            port = blocker.getsockname()[1]
            with mock.patch.object(launch_app, "find_browser") as find_browser, \
                    mock.patch.object(launch_app.subprocess, "Popen") as popen, \
                    mock.patch.object(launch_app, "_wait_for_server") as wait:
                code, _stdout, stderr = run_main([
                    "--library", str(library), "--open", str(project.root),
                    "--port", str(port)])
        self.assertEqual(code, 2)
        self.assertIn(str(port), stderr)
        find_browser.assert_not_called()
        popen.assert_not_called()
        wait.assert_not_called()


class LaunchFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-launch-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.library = self.base / "library"
        self.library.mkdir()
        self.project = app.seed_demo(self.base / "opened-project")
        self.browser = os.path.join(
            r"C:\Program Files (x86)", "Microsoft", "Edge", "Application",
            "msedge.exe")

    def capture_popen(self, calls):
        def fake_popen(argv, **kwargs):
            calls.append((list(argv), dict(kwargs)))
            self.assertIsInstance(argv, list)
            self.assertTrue(argv[1].startswith("--app=http://127.0.0.1:"))
            parsed = urllib.parse.urlsplit(argv[1][len("--app="):])
            self.assertEqual(parsed.hostname, "127.0.0.1")
            self.assertGreater(parsed.port, 0)
            connection = http.client.HTTPConnection(
                "127.0.0.1", parsed.port, timeout=10)
            try:
                connection.request("GET", "/")
                response = connection.getresponse()
                response.read()
                self.assertEqual(response.status, 200)
            finally:
                connection.close()
            return mock.Mock()
        return fake_popen

    def test_uses_actual_ephemeral_port_and_starts_server_first(self):
        calls = []
        with mock.patch.object(launch_app, "find_browser", return_value=self.browser), \
                mock.patch.object(launch_app.subprocess, "Popen",
                                  side_effect=self.capture_popen(calls)), \
                mock.patch.object(launch_app, "_wait_for_server") as wait:
            code, stdout, stderr = run_main([
                "--library", str(self.library), "--open", str(self.project.root),
                "--port", "0"])
        self.assertEqual(code, 0, stderr)
        self.assertEqual(wait.call_count, 1)
        self.assertEqual(len(calls), 1)
        argv, kwargs = calls[0]
        self.assertEqual(argv[0], self.browser)
        self.assertTrue(argv[1].startswith("--app=http://127.0.0.1:"))
        self.assertTrue(argv[1].endswith("/"))
        self.assertIs(kwargs["shell"], False)
        port = int(argv[1].split(":")[2].rstrip("/"))
        self.assertIn(f"http://127.0.0.1:{port}/", stdout)

    def test_new_creates_project_in_library_and_opens_it(self):
        calls = []
        with mock.patch.object(launch_app, "find_browser", return_value=self.browser), \
                mock.patch.object(launch_app.subprocess, "Popen",
                                  side_effect=self.capture_popen(calls)), \
                mock.patch.object(launch_app, "_wait_for_server"):
            code, stdout, stderr = run_main([
                "--library", str(self.library), "--new", "新项目", "--port", "0"])
        self.assertEqual(code, 0, stderr)
        self.assertTrue((self.library / "新项目").is_dir())
        self.assertEqual(len(calls), 1)
        self.assertIn("--app=http://127.0.0.1:", calls[0][0][1])
        self.assertIn("http://127.0.0.1:", stdout)

    def test_missing_browser_stops_service_and_preserves_app_mode(self):
        servers = []
        original = app.build_server

        def capture_server(*args, **kwargs):
            server = original(*args, **kwargs)
            servers.append(server)
            return server

        with mock.patch.object(app, "build_server", side_effect=capture_server), \
                mock.patch.object(launch_app, "find_browser", return_value=None), \
                mock.patch.object(launch_app.subprocess, "Popen") as popen, \
                mock.patch.object(launch_app, "_wait_for_server") as wait:
            code, _stdout, stderr = run_main([
                "--library", str(self.library), "--open", str(self.project.root),
                "--port", "0"])
        self.assertEqual(code, 2)
        self.assertIn("Edge", stderr)
        self.assertIn("Chrome", stderr)
        self.assertIn("--app=", stderr)
        popen.assert_not_called()
        wait.assert_not_called()
        self.assertEqual(len(servers), 1)
        self.assertEqual(servers[0].socket.fileno(), -1)

    def test_failure_after_browser_launch_cleans_only_own_child(self):
        browser_process = mock.Mock()
        browser_process.poll.return_value = None
        servers = []
        original = app.build_server

        def capture_server(*args, **kwargs):
            server = original(*args, **kwargs)
            servers.append(server)
            return server

        with mock.patch.object(app, "build_server", side_effect=capture_server), \
                mock.patch.object(launch_app, "find_browser", return_value=self.browser), \
                mock.patch.object(launch_app.subprocess, "Popen",
                                  return_value=browser_process) as popen, \
                mock.patch.object(launch_app, "_wait_for_server",
                                  side_effect=RuntimeError("boom")):
            code, _stdout, stderr = run_main([
                "--library", str(self.library), "--open", str(self.project.root),
                "--port", "0"])
        self.assertEqual(code, 2)
        self.assertIn("boom", stderr)
        popen.assert_called_once()
        browser_process.terminate.assert_called_once()
        browser_process.wait.assert_called()
        self.assertEqual(servers[0].socket.fileno(), -1)


if __name__ == "__main__":
    unittest.main()
