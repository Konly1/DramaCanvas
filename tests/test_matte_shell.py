"""Matte shell regression: flat CSS, neutral palette, no filler copy."""

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
FILLER = (
    "表格列出当前项目全部镜头",
    "下一步：在生图页整理当前草稿的有序参考图",
    "只用本地已准备好的草稿与已登记素材",
    "当前预览是已附加版本",
    "参考图有序保存到当前草稿",
    "以下为现有本地交付计划与快照",
    "缺失项来自当前交付接口",
    "同一项目内已登记素材",
    "只登记项目目录内已有的相对路径",
    "素材先登记，才能被引用或附加",
    "只写入本地归档副本",
    "图片归档只移动图片，视频归档只移动视频",
    "每行使用竖线、全角竖线或制表符分隔",
    "按需检查相邻两镜的当前剪辑选择",
    "只列出项目索引中可用的视频",
    "不会复制或上传任何媒体文件",
)
DECORATION_TOKENS = (
    "gradient(",
    "box-shadow",
    "text-shadow",
    "drop-shadow",
    "backdrop",
    "filter:",
    "background-image",
)
ID_HOOKS = (
    "project-name",
    "episode-select",
    "new-episode",
    "library-path",
    "workspace-nav",
    "workspace-shot",
    "shot-description",
    "take-video",
    "confirm-references",
    "confirm-attach",
    "seam-confirm",
    "snapshot-delivery",
)


class ShellCopyParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hint_paragraphs = []
        self.buttons = []
        self._button = None

    def handle_starttag(self, tag, attrs):
        attrs = {name: value or "" for name, value in attrs}
        if tag == "p" and "hint" in attrs.get("class", "").split():
            self.hint_paragraphs.append(attrs.get("id", ""))
        if tag == "button":
            self._button = ""
            self.buttons.append(self._button)
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img",
                       "input", "link", "meta", "param", "source", "track",
                       "wbr", "button"} and self._button is not None:
            pass

    def handle_endtag(self, tag):
        if tag == "button":
            self._button = None

    def handle_data(self, data):
        if self._button is not None:
            self.buttons[-1] += data


class MatteShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = (WEB / "style.css").read_text(encoding="utf-8")
        cls.html = (WEB / "index.html").read_text(encoding="utf-8")

    def test_css_has_no_gradients_shadows_or_backdrops(self):
        lowered = self.css.lower()
        for token in DECORATION_TOKENS:
            self.assertNotIn(token, lowered, token)
        self.assertNotIn("--shadow", lowered)
        self.assertNotIn("url(", lowered)
        self.assertNotIn("box-shadow", self.html.lower())

    def test_matte_palette_uses_one_muted_accent_and_system_cjk(self):
        for color in ("#202020", "#272727", "#313131", "#444"):
            self.assertIn(color, self.css.lower(), color)
        for old in ("--teal", "--copper", "--danger", "--slate", "--ink",
                    "--paper", "--shadow", "5fb7a5", "c78a5c", "c96f62"):
            self.assertNotIn(old, self.css.lower(), old)
        self.assertEqual(self.css.count("--accent:"), 1)
        self.assertIn("system-ui", self.css)
        self.assertIn('"PingFang SC"', self.css)
        self.assertIn('"Microsoft YaHei"', self.css)
        self.assertNotIn("monospace", self.css.lower())
        self.assertNotIn("SimSun", self.css)

    def test_filler_hints_and_decorative_tags_are_gone(self):
        for phrase in FILLER:
            self.assertNotIn(phrase, self.html, phrase)
        parser = ShellCopyParser()
        parser.feed(self.html)
        parser.close()
        self.assertEqual(
            [hint for hint in parser.hint_paragraphs if not hint],
            [],
            "unneeded hint paragraph without an id",
        )
        self.assertNotIn("action-divider", self.html)
        self.assertNotIn(".action-divider", self.css)
        self.assertLessEqual(
            max(len("".join(button.split())) for button in parser.buttons), 8
        )

    def test_functional_hooks_and_attached_refs_consent_remain(self):
        for element_id in ID_HOOKS:
            self.assertIn(f'id="{element_id}"', self.html, element_id)
        self.assertIn("我已核对", self.html)
        self.assertIn("aria-live", self.html)
        self.assertIn("aria-current=\"page\"", self.html)
        self.assertIn("role=\"alert\"", self.html)
        self.assertIn('id="library-path"', self.html)
        self.assertNotIn('id="delivery-dialog"', self.html)

    def test_no_external_or_package_dependencies(self):
        for text in (self.css, self.html):
            self.assertNotIn("@import", text)
            self.assertNotIn("http://", text)
            self.assertNotIn("https://", text)
        self.assertEqual(
            re.findall(r"<script\b[^>]*>", self.html),
            [
                '<script src="/image-workspace.js" defer>',
                '<script src="/app.js" defer>',
            ],
        )
        self.assertNotIn("box-shadow", self.css)
        self.assertIsNone(re.search(r"@[a-z-]*keyframes", self.css))


if __name__ == "__main__":
    unittest.main()
