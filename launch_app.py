"""Windows-only loopback launcher for Drama Canvas."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import app
import canvas_project


class LaunchError(Exception):
    """A launch failure that can be reported without a traceback."""


def _port(value):
    try:
        port = int(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("端口必须是整数") from exc
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError("端口必须在 0-65535 之间")
    return port


def build_parser():
    parser = argparse.ArgumentParser(
        description="Drama Canvas Windows 启动器（服务只绑定 127.0.0.1）",
        epilog=(
            "示例:\n"
            "  python launch_app.py --library ./local-library "
            "--open ./local-library/MyProject\n"
            "  python launch_app.py --library ./local-library --new MyProject\n"
            "  python launch_app.py --library ./local-library --demo\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--library", required=True, metavar="DIR",
        help="显式指定可写项目库；不能是默认正式项目库或与其重叠")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--open", metavar="ROOT", help="打开已有项目目录")
    group.add_argument("--new", metavar="NAME", help="在项目库中新建项目")
    group.add_argument(
        "--demo", metavar="ROOT", nargs="?", const="", default=None,
        help="启动演示项目；省略 ROOT 时使用临时空目录")
    parser.add_argument(
        "--port", type=_port, default=0, metavar="PORT",
        help="监听端口；0 表示自动选择空闲端口（默认），端口被占用时不会复用")
    return parser


def _expand(value):
    return Path(os.path.expanduser(os.fspath(value)))


def _normalized(value):
    try:
        return os.path.normcase(os.path.abspath(
            os.path.expanduser(os.fspath(value))))
    except (OSError, TypeError, ValueError):
        return None


def _same_path(left, right):
    left_key = _normalized(left)
    right_key = _normalized(right)
    return left_key is not None and left_key == right_key


def _overlaps(left, right):
    left_key = _normalized(left)
    right_key = _normalized(right)
    if left_key is None or right_key is None:
        return False
    try:
        common = os.path.commonpath((left_key, right_key))
    except ValueError:
        return False
    return common == left_key or common == right_key


def _is_within(path, parent):
    path_key = _normalized(path)
    parent_key = _normalized(parent)
    if path_key is None or parent_key is None:
        return False
    try:
        return os.path.commonpath((path_key, parent_key)) == parent_key
    except ValueError:
        return False


def _validate_library(library, demo):
    if not os.fspath(library).strip():
        raise LaunchError("--library 不能为空")
    default = app.DEFAULT_LIBRARY
    if _same_path(library, default):
        raise LaunchError(
            "--library 不能使用默认正式项目库；请显式指定独立的项目库目录")
    if _overlaps(library, default):
        raise LaunchError(
            "--library 不能位于默认正式项目库内或包含默认正式项目库"
            "（不安全的重叠）；请使用独立目录")
    if demo and default.is_absolute():
        # A relative DEFAULT_LIBRARY is only a safety sentinel, not a real
        # production drive; resolving it against the current directory would
        # reject every demo library on that same drive.
        library_drive = os.path.splitdrive(_normalized(library))[0]
        production_drive = os.path.splitdrive(_normalized(default))[0]
        if production_drive and library_drive == production_drive:
            raise LaunchError(
                "演示模式不能使用生产项目库所在磁盘；"
                "请为 --library 和 --demo 选择其他磁盘")


def _refuse_project_overlap(root, library, option):
    if _overlaps(root, app.DEFAULT_LIBRARY):
        raise LaunchError(
            f"{option} 路径不能与默认正式项目库重叠: {root}")
    if _is_within(library, root):
        raise LaunchError(
            f"{option} 路径不能与 --library 重叠（项目目录不能包含项目库）: "
            f"{root}")


def _demo_root(value):
    if value:
        return _expand(value), None
    created = Path(tempfile.mkdtemp(prefix="drama-canvas-demo-"))
    return created, created


def _prepare_project(args, library):
    if args.open is not None:
        root = _expand(args.open)
        _refuse_project_overlap(root, library, "--open")
        return canvas_project.open_project(root), None
    if args.new is not None:
        return canvas_project.new_project(library, args.new), None
    root, created = _demo_root(args.demo)
    try:
        _refuse_project_overlap(root, library, "--demo")
        return app.seed_demo(root), created
    except Exception:
        if created is not None:
            shutil.rmtree(created, ignore_errors=True)
        raise


def _candidate_paths(environ, exe_name):
    if exe_name == "msedge.exe":
        vendor = ("Microsoft", "Edge", "Application")
    else:
        vendor = ("Google", "Chrome", "Application")
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        root = environ.get(variable)
        if root:
            yield Path(root).joinpath(*vendor, exe_name)


def _app_paths_lookup(exe_name):
    if os.name != "nt":
        return None
    try:
        import winreg
    except ImportError:
        return None
    subkey = ("Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\"
              + exe_name)
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (0, winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(
                        hive, subkey, 0, winreg.KEY_READ | view) as key:
                    value, _kind = winreg.QueryValueEx(key, "")
            except OSError:
                continue
            if value:
                return str(value).strip().strip('"')
    return None


def _path_is_file(path, isfile):
    try:
        return bool(isfile(path))
    except OSError:
        return False


def find_browser(environ=None, isfile=None, which=None, app_paths=None):
    """Find an installed Edge first, then Chrome. Never install or download."""
    environ = os.environ if environ is None else environ
    isfile = os.path.isfile if isfile is None else isfile
    which = shutil.which if which is None else which
    app_paths = _app_paths_lookup if app_paths is None else app_paths
    for exe_name in ("msedge.exe", "chrome.exe"):
        for candidate in _candidate_paths(environ, exe_name):
            if _path_is_file(candidate, isfile):
                return str(candidate)
        try:
            registered = app_paths(exe_name)
        except OSError:
            registered = None
        if registered and _path_is_file(registered, isfile):
            return str(registered)
        for command in (exe_name, exe_name[:-4]):
            try:
                found = which(command)
            except OSError:
                found = None
            if found:
                return str(found)
    return None


def _spawn_browser(browser, url):
    argv = [str(browser), f"--app={url}"]
    options = {"shell": False}
    if os.name == "nt":
        options["creationflags"] = getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        return subprocess.Popen(argv, **options)
    except OSError as exc:
        raise LaunchError(
            f"无法启动浏览器 {browser}: {exc}。不会下载或安装浏览器；"
            f"请手动运行: msedge.exe --app={url}") from exc


def _terminate_own_child(process):
    try:
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    except (OSError, ValueError):
        pass


def _wait_for_server(server, thread):
    thread.join()


def _stop_server(server, thread):
    try:
        if thread is not None and thread.is_alive():
            server.shutdown()
        if thread is not None and thread.ident is not None:
            thread.join(5)
    finally:
        server.server_close()


def _bind_error(port, exc):
    if port == 0:
        return f"无法在 127.0.0.1 上启动服务: {exc}"
    return (f"无法绑定 127.0.0.1:{port}（端口可能已被其他程序占用）；"
            f"不会复用已有端口，请改用 --port 0 自动选择: {exc}")


def main(argv=None):
    args = build_parser().parse_args(argv)
    library = _expand(args.library)
    created_demo = None
    server = None
    thread = None
    browser_process = None
    completed = False
    try:
        _validate_library(library, demo=args.demo is not None)
        project, created_demo = _prepare_project(args, library)
        try:
            server = app.build_server(
                project, host="127.0.0.1", port=args.port, library=library)
        except OSError as exc:
            raise LaunchError(_bind_error(args.port, exc)) from exc
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05},
            name="drama-canvas-launch", daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        print(f"Drama Canvas: {url} （Ctrl+C 停止）", flush=True)
        browser = find_browser()
        if browser is None:
            raise LaunchError(
                "未找到已安装的 Microsoft Edge 或 Google Chrome；"
                "不会下载或安装，服务已停止。请安装浏览器后重试，"
                f"或手动以应用模式打开: msedge.exe --app={url}")
        browser_process = _spawn_browser(browser, url)
        _wait_for_server(server, thread)
        completed = True
        return 0
    except KeyboardInterrupt:
        completed = True
        print("正在停止 Drama Canvas…", file=sys.stderr)
        return 0
    except Exception as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    finally:
        if server is not None:
            _stop_server(server, thread)
        if not completed and browser_process is not None:
            _terminate_own_child(browser_process)
        if created_demo is not None and not completed:
            shutil.rmtree(created_demo, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
