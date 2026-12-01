"""Static shell regression for the four-page local workbench."""

import http.client
import re
import tempfile
import threading
import unittest
from html.parser import HTMLParser
from pathlib import Path

import app


VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
WORKSPACES = ("script", "image", "video", "delivery")
NAV_LABELS = ("分镜", "生图", "生视频", "交付")


class ShellParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.elements = {}
        self.all = []
        self.duplicate_ids = []
        self.workspace_buttons = []
        self.header_cells = []
        self._open_buttons = []
        self._open_headers = []

    def handle_starttag(self, tag, attrs):
        attrs = {name: value if value is not None else "" for name, value in attrs}
        ancestors = [item["id"] for item in self.stack if item["id"]]
        node = {
            "tag": tag,
            "attrs": attrs,
            "id": attrs.get("id"),
            "ancestors": ancestors,
        }
        self.all.append(node)
        if node["id"]:
            if node["id"] in self.elements:
                self.duplicate_ids.append(node["id"])
            else:
                self.elements[node["id"]] = node
        if tag == "button" and "data-workspace-target" in attrs:
            button = {
                "target": attrs["data-workspace-target"],
                "aria_current": attrs.get("aria-current"),
                "text": "",
                "ancestors": ancestors,
            }
            self.workspace_buttons.append(button)
            self._open_buttons.append((tag, button))
        if tag == "th":
            header = {"attrs": attrs, "text": "", "ancestors": ancestors}
            self.header_cells.append(header)
            self._open_headers.append(header)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for index in range(len(self._open_buttons) - 1, -1, -1):
            if self._open_buttons[index][0] == tag:
                self._open_buttons.pop(index)
                break
        if tag == "th" and self._open_headers:
            self._open_headers.pop()
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]["tag"] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        for _, button in self._open_buttons:
            button["text"] += data
        for header in self._open_headers:
            header["text"] += data

    def contains(self, panel_id, child_id):
        parent = self.elements[panel_id]
        child = self.elements[child_id]
        return panel_id in child["ancestors"] or child is parent


def css_rules(styles):
    rules = []
    stack = []
    buffer = []
    start = 0
    for index, char in enumerate(styles):
        if char == "{":
            stack.append(
                {
                    "prelude": "".join(buffer).strip(),
                    "start": start,
                    "body_start": index + 1,
                    "depth": len(stack),
                    "context": tuple(frame["prelude"] for frame in stack),
                }
            )
            buffer = []
            start = index + 1
        elif char == "}":
            if stack:
                frame = stack.pop()
                frame["body"] = styles[frame["body_start"]:index]
                rules.append(frame)
            buffer = []
            start = index + 1
        else:
            buffer.append(char)
    return rules


def css_property(body, name):
    for declaration in body.split(";"):
        key, separator, value = declaration.partition(":")
        if separator and key.strip() == name:
            return " ".join(value.split())
    return None


class WorkbenchShellTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-shell-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / "demo-project"
        project = app.seed_demo(root)
        self.server = app.build_server(project, port=0, token="shell-token")
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )
        self.thread.start()
        self.addCleanup(self._stop)

    def _stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)

    def get_text(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            data = response.read()
        finally:
            conn.close()
        self.assertEqual(response.status, 200, path)
        return data.decode("utf-8")

    def shell(self):
        parser = ShellParser()
        parser.feed(self.get_text("/"))
        parser.close()
        return parser

    def test_four_workspace_page_shell_hooks_are_served(self):
        parser = self.shell()

        body = parser.all[0]
        self.assertEqual(body["tag"], "html")
        body_node = next(node for node in parser.all if node["tag"] == "body")
        self.assertEqual(body_node["attrs"].get("data-workspace"), "script")

        nav_buttons = [
            button
            for button in parser.workspace_buttons
            if "workspace-nav" in button["ancestors"]
        ]
        self.assertEqual(
            [button["target"] for button in nav_buttons], list(WORKSPACES)
        )
        self.assertEqual(
            ["".join(button["text"].split()) for button in nav_buttons],
            list(NAV_LABELS),
        )
        active = [
            button
            for button in nav_buttons
            if button["aria_current"] in {"page", "true"}
        ]
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["target"], "script")
        script_panel = next(
            node for node in parser.all
            if node["attrs"].get("data-workspace-panel") == "script"
        )
        video_panel = next(
            node for node in parser.all
            if node["attrs"].get("data-workspace-panel") == "video"
        )
        self.assertNotIn("hidden", script_panel["attrs"])
        self.assertIn("hidden", video_panel["attrs"])

        self.assertIn("workspace-shot", parser.elements)
        self.assertIn("workspace-nav", parser.elements)

        for workspace in WORKSPACES:
            panel_id = f"{workspace}-workspace"
            node = parser.elements.get(panel_id)
            self.assertIsNotNone(node, panel_id)
            self.assertEqual(
                node["attrs"].get("data-workspace-panel"), workspace
            )

        self.assertTrue(parser.contains("script-workspace", "storyboard-table"))
        self.assertTrue(parser.contains("script-workspace", "storyboard-body"))
        self.assertTrue(parser.contains("script-workspace", "storyboard-total"))
        self.assertTrue(parser.contains("script-workspace", "script-shot-label"))
        self.assertIn("storyboard-scroll", parser.elements)
        table = parser.elements["storyboard-table"]
        self.assertEqual(table["tag"], "table")
        self.assertTrue(parser.contains("video-workspace", "shot-description"))
        self.assertTrue(parser.contains("image-workspace", "image-shot-description"))
        self.assertTrue(parser.contains("image-workspace", "draft-fields"))
        self.assertTrue(parser.contains("image-workspace", "draft-refs"))
        self.assertTrue(parser.contains("image-workspace", "open-asset-dialog"))
        self.assertTrue(parser.contains("image-workspace", "image-actual-refs"))
        self.assertTrue(parser.contains("image-workspace", "image-fork-btn"))
        self.assertTrue(parser.contains("video-workspace", "take-video"))
        self.assertTrue(parser.contains("video-workspace", "version-strip"))
        self.assertTrue(parser.contains("video-workspace", "select-take"))
        self.assertTrue(parser.contains("delivery-workspace", "delivery-summary"))
        self.assertTrue(parser.contains("delivery-workspace", "delivery-list"))
        self.assertTrue(parser.contains("delivery-workspace", "delivery-note"))
        self.assertTrue(parser.contains("delivery-workspace", "snapshot-delivery"))

        for button in parser.workspace_buttons:
            if "workspace-nav" in button["ancestors"]:
                continue
            if button["target"] == "image":
                self.assertIn("script-workspace", button["ancestors"])
            if button["target"] == "video":
                self.assertIn("image-workspace", button["ancestors"])

        self.assertNotIn("delivery-dialog", parser.elements)
        for node in parser.all:
            self.assertNotEqual(
                node["attrs"].get("data-dialog"), "delivery-dialog"
            )

        self.assertEqual(parser.duplicate_ids, [])

        for node in parser.all:
            for key in ("href", "src"):
                value = node["attrs"].get(key)
                if value:
                    self.assertTrue(
                        value.startswith("/") or value.startswith("#"),
                        f"external resource: {value}",
                    )

    def test_workspace_toggle_implementation_is_served(self):
        script = self.get_text("/app.js")
        for marker in (
            "setWorkspace",
            "data-workspace-target",
            "workspace-shot",
            "takeVideo.pause()",
            "renderWorkspaceContext",
            "renderStoryboard",
            "storyboardDrafts",
            "/api/storyboard/patch",
        ):
            self.assertIn(marker, script)

        styles = self.get_text("/style.css")
        for marker in (
            ".workspace-nav",
            ".workspace-bar",
            '[data-workspace-panel]',
            'body[data-workspace="video"]',
            ".storyboard-table",
            "position: sticky",
        ):
            self.assertIn(marker, styles)

    def test_default_workspace_script_with_explicit_startup_override(self):
        script = self.get_text("/app.js")
        start = script.index("function activeWorkspace()")
        end = script.index("function syncWorkspaceNav", start)
        active = script[start:end]
        self.assertIn('|| "script"', active)
        self.assertIn("WORKSPACES.includes(value)", active)

        start = script.index("function setWorkspace(name)")
        end = script.index("async function api(", start)
        setter = script[start:end]
        self.assertIn("WORKSPACES.includes(name)", setter)
        self.assertIn(': "script"', setter)
        boot = script[script.index("async function boot()"):]
        self.assertIn(
            'setWorkspace(document.body.dataset.workspace || "script")', boot
        )
        self.assertNotIn('|| "video"', script)

    def test_storyboard_toolbar_and_episode_script_panel_contract(self):
        html = self.get_text("/")
        parser = self.shell()
        export = parser.elements["export-storyboard-csv"]
        self.assertEqual(export["tag"], "a")
        self.assertEqual(export["attrs"].get("href"), "/api/storyboard/export.csv")
        self.assertIn("download", export["attrs"])
        self.assertIn("导出CSV", html)
        self.assertIn('id="open-storyboard-import"', html)
        self.assertRegex(
            html,
            r'id="open-storyboard-import"[^>]*>导入<',
        )
        self.assertNotIn("导入文本", html)

        toggle = parser.elements["storyboard-columns-toggle"]
        choices = parser.elements["storyboard-column-choices"]
        self.assertIn("storyboard-columns", toggle["ancestors"])
        self.assertIn("storyboard-columns", choices["ancestors"])

        textarea = parser.elements["episode-script-text"]
        self.assertEqual(textarea["attrs"].get("aria-label"), "剧本文本")
        self.assertNotIn("<span>剧本文本</span>", html)
        self.assertEqual(html.count("剧本文本"), 1)
        self.assertNotIn("自动保存到当前分集", html)
        self.assertNotIn("episode-script-hint", html)

        picker = parser.elements["episode-script-file"]
        self.assertEqual(picker["attrs"].get("type"), "file")
        self.assertIn("hidden", picker["attrs"])
        self.assertRegex(
            html,
            r'<label[^>]*for="episode-script-file"[^>]*>载入剧本</label>',
        )
        self.assertIn(".episode-script-file", self.get_text("/style.css"))

    def test_storyboard_toolbar_and_sidebar_layout_contract(self):
        styles = self.get_text("/style.css")
        self.assertRegex(
            styles,
            r"\.episode-script-panel\s*\{[^}]*align-content:\s*start",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-toolbar\s*\{[^}]*align-items:\s*flex-start",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-tools\s*\{[^}]*align-items:\s*flex-start",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-columns\s*\{[^}]*position:\s*relative",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-columns\s+\.storyboard-column-choices\s*\{"
            r"[^}]*top:\s*100%",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-columns\s+\.storyboard-column-choices\s*\{"
            r"[^}]*left:\s*0",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-columns\s+\.storyboard-column-choices\s*\{"
            r"[^}]*width:\s*max-content",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-columns\s+\.storyboard-column-choices\s*\{"
            r"[^}]*min-width:\s*1[6-8]\dpx",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-column-choices\s+input\s*\{[^}]*"
            r"accent-color:\s*var\(--accent\)",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-toolbar\s+\.quiet-link\s*\{[^}]*"
            r"text-decoration:\s*none",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-toolbar\s+\.quiet-link\s*\{[^}]*"
            r"border:\s*1px solid var\(--line\)",
        )
        self.assertRegex(
            styles,
            r"\.episode-script-panel\s+\.episode-script-pick\s*\{"
            r"[^}]*border:\s*1px solid var\(--line\)",
        )
        self.assertNotRegex(styles, r"gap:\s*120px")

    def test_storyboard_headers_are_exact_and_redundant_label_is_hidden(self):
        parser = self.shell()
        expected = [
            ("handle", ""),
            ("number", "镜号"),
            ("thumbnail", "缩略图"),
            ("description", "画面内容"),
            ("characters", "人物"),
            ("scene", "场景"),
            ("shot_size", "景别"),
            ("camera_move", "运镜"),
            ("planned_duration", "时长(s)"),
            ("narration", "旁白"),
            ("audio_bgm", "音效BGM"),
            ("notes", "备注"),
            ("actions", "操作"),
        ]
        actual = [
            (
                header["attrs"].get("data-storyboard-column"),
                " ".join(header["text"].split()),
            )
            for header in parser.header_cells
            if "storyboard-table" in header["ancestors"]
        ]
        self.assertEqual(actual, expected)

        label = parser.elements["script-shot-label"]
        self.assertIn("hidden", label["attrs"])
        self.assertTrue(parser.contains("script-workspace", "script-shot-label"))

        script = self.get_text("/app.js")
        start = script.index('const numberCell = makeCell("number");')
        end = script.index("const thumbnailCell", start)
        number_body = script[start:end]
        self.assertEqual(number_body.count("storyboard-select"), 1)
        self.assertEqual(number_body.count("storyboard-status"), 1)
        self.assertIn("shotNumber(shot)", number_body)

    def test_storyboard_compact_grid_fits_and_scrolls_with_frozen_edges(self):
        styles = self.get_text("/style.css")
        self.assertNotRegex(styles, r"min-width:\s*1480px")
        self.assertNotRegex(styles, r"min-width:\s*1240px")

        self.assertRegex(
            styles,
            r'body\[data-workspace="script"\]\s+\.workbench\s*\{'
            r"[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)",
        )
        self.assertRegex(
            styles,
            r'body\[data-workspace="script"\]\s+\.column-left\s*\{'
            r"[^}]*display:\s*none",
        )
        self.assertNotRegex(
            styles, r"(?m)^\s*\.column-left\s*\{[^}]*display:\s*none"
        )
        self.assertRegex(
            styles,
            r'body\[data-workspace="video"\]\s+\.workbench\s*\{'
            r"[^}]*minmax\(220px,\s*280px\)",
        )

        table_match = re.search(r"\.storyboard-table\s*\{([^}]*)\}", styles)
        self.assertIsNotNone(table_match)
        table_rule = table_match.group(1)
        self.assertIn("width: 100%", table_rule)
        self.assertIn("table-layout: fixed", table_rule)
        self.assertNotIn("min-width", table_rule)

        widths = [
            int(width)
            for width in re.findall(
                r"--storyboard-col-[a-z_]+:\s*(\d+)px", styles
            )
        ]
        self.assertEqual(len(widths), 13)
        self.assertLessEqual(sum(widths), 1384)
        self.assertGreaterEqual(sum(widths), 960)

        self.assertRegex(
            styles,
            r"\.storyboard-table tbody \.storyboard-col-number[^{]*\{"
            r"[^}]*position:\s*sticky",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-table tbody \.storyboard-col-actions[^{]*\{"
            r"[^}]*position:\s*sticky",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-table tbody \.storyboard-col-number[^{]*\{"
            r"[^}]*background:\s*var\(--panel\)",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-col-number\s*\{\s*left:\s*0;\s*\}",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-col-actions\s*\{\s*right:\s*0;\s*\}",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-table thead th\.storyboard-col-number[^{]*\{"
            r"[^}]*z-index:\s*[34]",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-table thead th\.storyboard-col-number[^{]*\{"
            r"[^}]*background:\s*var\(--raised\)",
        )

    def test_script_workbench_and_column_left_rules_are_top_level(self):
        styles = self.get_text("/style.css")
        rules = css_rules(styles)
        top_level = [
            rule for rule in rules
            if rule["depth"] == 0 and not rule["prelude"].startswith("@")
        ]
        media_rules = [
            rule for rule in rules
            if any(
                context.startswith("@media") for context in rule["context"]
            )
        ]

        def find(selector, candidates):
            return [
                rule for rule in candidates
                if " ".join(rule["prelude"].split()) == selector
            ]

        script_workbench = find(
            'body[data-workspace="script"] .workbench', top_level
        )
        self.assertEqual(len(script_workbench), 1)
        self.assertEqual(
            css_property(
                script_workbench[0]["body"], "grid-template-columns"
            ),
            "minmax(0, 1fr)",
        )

        script_left = find(
            'body[data-workspace="script"] .column-left', top_level
        )
        self.assertEqual(len(script_left), 1)
        self.assertEqual(
            css_property(script_left[0]["body"], "display"), "none"
        )

        generic_workbench = find(
            'body:not([data-workspace="video"]) .workbench', top_level
        )
        self.assertEqual(len(generic_workbench), 1)
        self.assertGreater(
            script_workbench[0]["start"], generic_workbench[0]["start"]
        )

        generic_right = find(
            'body:not([data-workspace="video"]) .column-right', top_level
        )
        self.assertEqual(len(generic_right), 1)
        self.assertEqual(
            css_property(generic_right[0]["body"], "display"), "none"
        )

        media_selectors = {
            " ".join(rule["prelude"].split()) for rule in media_rules
        }
        self.assertNotIn(
            'body[data-workspace="script"] .workbench', media_selectors
        )
        self.assertNotIn(
            'body[data-workspace="script"] .column-left', media_selectors
        )
        self.assertNotIn(
            'body:not([data-workspace="video"]) .column-right',
            media_selectors,
        )

        medium_non_video = [
            rule for rule in media_rules
            if "max-width: 1180px" in " ".join(rule["context"])
            and ':not([data-workspace="video"])' in rule["prelude"]
            and ".workbench" in rule["prelude"]
        ]
        self.assertEqual(len(medium_non_video), 1)
        self.assertIn(
            ':not([data-workspace="script"])',
            medium_non_video[0]["prelude"],
        )

    def test_storyboard_shortcut_dialog_and_exact_column_chooser_labels(self):
        parser = self.shell()
        dialog = parser.elements.get("shortcuts-dialog")
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog["tag"], "dialog")
        self.assertTrue(parser.contains("shortcuts-dialog", "shortcuts-list"))
        self.assertTrue(parser.contains("shortcuts-dialog", "close-shortcuts"))

        html = self.get_text("/")
        for marker in (
            "Alt+S",
            "Alt+Shift+S",
            "Alt+D",
            "Alt+Backspace",
            "Alt+Delete",
            "Alt+\u2191",
            "Alt+\u2193",
            "Alt+B",
        ):
            self.assertIn(marker, html)

        expected = {
            "thumbnail": "缩略图",
            "description": "画面内容",
            "characters": "人物",
            "scene": "场景",
            "shot_size": "景别",
            "camera_move": "运镜",
            "planned_duration": "时长(s)",
            "narration": "旁白",
            "audio_bgm": "音效BGM",
            "notes": "备注",
        }
        for key, label in expected.items():
            match = re.search(
                rf'data-storyboard-column-toggle="{key}"[^>]*>([^<]*)</label>',
                html,
            )
            self.assertIsNotNone(match, key)
            self.assertEqual(match.group(1).strip(), label, key)

    def test_storyboard_toolbar_insert_shot_button_and_shortcut_hint_removed(self):
        parser = self.shell()
        button = parser.elements.get("add-storyboard-shot")
        self.assertIsNotNone(button)
        self.assertEqual(button["tag"], "button")
        self.assertEqual(button["attrs"].get("type"), "button")
        self.assertEqual(button["attrs"].get("aria-keyshortcuts"), "Alt+S")
        self.assertIn("加镜", button["attrs"].get("title", ""))
        self.assertIn("Alt+S", button["attrs"].get("title", ""))
        self.assertIn("storyboard-total", parser.elements)

        html = self.get_text("/")
        self.assertRegex(
            html,
            r'<div class="storyboard-tools">\s*<button id="add-storyboard-shot"',
        )
        self.assertNotIn(
            "仅在分镜工作区生效；输入框内也可触发 Alt 快捷键，问号键不会拦截输入。",
            html,
        )

    def test_storyboard_shortcut_handler_is_conservative(self):
        script = self.get_text("/app.js")
        for marker in (
            "function storyboardShortcutAllowed(",
            "function handleStoryboardShortcut(",
            "function bindStoryboardShortcuts(",
            'document.addEventListener("keydown", handleStoryboardShortcut, '
            "{ capture: true })",
            "event.defaultPrevented",
            "event.repeat",
            "event.isComposing",
            "event.keyCode === 229",
            'event.getModifierState("AltGraph")',
            'activeWorkspace() !== "script"',
            "hasOpenModal()",
            "els.storyboardPrintView",
            'event.key === "?"',
            "isEditableTarget(event.target)",
            "event.altKey",
            "event.ctrlKey",
            "event.metaKey",
            "event.preventDefault()",
            "insertStoryboardShot(shotId, { above: true, focusDescription: true })",
            "insertStoryboardShot(shotId, { focusDescription: true })",
            "copyStoryboardShot(shotId)",
            "deleteEmptyStoryboardShot(shotId)",
            "moveStoryboardShot(shotId, -1)",
            "moveStoryboardShot(shotId, 1)",
            "toggleEpisodeScript()",
            "toggleShortcutsDialog()",
            "focusStoryboardDescription(",
        ):
            self.assertIn(marker, script)

    def test_storyboard_insert_reorders_both_directions_with_truthful_notice(self):
        script = self.get_text("/app.js")
        start = script.index("async function insertStoryboardShot(")
        end = script.index("async function copyStoryboardShot", start)
        body = script[start:end]
        for marker in (
            "options.above",
            "after_shot_id: shotId",
            "/api/storyboard/reorder",
            "state.shots.map((item) => item.id)",
            "const targetIndex = ids.indexOf(shotId)",
            "targetIndex + (above ? 0 : 1)",
            "shot_ids: ids",
            '${above ? "上移" : "下移"}失败',
            "focusStoryboardDescription",
            "state.trackedBusy",
        ):
            self.assertIn(marker, body)
        self.assertNotIn("if (above && shotId)", body)
        self.assertLess(
            body.index("targetIndex + (above ? 0 : 1)"),
            body.index("shot_ids: ids"),
        )

    def test_storyboard_empty_delete_and_move_are_conservative(self):
        script = self.get_text("/app.js")
        start = script.index("function storyboardDetailIsEmpty(")
        end = script.index("function renderStoryboard()", start)
        delete_body = script[start:end]
        for marker in (
            "/api/shots/",
            "/api/archive?shot_id=",
            "takes",
            "references",
            "video_asset_id",
            "prompt",
            "Array.isArray(detail.takes)",
            "const blank =",
            "archive.length === 0",
            "storyboardDetailIsEmpty(detail)",
            "storyboardDraftIsBlank(shotId)",
            "if (!blank)",
            "window.confirm",
            "内容或归档素材",
            "Ctrl+Z",
            "已删除镜头",
            "state.trackedBusy",
        ):
            self.assertIn(marker, delete_body)
        self.assertNotIn("Number(prompt)", delete_body)
        self.assertNotIn("已删除空镜头", delete_body)
        self.assertNotIn("仅空镜头可快捷删除", delete_body)
        self.assertLess(
            delete_body.index("const blank ="),
            delete_body.index("window.confirm"),
        )
        self.assertIn(
            "if (!blank)",
            delete_body[
                delete_body.index("const blank =") : delete_body.index(
                    "window.confirm"
                )
            ],
        )

        start = script.index("async function moveStoryboardShot(")
        end = script.index("async function deleteEmptyStoryboardShot(", start)
        move_body = script[start:end]
        for marker in (
            "state.shots.map((item) => item.id)",
            "/api/storyboard/reorder",
            "state.trackedBusy",
        ):
            self.assertIn(marker, move_body)
        self.assertNotIn("storyboardBody.querySelectorAll", move_body)

    def test_storyboard_default_title_and_action_column_layout(self):
        script = self.get_text("/app.js")
        self.assertIn("function storyboardTitleText(shot)", script)
        start = script.index('const numberCell = makeCell("number");')
        end = script.index("const thumbnailCell", start)
        number_body = script[start:end]
        self.assertIn("storyboardTitleText(shot)", number_body)
        self.assertNotIn('"未命名镜头"', number_body)

        styles = self.get_text("/style.css")
        self.assertRegex(
            styles,
            r"\.storyboard-actions\s*\{[^}]*flex-wrap:\s*nowrap",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-actions button\s*\{[^}]*white-space:\s*nowrap",
        )
        self.assertRegex(
            styles,
            r"#script-workspace\s+\.storyboard-table\s+"
            r"\.storyboard-col-actions\s*\{[^}]*width:\s*1[12]\dpx",
        )
        self.assertRegex(
            styles,
            r"#script-workspace\s+\.storyboard-table\s+"
            r"\.storyboard-col-shot_size\s+select\s*\{"
            r"[^}]*min-width:\s*5[0-9]px",
        )
        self.assertRegex(
            styles,
            r"\.storyboard-scroll\s*\{[^}]*overflow:\s*auto",
        )
        self.assertIn(".shortcut-list", styles)

    def test_storyboard_table_autosave_filter_and_ordering_hooks(self):
        parser = self.shell()
        self.assertEqual(
            parser.elements["storyboard-filter"]["attrs"]["type"], "search"
        )
        self.assertEqual(
            parser.elements["storyboard-status-filter"]["tag"], "select"
        )
        self.assertEqual(
            parser.elements["storyboard-columns-toggle"]["tag"], "button"
        )
        columns = {
            node["attrs"].get("data-storyboard-column")
            for node in parser.all
            if node["attrs"].get("data-storyboard-column")
        }
        self.assertEqual(
            columns,
            {
                "handle", "number", "thumbnail", "description", "characters",
                "scene", "shot_size", "camera_move", "planned_duration",
                "narration", "audio_bgm", "notes", "actions",
            },
        )
        self.assertNotIn("storyboard-save", parser.elements)

        script = self.get_text("/app.js")
        for marker in (
            "/api/storyboard/patch",
            "/api/storyboard/copy",
            "/api/storyboard/reorder",
            "scheduleStoryboardSave",
            "storyboardDirtyPatch",
            "event.isComposing",
            "storyboardEditableFields",
        ):
            self.assertIn(marker, script)
        self.assertNotIn("保存本行", script)
        self.assertNotIn("storyboard-save", script)

        styles = self.get_text("/style.css")
        for marker in (
            ".storyboard-handle",
            ".storyboard-thumb",
            ".storyboard-status",
        ):
            self.assertIn(marker, styles)

    def test_episode_controls_shell_hooks_are_served(self):
        parser = self.shell()
        for control_id in ("episode-select", "new-episode", "library-path"):
            self.assertIn(control_id, parser.elements)
        self.assertEqual(parser.elements["episode-select"]["tag"], "select")
        self.assertEqual(parser.elements["new-episode"]["tag"], "button")
        self.assertIn("new-episode-dialog", parser.elements)
        self.assertEqual(parser.elements["new-episode-dialog"]["tag"], "dialog")
        self.assertTrue(parser.contains("new-episode-dialog", "new-episode-id"))
        self.assertTrue(parser.contains("new-episode-dialog", "new-episode-form"))

    def test_storyboard_import_shell_hooks_are_served(self):
        parser = self.shell()
        self.assertIn("open-storyboard-import", parser.elements)
        self.assertEqual(
            parser.elements["open-storyboard-import"]["tag"], "button"
        )
        self.assertTrue(
            parser.contains("script-workspace", "open-storyboard-import")
        )
        self.assertIn("storyboard-import-dialog", parser.elements)
        self.assertEqual(
            parser.elements["storyboard-import-dialog"]["tag"], "dialog"
        )
        self.assertEqual(
            parser.elements["storyboard-import-text"]["tag"], "textarea"
        )
        self.assertEqual(
            parser.elements["storyboard-import-preview"]["tag"], "button"
        )
        self.assertEqual(
            parser.elements["storyboard-import-confirm"]["tag"], "button"
        )
        self.assertIn(
            "disabled", parser.elements["storyboard-import-confirm"]["attrs"]
        )
        for child_id in (
            "storyboard-import-text",
            "storyboard-import-preview",
            "storyboard-import-confirm",
            "storyboard-import-report",
        ):
            self.assertTrue(
                parser.contains("storyboard-import-dialog", child_id), child_id
            )

    def test_episode_and_import_implementation_is_served(self):
        script = self.get_text("/app.js")
        for marker in (
            "/api/episodes",
            "/api/episodes/select",
            "/api/storyboard/import/preview",
            "/api/storyboard/import/commit",
            "active_episode",
            "library_path",
            "renderEpisodeSelect",
            "invalidateImportPreview",
            "error.status",
            "loadShots",
        ):
            self.assertIn(marker, script)
        self.assertNotIn("innerHTML", script)
        self.assertNotIn("insertAdjacentHTML", script)

        styles = self.get_text("/style.css")
        for marker in (".episode-bar", ".import-report", ".import-error"):
            self.assertIn(marker, styles)

    def test_episode_script_sidebar_shell_hooks_are_served(self):
        parser = self.shell()
        toggle = parser.elements.get("toggle-episode-script")
        self.assertIsNotNone(toggle)
        self.assertEqual(toggle["tag"], "button")
        self.assertTrue(
            parser.contains("script-workspace", "toggle-episode-script")
        )
        self.assertEqual(toggle["attrs"].get("aria-expanded"), "false")
        self.assertEqual(
            toggle["attrs"].get("aria-controls"), "episode-script-panel"
        )

        panel = parser.elements.get("episode-script-panel")
        self.assertIsNotNone(panel)
        self.assertEqual(panel["tag"], "aside")
        self.assertIn("hidden", panel["attrs"])
        self.assertTrue(
            parser.contains("episode-script-panel", "episode-script-text")
        )
        self.assertTrue(
            parser.contains("episode-script-panel", "episode-script-file")
        )
        self.assertEqual(
            parser.elements["episode-script-text"]["tag"], "textarea"
        )
        script_file = parser.elements["episode-script-file"]
        self.assertEqual(script_file["tag"], "input")
        self.assertEqual(script_file["attrs"].get("type"), "file")
        self.assertIn(".txt", script_file["attrs"].get("accept", ""))
        self.assertIn(".md", script_file["attrs"].get("accept", ""))

        script = self.get_text("/app.js")
        for marker in (
            "/api/episodes/script",
            "episodeScriptText",
            "episodeScriptSnapshot",
            "scheduleEpisodeScriptSave",
            "flushEpisodeScript",
            "file.text()",
            "\\ufeff",
            "scriptSaveSeq",
            "scriptSaveChain",
            "currentProjectKey",
        ):
            self.assertIn(marker, script)

        styles = self.get_text("/style.css")
        for marker in (
            ".episode-script-panel",
            '#script-workspace[data-script-open="true"]',
            ".episode-script-file",
        ):
            self.assertIn(marker, styles)

    def test_storyboard_file_import_shell_hooks_are_served(self):
        parser = self.shell()
        file_input = parser.elements.get("storyboard-import-file")
        self.assertIsNotNone(file_input)
        self.assertEqual(file_input["tag"], "input")
        self.assertEqual(file_input["attrs"].get("type"), "file")
        accept = file_input["attrs"].get("accept", "")
        for suffix in (".xlsx", ".csv", ".tsv", ".txt", ".md"):
            self.assertIn(suffix, accept)
        self.assertTrue(
            parser.contains("storyboard-import-dialog", "storyboard-import-file")
        )

        script = self.get_text("/app.js")
        for marker in (
            "storyboardImportFile",
            "FileReader",
            "readAsDataURL",
            "700 * 1024",
            "file_base64",
            "filename",
            "importPreviewSeq",
            "importPreviewMatchesCurrent",
            "invalidateImportPreview",
            "captureImportPreviewPayload",
        ):
            self.assertIn(marker, script)

    def test_csv_export_and_print_shell_hooks_are_served(self):
        parser = self.shell()
        export = parser.elements.get("export-storyboard-csv")
        self.assertIsNotNone(export)
        self.assertEqual(export["tag"], "a")
        self.assertEqual(
            export["attrs"].get("href"), "/api/storyboard/export.csv"
        )
        self.assertTrue(
            parser.contains("script-workspace", "export-storyboard-csv")
        )

        print_button = parser.elements.get("print-storyboard")
        self.assertIsNotNone(print_button)
        self.assertEqual(print_button["tag"], "button")
        self.assertTrue(parser.contains("script-workspace", "print-storyboard"))

        view = parser.elements.get("storyboard-print-view")
        self.assertIsNotNone(view)
        self.assertIn("hidden", view["attrs"])
        for child_id in (
            "storyboard-print-body",
            "storyboard-print-meta",
            "print-storyboard-run",
            "close-storyboard-print",
        ):
            self.assertTrue(
                parser.contains("storyboard-print-view", child_id), child_id
            )
        self.assertEqual(
            parser.elements["storyboard-print-body"]["tag"], "tbody"
        )

        script = self.get_text("/app.js")
        for marker in (
            "renderStoryboardPrint",
            "storyboardPrintBody",
            "window.print()",
            "thumbnail_url",
            "printStoryboardRun",
        ):
            self.assertIn(marker, script)
        self.assertNotIn("innerHTML", script)

        styles = self.get_text("/style.css")
        for marker in (
            "#storyboard-print-view",
            "@media print",
            "table-header-group",
            "overflow: visible",
        ):
            self.assertIn(marker, styles)

    def test_archive_and_export_shell_hooks_are_served(self):
        parser = self.shell()

        for panel_id, button_id in (
            ("image-workspace", "open-image-archive"),
            ("video-workspace", "open-video-archive"),
        ):
            self.assertIn(button_id, parser.elements)
            self.assertEqual(parser.elements[button_id]["tag"], "button")
            self.assertTrue(parser.contains(panel_id, button_id))

        dialog = parser.elements.get("archive-dialog")
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog["tag"], "dialog")
        for child_id in (
            "archive-context",
            "archive-files",
            "archive-dropzone",
            "archive-source",
            "archive-warning",
            "archive-list",
            "archive-inbox-list",
        ):
            self.assertTrue(
                parser.contains("archive-dialog", child_id), child_id
            )
        files = parser.elements["archive-files"]
        self.assertEqual(files["tag"], "input")
        self.assertIn("multiple", files["attrs"])
        quick_sources = {
            node["attrs"].get("data-archive-source")
            for node in parser.all
            if node["attrs"].get("data-archive-source")
        }
        self.assertEqual(
            quick_sources, {"MJ", "即梦", "可灵", "Runway", "ComfyUI"}
        )

        self.assertTrue(parser.contains("delivery-workspace", "export-davinci"))
        self.assertEqual(
            parser.elements["export-davinci"]["tag"], "button"
        )
        self.assertTrue(
            parser.contains("delivery-workspace", "davinci-export-report")
        )
        self.assertTrue(
            parser.contains("delivery-workspace", "snapshot-delivery")
        )

    def test_archive_source_tool_is_optional_with_80_char_cap(self):
        parser = self.shell()
        source = parser.elements.get("archive-source")
        self.assertIsNotNone(source)
        self.assertEqual(source["attrs"].get("maxlength"), "80")

        script = self.get_text("/app.js")
        self.assertNotIn("移动收件箱素材需要来源工具", script)
        self.assertNotIn("再移动收件箱素材", script)
        self.assertIn(
            'if (sourceTool) query.set("source_tool", sourceTool);', script
        )
        self.assertIn("if (sourceTool) body.source_tool = sourceTool;", script)

    def test_storyboard_thumbnails_refresh_on_entering_script(self):
        script = self.get_text("/app.js")
        start = script.index("function setWorkspace(name)")
        end = script.index("async function api(", start)
        workspace_body = script[start:end]
        self.assertIn('workspace === "script"', workspace_body)
        self.assertIn("refreshStoryboardThumbnails", workspace_body)

        start = script.index("async function refreshStoryboardThumbnails")
        end = script.index("async function loadShots", start)
        merge_body = script[start:end]
        for marker in (
            "capturedProject",
            "capturedEpisode",
            "thumbnailRefreshSeq",
            'api("/api/shots")',
            "thumbnail_url",
            "storyboard-thumb",
        ):
            self.assertIn(marker, merge_body)
        self.assertNotIn("renderStoryboard()", merge_body)
        self.assertNotIn("loadShots()", merge_body)

    def test_pdf_export_and_markdown_script_preview_shell_hooks(self):
        html = self.get_text("/")
        parser = self.shell()

        self.assertRegex(html, r'id="print-storyboard"[^>]*>PDF 预览<')
        self.assertRegex(html, r'id="print-storyboard-run"[^>]*>导出 PDF<')

        print_view = parser.elements["storyboard-print-view"]
        self.assertEqual(
            print_view["attrs"].get("aria-label"), "分镜 PDF 预览"
        )
        self.assertRegex(
            html,
            re.compile(
                r'<section id="storyboard-print-view"[^>]*'
                r'aria-label="分镜 PDF 预览"[^>]*>.*?<h2>分镜 PDF 预览</h2>',
                re.S,
            ),
        )

        panel = parser.elements["episode-script-panel"]
        self.assertEqual(panel["attrs"].get("data-script-mode"), "edit")
        for element_id in (
            "episode-script-edit-toggle",
            "episode-script-preview-toggle",
            "episode-script-preview",
        ):
            self.assertIn(element_id, parser.elements)
            self.assertTrue(
                parser.contains("episode-script-panel", element_id), element_id
            )
        self.assertEqual(
            parser.elements["episode-script-preview"]["attrs"].get("aria-label"),
            "剧本预览",
        )
        self.assertNotEqual(
            parser.elements["episode-script-preview"]["tag"], "textarea"
        )

        script = self.get_text("/app.js")
        for marker in (
            "renderMarkdownInto",
            "renderEpisodeScriptPreview",
            "setEpisodeScriptMode",
            "appendMarkdownInline",
            "MARKDOWN_LIMITS",
            "episodeScriptPreview",
            "sanitizePrintTitle",
            "storyboardPrintTitle",
            "waitForPrintImages",
            "restoreStoryboardPrintTitle",
            "afterprint",
            "window.print()",
        ):
            self.assertIn(marker, script)
        self.assertNotIn("innerHTML", script)
        self.assertNotIn("insertAdjacentHTML", script)

        start = script.index("function appendMarkdownInline")
        end = script.index("function renderEpisodeScriptPreview", start)
        renderer = script[start:end]
        for forbidden in ('el("a"', 'el("img"', 'setAttribute("href"', ".src ="):
            self.assertNotIn(forbidden, renderer)

        styles = self.get_text("/style.css")
        for marker in (
            ".episode-script-modes",
            ".episode-script-preview",
            '[data-script-mode="preview"]',
        ):
            self.assertIn(marker, styles)

    def test_archive_and_export_implementation_is_served(self):
        script = self.get_text("/app.js")
        for marker in (
            "/api/archive?",
            "/api/archive/upload?",
            "/api/archive/inbox",
            "/api/delivery/export",
            "application/octet-stream",
            "archiveTarget",
            "archiveSeq",
            "source_tool",
            "original_filename",
            "output_path",
            "packaged_count",
            "missing_count",
        ):
            self.assertIn(marker, script)

        styles = self.get_text("/style.css")
        for marker in (
            ".archive-dropzone",
            ".archive-source-tags",
            ".archive-list",
            ".archive-inbox-list",
            ".davinci-report",
        ):
            self.assertIn(marker, styles)

    def test_header_grid_centers_library_path_and_ellipsizes_title(self):
        styles = self.get_text("/style.css")
        masthead = re.search(r"\.masthead\s*\{([^}]*)\}", styles)
        self.assertIsNotNone(masthead)
        body = masthead.group(1)
        self.assertIn("display: grid", body)
        self.assertRegex(
            body,
            r"grid-template-columns:\s*minmax\(0,\s*1fr\)\s+auto\s+"
            r"minmax\(0,\s*1fr\)",
        )
        self.assertRegex(
            styles,
            re.compile(
                r"@media \(max-width:\s*900px\).*?\.masthead\s*\{"
                r"[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)",
                re.S,
            ),
        )

        library = re.search(r"\.library-path\s*\{([^}]*)\}", styles)
        self.assertIsNotNone(library)
        library_body = library.group(1)
        for declaration in (
            "max-width:", "overflow: hidden", "text-overflow: ellipsis",
            "white-space: nowrap", "justify-self: center",
        ):
            self.assertIn(declaration, library_body)

        parser = self.shell()
        self.assertEqual(parser.elements["masthead"]["tag"], "header")
        self.assertIn("masthead", parser.elements["library-path"]["ancestors"])
        html = self.get_text("/")
        self.assertRegex(
            html, r'id="library-path"[^>]*title=""'
        )
        script = self.get_text("/app.js")
        self.assertIn("els.libraryPath.title = library;", script)

    def test_storyboard_total_uses_stable_bold_children_from_drafts(self):
        parser = self.shell()
        total = parser.elements["storyboard-total"]
        self.assertEqual(total["tag"], "p")
        html = self.get_text("/")
        self.assertRegex(
            html,
            re.compile(
                r'<p id="storyboard-total"[^>]*>.*?'
                r"<strong[^>]*data-storyboard-total=\"shots\"[^>]*>0</strong>\s*镜"
                r".*?计划\s*<strong[^>]*data-storyboard-total=\"planned\""
                r"[^>]*>0</strong>s.*?待补\s*<strong"
                r"[^>]*data-storyboard-total=\"missing\"[^>]*>0</strong>"
                r".*?</p>",
                re.S,
            ),
        )
        self.assertRegex(
            html,
            re.compile(
                r'<span class="storyboard-total-item">计划\s*'
                r'<strong[^>]*data-storyboard-total="planned"[^>]*>0</strong>s'
                r"</span>"
            ),
        )
        self.assertRegex(
            html,
            re.compile(
                r'<span class="storyboard-total-item">待补\s*'
                r'<strong[^>]*data-storyboard-total="missing"[^>]*>0</strong>'
                r"</span>"
            ),
        )

        styles = self.get_text("/style.css")
        self.assertRegex(styles, r"\.storyboard-total\s*\{[^}]*display:\s*flex")
        self.assertRegex(
            styles, r"\.storyboard-total strong\s*\{[^}]*font-weight:\s*600"
        )
        self.assertRegex(
            styles, r"\.storyboard-total strong\s*\{[^}]*color:\s*var\(--text\)"
        )

        script = self.get_text("/app.js")
        start = script.index("function updateStoryboardTotal()")
        end = script.index("function updateStoryboardHighlight", start)
        updater = script[start:end]
        for marker in (
            "state.storyboardDrafts",
            'querySelectorAll("[data-storyboard-total]")',
            "textContent = String(value)",
        ):
            self.assertIn(marker, updater)
        self.assertNotIn("els.storyboardTotal.textContent =", updater)

    def test_duration_cell_wheel_clamps_and_dispatches_input(self):
        script = self.get_text("/app.js")
        start = script.index('const duration = el("input");')
        end = script.index("const narrationCell", start)
        duration = script[start:end]
        for marker in (
            'duration.addEventListener(',
            '"wheel"',
            "{ passive: false }",
            "event.ctrlKey || event.metaKey",
            "event.deltaY",
            "event.preventDefault()",
            "Math.min(",
            "3600",
            "Math.max(1",
            'new Event("input"',
            "bubbles: true",
            "duration.dispatchEvent",
            "duration.value.trim()",
        ):
            self.assertIn(marker, duration)
        self.assertRegex(
            duration,
            re.compile(
                r"const base = Number\.isFinite\(current\)"
                r"\s*\?\s*Math\.trunc\(current\)\s*:\s*0;"
            ),
        )

    def test_export_storyboard_pdf_guards_reentry_and_restores_title(self):
        script = self.get_text("/app.js")
        self.assertIn("let storyboardPrintBusy = false;", script)

        start = script.index("async function exportStoryboardPdf()")
        end = script.index("function closeStoryboardPrint()", start)
        exporter = script[start:end]
        for marker in (
            "if (storyboardPrintBusy) return;",
            "storyboardPrintBusy = true;",
            "await waitForPrintImages()",
            "els.storyboardPrintView.hidden",
            "if (!storyboardPrintTitleActive)",
            "storyboardPrintTitleBefore = document.title;",
            "document.title = storyboardPrintTitle();",
            "window.print()",
            "finally",
            "storyboardPrintBusy = false;",
            "restoreStoryboardPrintTitle();",
        ):
            self.assertIn(marker, exporter)
        self.assertEqual(exporter.count("window.print()"), 1)
        self.assertGreaterEqual(
            exporter.count("els.storyboardPrintView.hidden"), 2
        )

        start = script.index("function restoreStoryboardPrintTitle()")
        end = script.index("function waitForPrintImages()", start)
        restore = script[start:end]
        for marker in (
            "if (!storyboardPrintTitleActive) return;",
            "const previousTitle = storyboardPrintTitleBefore;",
            'storyboardPrintTitleBefore = "";',
            "document.title = previousTitle;",
        ):
            self.assertIn(marker, restore)

    def test_script_footer_duplicate_go_to_image_is_removed(self):
        html = self.get_text("/")
        self.assertNotIn("去生图", html)
        self.assertEqual(html.count('data-workspace-target="image"'), 1)

        parser = self.shell()
        image_buttons = [
            button for button in parser.workspace_buttons
            if button["target"] == "image"
        ]
        self.assertEqual(len(image_buttons), 1)
        self.assertIn("workspace-nav", image_buttons[0]["ancestors"])
        self.assertNotIn("script-workspace", image_buttons[0]["ancestors"])

    def test_public_assets_sidebar_and_scoped_list_markers(self):
        parser = self.shell()
        panel = parser.elements.get("public-assets-panel")
        self.assertIsNotNone(panel)
        self.assertEqual(panel["tag"], "aside")
        self.assertIn("hidden", panel["attrs"])
        self.assertEqual(panel["attrs"].get("aria-label"), "分镜资产")
        self.assertTrue(
            parser.contains("public-assets-panel", "public-asset-list")
        )
        self.assertEqual(
            parser.elements["public-asset-list"]["tag"], "ul"
        )

        toggle = parser.elements.get("toggle-public-assets")
        self.assertIsNotNone(toggle)
        self.assertEqual(toggle["tag"], "button")
        self.assertEqual(toggle["attrs"].get("aria-expanded"), "false")
        self.assertEqual(
            toggle["attrs"].get("aria-controls"), "public-assets-panel"
        )
        self.assertTrue(
            parser.contains("script-workspace", "toggle-public-assets")
        )

        styles = self.get_text("/style.css")
        self.assertRegex(
            styles,
            r'#script-workspace\[data-assets-open="true"\]\s*\{'
            r"[^}]*display:\s*grid",
        )
        self.assertRegex(
            styles,
            r'#script-workspace\[data-assets-open="true"\]\s*\{'
            r"[^}]*grid-template-columns:",
        )
        self.assertRegex(
            styles,
            r"\.episode-script-preview\s+ul\s*\{[^}]*"
            r"list-style(?:-type)?:\s*disc",
        )
        self.assertRegex(
            styles,
            r"\.episode-script-preview\s+ol\s*\{[^}]*"
            r"list-style(?:-type)?:\s*decimal",
        )
        self.assertRegex(
            styles,
            r"\.episode-script-preview\s+li\s*\{[^}]*"
            r"display:\s*list-item",
        )

    def test_public_image_workspace_split_contract(self):
        parser = self.shell()

        legacy = parser.elements.get("image-legacy")
        self.assertIsNotNone(legacy)
        self.assertIn("hidden", legacy["attrs"])
        self.assertTrue(parser.contains("image-workspace", "image-legacy"))
        for old_id in (
            "image-shot-label",
            "image-shot-description",
            "draft-fields",
            "draft-prompt",
            "prompt-editor",
            "image-actual-refs",
            "image-fork-btn",
            "open-asset-dialog",
            "open-image-archive",
        ):
            self.assertTrue(
                parser.contains("image-legacy", old_id), old_id
            )

        split = parser.elements.get("image-split")
        self.assertIsNotNone(split)
        self.assertTrue(parser.contains("image-workspace", "image-split"))

        tabs = [
            node for node in parser.all
            if node["attrs"].get("data-image-tab")
        ]
        self.assertEqual(
            [tab["attrs"].get("data-image-tab") for tab in tabs],
            ["public", "shot"],
        )
        self.assertEqual(tabs[0]["attrs"].get("aria-selected"), "true")
        self.assertEqual(tabs[1]["attrs"].get("aria-selected"), "false")
        self.assertNotIn("hidden", parser.elements["image-panel-public"]["attrs"])
        self.assertIn("hidden", parser.elements["image-panel-shot"]["attrs"])

        for child_id in (
            "image-public-sidebar",
            "image-public-controls",
            "image-public-status",
            "image-asset-filter",
            "image-asset-form",
            "image-asset-category",
            "image-asset-name",
            "image-asset-fields",
            "image-asset-cancel",
            "image-public-gallery",
            "image-gallery-grid",
            "image-gallery-empty",
            "image-gallery-count",
            "image-stage",
            "image-generation-prompt",
            "image-details-generate",
            "image-upload-files",
            "image-upload-pick",
            "image-upload-status",
            "image-task-block",
            "image-task-list",
            "image-task-count",
            "image-task-empty",
            "image-public-stage",
            "image-detail-back",
            "image-owner-name",
            "image-owner-status",
            "image-owner-description",
            "image-stage-status",
            "image-candidate-grid",
            "image-candidate-count",
            "image-candidate-empty",
            "image-details-empty",
            "image-details-fields",
            "image-details-preview",
            "image-details-path",
            "image-details-state",
            "image-details-select",
            "image-details-save-state",
            "image-details-prompt",
            "image-details-revision",
            "image-details-copy-prompt",
            "image-shot-sidebar",
            "image-shot-stage",
            "image-shot-context-description",
            "image-shot-context-size",
            "image-shot-context-move",
            "image-shot-context-duration",
            "image-shot-context-characters",
            "image-shot-context-scene",
            "image-shot-context-narration",
            "image-shot-context-audio",
            "image-shot-context-notes",
            "image-shot-public-assets",
            "image-shot-ref-list",
            "image-shot-pool",
            "image-shot-pool-filter",
            "image-shot-pool-items",
            "image-shot-pool-count",
            "image-shot-pool-empty",
        ):
            self.assertTrue(
                parser.contains("image-panel-public", child_id), child_id
            )
        for removed in (
            "image-asset-list",
            "image-upload-block",
            "image-upload-dropzone",
            "image-upload-source",
            "image-upload-tags",
            "image-details-source",
            "image-details-copy-instruction",
        ):
            self.assertNotIn(removed, parser.elements, removed)

        upload = parser.elements["image-upload-files"]
        self.assertEqual(upload["tag"], "input")
        self.assertEqual(upload["attrs"].get("type"), "file")
        self.assertIn("multiple", upload["attrs"])
        self.assertIn("hidden", upload["attrs"])
        self.assertEqual(upload["attrs"].get("accept"), "image/*")

        category_nodes = [
            node for node in parser.all
            if node["attrs"].get("data-image-category")
        ]
        self.assertEqual(
            {
                node["attrs"].get("data-image-category")
                for node in category_nodes
            },
            {"character", "scene", "prop"},
        )
        self.assertTrue(
            all(node["tag"] == "button" for node in category_nodes)
        )
        self.assertEqual(
            {
                node["attrs"].get("data-image-category-count")
                for node in parser.all
                if node["attrs"].get("data-image-category-count")
            },
            {"character", "scene", "prop"},
        )

        lightbox = parser.elements.get("image-lightbox")
        self.assertIsNotNone(lightbox)
        self.assertEqual(lightbox["tag"], "dialog")
        self.assertTrue(
            parser.contains("image-lightbox", "image-lightbox-image")
        )

        sources = [
            node["attrs"].get("src") for node in parser.all
            if node["tag"] == "script"
        ]
        self.assertIn("/image-workspace.js", sources)
        self.assertIn("/app.js", sources)
        self.assertLess(
            sources.index("/image-workspace.js"), sources.index("/app.js")
        )

        styles = self.get_text("/style.css")
        self.assertRegex(
            styles,
            r"\.image-split-grid\s*\{[^}]*grid-template-columns:\s*"
            r"210px\s+minmax\(0,\s*1fr\)\s+360px",
        )
        self.assertRegex(
            styles,
            r'body\[data-workspace="image"\]\s+\.workbench\s*\{'
            r"[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)",
        )
        self.assertRegex(
            styles,
            r'body\[data-workspace="image"\]\s+\.column-left\s*\{'
            r"[^}]*display:\s*none",
        )
        self.assertRegex(
            styles,
            r'body\[data-workspace="image"\]\s+\.column-right\s*\{'
            r"[^}]*display:\s*none",
        )

        script = self.get_text("/app.js")
        for marker in (
            "DramaCanvasImageWorkspace",
            "imageWorkspace.open()",
            "imageWorkspace.flush()",
            "invalidatePublicAssetsSidebar",
        ):
            self.assertIn(marker, script)

        image_script = self.get_text("/image-workspace.js")
        for marker in (
            "/api/public-assets",
            "/api/public-assets/images",
            "/api/public-assets/create",
            "/api/public-assets/extract",
            "/api/public-assets/patch",
            "/api/public-assets/select",
            "/api/public-assets/inbox",
            "/api/public-assets/image",
            "/api/public-assets/upload",
            "/api/inbox",
            "X-Canvas-Token",
            "ensureSession",
            "requestEpoch",
            "flushPending",
            "buildInstructionText",
            "Escape",
            "navigator.clipboard",
            "data-image-candidate-id",
            "data-image-category",
        ):
            self.assertIn(marker, image_script)
        self.assertNotIn("innerHTML", image_script)

    def test_image_workspace_reference_order_uses_latest_draft(self):
        script = self.get_text("/image-workspace.js")
        for marker in (
            "async moveShotReference(",
            "async addShotReference(",
            "async persistDraftReferences(",
            "data-image-ref-move",
            "data-image-ref-id",
            "data-image-ref-add",
            "/api/draft",
            "latestDraftTake(",
        ):
            self.assertIn(marker, script)
        self.assertNotIn("shot.references", script)

    def test_image_workspace_compact_workspace_contract(self):
        parser = self.shell()
        order = {
            node["id"]: index
            for index, node in enumerate(parser.all)
            if node["id"]
        }
        self.assertTrue(
            parser.contains("image-shot-stage", "image-shot-context")
        )
        for child_id in (
            "image-shot-context-description",
            "image-shot-context-size",
            "image-shot-context-move",
            "image-shot-context-duration",
            "image-shot-context-characters",
            "image-shot-context-scene",
            "image-shot-context-narration",
            "image-shot-context-audio",
            "image-shot-context-notes",
        ):
            self.assertTrue(
                parser.contains("image-shot-context", child_id), child_id
            )
        self.assertLess(
            order["image-shot-context"],
            order["image-generation-section"],
        )
        self.assertLess(
            order["image-generation-section"],
            order["image-output-gallery"],
        )

        for child_id in (
            "image-generation-prompt",
            "image-details-generate",
            "image-upload-files",
            "image-upload-pick",
            "image-upload-status",
            "image-task-block",
            "image-task-pending",
            "image-task-list",
            "image-task-count",
            "image-task-empty",
            "image-shot-pool",
        ):
            self.assertTrue(
                parser.contains("image-generation-section", child_id),
                child_id,
            )
        self.assertTrue(
            parser.contains("image-shot-pool", "image-shot-pool-filter")
        )
        for child_id in (
            "image-candidate-grid",
            "image-candidate-count",
            "image-candidate-empty",
            "image-shot-ref-list",
        ):
            self.assertTrue(
                parser.contains("image-output-gallery", child_id), child_id
            )
        for removed in (
            "image-upload-block",
            "image-upload-dropzone",
            "image-upload-source",
            "image-upload-tags",
            "image-details-source",
            "image-details-copy-instruction",
        ):
            self.assertNotIn(removed, parser.elements, removed)

        self.assertNotIn("image-inbox", parser.elements)

        self.assertNotIn("image-details-copy", parser.elements)
        self.assertEqual(
            parser.elements["image-details-copy-prompt"]["attrs"].get(
                "aria-label"
            ),
            "复制原提示词",
        )

        styles = self.get_text("/style.css")
        self.assertRegex(
            styles,
            r"\.image-shot-context-inline dd\s*\{[^}]*display:\s*flex",
        )
        self.assertRegex(
            styles,
            r"#image-workspace\s+\.image-generation-block\s*\{",
        )
        self.assertRegex(
            styles,
            r"#image-workspace\s+\.image-task-list\s*\{[^}]*display:\s*flex",
        )
        self.assertRegex(
            styles,
            r"\.image-details-thumb img\s*\{[^}]*cursor:\s*zoom-in",
        )

        script = self.get_text("/image-workspace.js")
        for marker in (
            "shotMetaParts",
            "shotDurationLabel",
            "image-generation-prompt",
            "image-task-list",
            "image-shot-pool",
            "image-details-copy-prompt",
            "data-image-pool-category",
            "image-shot-context-meta",
            "reference.relative_path",
            "safeMediaUrl(reference.thumbnail_url)",
        ):
            self.assertIn(marker, script)
        self.assertNotIn("共 ${this.images.length} 张图片。", script)
        self.assertNotIn("image-upload-tags", script)

    def test_image_workspace_shared_panel_and_shot_mode_contract(self):
        parser = self.shell()
        panel = parser.elements["image-panel-public"]
        self.assertEqual(panel["attrs"].get("data-mode"), "public")
        self.assertNotIn("hidden", panel["attrs"])
        self.assertIn("hidden", parser.elements["image-panel-shot"]["attrs"])

        for child_id in (
            "image-shot-sidebar",
            "image-shot-stage",
            "image-shot-context-description",
            "image-shot-public-assets",
            "image-details-fields",
        ):
            self.assertTrue(
                parser.contains("image-panel-public", child_id), child_id
            )

        styles = self.get_text("/style.css")
        self.assertIn(
            '#image-panel-public[data-mode="shot"] '
            '[data-image-mode-block="public"]',
            styles,
        )

        script = self.get_text("/image-workspace.js")
        for marker in (
            "/api/shot/images",
            "/api/shot/image/select",
            "/api/archive/upload",
            "/api/archive/inbox",
            "shotContext",
            "refreshShotContext",
            'this.els.panelPublic.dataset.mode = mode',
            'aria-labelledby',
        ):
            self.assertIn(marker, script)

        app_script = self.get_text("/app.js")
        for marker in (
            "shotContext: () => (",
            "selectShot: (shotId) => selectShot(shotId)",
            "refreshShot: () => loadShots()",
            'imageIntendedMode = "shot"',
        ):
            self.assertIn(marker, app_script)

    def test_public_asset_gallery_and_manual_task_controls_contract(self):
        parser = self.shell()
        panel = parser.elements["image-panel-public"]
        self.assertEqual(panel["attrs"].get("data-view"), "gallery")
        self.assertEqual(panel["attrs"].get("data-mode"), "public")

        for child_id in (
            "image-public-gallery",
            "image-gallery-grid",
            "image-gallery-empty",
            "image-gallery-count",
            "image-public-sidebar",
            "image-asset-filter",
            "image-asset-form",
            "image-asset-category",
            "image-asset-name",
            "image-asset-fields",
            "image-asset-cancel",
            "image-detail-back",
            "image-generation-prompt",
            "image-details-prompt",
            "image-details-generate",
            "image-details-next-version",
            "image-details-revision",
            "image-details-copy-prompt",
            "image-upload-files",
            "image-upload-pick",
            "image-task-block",
            "image-task-pending",
            "image-task-list",
            "image-task-count",
            "image-task-empty",
            "image-shot-pool",
            "image-shot-pool-filter",
        ):
            self.assertTrue(
                parser.contains("image-panel-public", child_id), child_id
            )
        for removed in (
            "image-asset-list",
            "image-asset-new",
            "image-asset-extract",
            "image-upload-block",
            "image-upload-dropzone",
            "image-upload-source",
            "image-upload-tags",
            "image-details-source",
            "image-details-copy-instruction",
        ):
            self.assertNotIn(removed, parser.elements, removed)
        self.assertIn("hidden", parser.elements["image-asset-form"]["attrs"])
        self.assertIn("hidden", parser.elements["image-task-block"]["attrs"])
        self.assertIn("hidden", parser.elements["image-task-pending"]["attrs"])
        page = self.get_text("/")
        self.assertIn("待出图", page)
        self.assertIn("收起", page)
        script = self.get_text("/image-workspace.js")
        for label in ("复制指令", "取消"):
            self.assertIn(label, script)
        for marker in (
            "image-gallery-create",
            "data-image-create",
            "image-asset-fields",
            "data-image-template-field",
            "renderAssetFormFields",
            "assetTemplateFields",
            "this.els.taskBlock.hidden = !open;",
            "this.els.taskPending.hidden = !hasTasks || open;",
            "const open = hasTasks && this.taskStripOpen;",
        ):
            self.assertIn(marker, script, marker)
        scope_start = page.index('id="image-workspace"')
        scope_end = page.index('id="delivery-workspace"', scope_start)
        self.assertNotIn("拖入图片", self.get_text("/").split('id="image-workspace"', 1)[1].split('id="video-workspace"', 1)[0])
        for label in ("按意见生下一版", "生成图片"):
            self.assertIn(label, page)

        category_nodes = [
            node for node in parser.all
            if node["attrs"].get("data-image-category")
        ]
        self.assertEqual(
            {
                node["attrs"].get("data-image-category")
                for node in category_nodes
            },
            {"character", "scene", "prop"},
        )
        self.assertTrue(
            all(node["tag"] == "button" for node in category_nodes)
        )
        counts = {
            node["attrs"].get("data-image-category-count")
            for node in parser.all
            if node["attrs"].get("data-image-category-count")
        }
        self.assertEqual(counts, {"character", "scene", "prop"})
        pool_categories = {
            node["attrs"].get("data-image-pool-category")
            for node in parser.all
            if node["attrs"].get("data-image-pool-category")
        }
        self.assertEqual(
            pool_categories, {"all", "character", "scene", "prop"}
        )
        self.assertEqual(
            parser.elements["image-details-generate"]["tag"], "button"
        )
        self.assertEqual(
            parser.elements["image-details-next-version"]["tag"], "button"
        )
        upload = parser.elements["image-upload-files"]
        self.assertEqual(upload["tag"], "input")
        self.assertEqual(upload["attrs"].get("type"), "file")
        self.assertIn("multiple", upload["attrs"])

        styles = self.get_text("/style.css")
        self.assertRegex(
            styles,
            r"\.image-split-grid\s*\{[^}]*grid-template-columns:\s*"
            r"210px\s+minmax\(0,\s*1fr\)\s+360px",
        )
        self.assertIn("#image-workspace .image-gallery-grid", styles)
        self.assertIn(
            '#image-panel-public[data-view="gallery"]', styles
        )

        script = self.get_text("/image-workspace.js")
        for marker in (
            "/api/generation-tasks",
            "/complete",
            "/cancel",
            '"target_type"',
            '"shot_ref"',
            '"public_asset"',
            '"status"',
            '"pending"',
            "handoff_text",
            "FormData",
            'append("file"',
            "data-image-task-copy",
            "data-image-task-complete",
            "data-image-task-cancel",
            "showGallery",
            "loadTasks",
            "createGenerationTask",
            "completeTaskFile",
            "cancelGenerationTask",
            "image-shot-pool",
            "data-image-pool-category",
        ):
            self.assertIn(marker, script, marker)
        self.assertNotIn("拖入图片", script)
        self.assertNotIn("uploadDropzone", script)
        self.assertNotIn("uploadSource", script)
        self.assertNotIn("image-details-source", script)

    def test_image_shot_layout_and_pool_count_regression(self):
        rules = css_rules(self.get_text("/style.css"))

        def find(selector):
            return [
                rule for rule in rules
                if " ".join(rule["prelude"].split()) == selector
            ]

        public_pool = find(
            '#image-panel-public[data-mode="public"] #image-shot-pool'
        )
        self.assertEqual(len(public_pool), 1)
        self.assertEqual(
            css_property(public_pool[0]["body"], "display"), "none"
        )

        sidebar = find("#image-workspace #image-shot-sidebar")
        self.assertEqual(len(sidebar), 1)
        sidebar_body = sidebar[0]["body"]
        self.assertEqual(css_property(sidebar_body, "width"), "100%")
        self.assertEqual(
            css_property(sidebar_body, "box-sizing"), "border-box"
        )
        self.assertNotIn("200px", sidebar_body)

        task_head = find("#image-workspace .image-task-head")
        self.assertEqual(len(task_head), 1)
        self.assertIn(
            css_property(task_head[0]["body"], "display"),
            {"flex", "inline-flex"},
        )
        self.assertIsNotNone(css_property(task_head[0]["body"], "gap"))

        parser = self.shell()
        context = parser.elements["image-shot-context"]
        self.assertEqual(context["tag"], "dl")
        self.assertNotIn("hidden", context["attrs"])
        for field in (
            "image-shot-context-description",
            "image-shot-context-size",
            "image-shot-context-move",
            "image-shot-context-duration",
            "image-shot-context-characters",
            "image-shot-context-scene",
            "image-shot-context-narration",
            "image-shot-context-audio",
            "image-shot-context-notes",
        ):
            self.assertEqual(parser.elements[field]["attrs"].get("id"), field)

        script = self.get_text("/image-workspace.js")
        self.assertIn('getElementById("image-shot-context")', script)
        self.assertIn("context.hidden = false;", script)
        self.assertIn(
            'element.textContent = asText(value) || "—";', script
        )
        self.assertIn(
            "const totalCount = stale ? 0 : this.shotPoolAssets.length;",
            script,
        )
        self.assertIn("`已选 ${selectedCount} / 共 ${totalCount}`", script)

    def test_image_workspace_script_is_served_as_javascript(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", "/image-workspace.js")
            response = conn.getresponse()
            body = response.read()
        finally:
            conn.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(
            response.getheader("Content-Type"),
            "text/javascript; charset=utf-8",
        )
        script = body.decode("utf-8")
        self.assertIn("DramaCanvasImageWorkspace", script)


if __name__ == "__main__":
    unittest.main()
