"""Focused K2 image-stage regression: director sections and task strip."""

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}


class StageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.elements = {}
        self.order = []

    def handle_starttag(self, tag, attrs):
        attrs = {name: value if value is not None else "" for name, value in attrs}
        node = {
            "tag": tag,
            "attrs": attrs,
            "id": attrs.get("id"),
            "ancestors": [item["id"] for item in self.stack if item["id"]],
        }
        self.order.append(node)
        if node["id"]:
            self.elements[node["id"]] = node
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]["tag"] == tag:
                del self.stack[index:]
                break

    def contains(self, parent_id, child_id):
        child = self.elements[child_id]
        return parent_id in child["ancestors"]

    def index(self, element_id):
        return next(
            index for index, node in enumerate(self.order)
            if node["id"] == element_id
        )


class ImageStageK2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.parser = StageParser()
        cls.parser.feed(cls.html)
        cls.script = (ROOT / "web" / "image-workspace.js").read_text(
            encoding="utf-8"
        )
        cls.styles = (ROOT / "web" / "style.css").read_text(encoding="utf-8")

    def test_full_shot_detail_card_is_always_present(self):
        stage = self.parser.elements["image-shot-stage"]
        self.assertNotIn("hidden", stage["attrs"])
        card = self.parser.elements["image-shot-context"]
        self.assertEqual(card["tag"], "dl")
        for field_id in (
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
                self.parser.contains("image-shot-context", field_id), field_id
            )
            self.assertEqual(
                self.parser.elements[field_id]["attrs"].get("id"), field_id
            )
        for marker in (
            "characters: asText(source.characters)",
            "scene: asText(source.scene)",
            "audio_bgm: asText(source.audio_bgm)",
            "notes: asText(source.notes)",
            'element.textContent = asText(value) || "—";',
            "context.hidden = false",
        ):
            self.assertIn(marker, self.script)

    def test_generation_and_output_sections(self):
        for child_id in (
            "image-shot-pool",
            "image-generation-prompt",
            "image-details-generate",
            "image-upload-files",
            "image-upload-pick",
            "image-task-block",
            "image-task-pending",
        ):
            self.assertTrue(
                self.parser.contains("image-generation-section", child_id),
                child_id,
            )
        self.assertLess(
            self.parser.index("image-shot-pool"),
            self.parser.index("image-generation-prompt"),
        )
        generate = self.parser.elements["image-details-generate"]
        self.assertEqual(generate["attrs"].get("id"), "image-details-generate")
        self.assertIn(">生成图片<", self.html)
        self.assertIn('class="image-output-title-public"', self.html)
        self.assertIn('class="image-output-title-shot"', self.html)
        self.assertTrue(
            self.parser.contains("image-output-gallery", "image-candidate-grid")
        )
        self.assertTrue(
            self.parser.contains("image-output-gallery", "image-shot-ref-list")
        )
        self.assertNotIn("image-inbox", self.parser.elements)
        for selector in (
            '#image-panel-public[data-mode="shot"] .image-output-title-shot',
            '#image-panel-public[data-mode="shot"] .image-prompt-label-shot',
        ):
            self.assertIn(selector, self.styles)

    def test_image_lightbox_exposes_explicit_dialog_role(self):
        lightbox = self.parser.elements["image-lightbox"]
        self.assertEqual(lightbox["tag"], "dialog")
        self.assertEqual(lightbox["attrs"].get("role"), "dialog")

    def test_plan_a_compact_shot_layout_contract(self):
        grid = re.search(r"\.image-split-grid\s*\{([^}]*)\}", self.styles)
        self.assertIsNotNone(grid)
        self.assertRegex(
            grid.group(1),
            r"grid-template-columns:\s*210px\s+minmax\(0,\s*1fr\)\s+360px",
        )
        self.assertIn("scrollbar-width: thin", self.styles)
        self.assertRegex(
            self.styles, r"::-webkit-scrollbar\s*\{[^}]*width:\s*6px"
        )
        self.assertRegex(
            self.styles, r"::-webkit-scrollbar\s*\{[^}]*height:\s*6px"
        )
        tabs = re.search(r"\.image-tabs\s*\{([^}]*)\}", self.styles)
        self.assertIsNotNone(tabs)
        self.assertRegex(tabs.group(1), r"max-height:\s*40px")
        self.assertRegex(
            self.styles,
            r'#image-panel-public\[data-mode="shot"\]\s+#image-shot-stage\s*\{'
            r"[^}]*order:\s*1",
        )
        self.assertRegex(
            self.styles,
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"#image-output-gallery\s*\{[^}]*order:\s*2",
        )
        self.assertRegex(
            self.styles,
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"#image-generation-section\s*\{[^}]*order:\s*3",
        )
        context = re.search(
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"#image-shot-context\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(context)
        self.assertRegex(context.group(1), r"flex-wrap:\s*wrap")
        description = re.search(
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"#image-shot-context\s+"
            r"\.image-shot-context-description\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(description)
        self.assertRegex(description.group(1), r"flex-basis:\s*100%")
        row = re.search(
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"#image-shot-context\s+"
            r"\.image-shot-context-row\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(row)
        self.assertRegex(row.group(1), r"display:\s*inline-flex")
        self.assertRegex(row.group(1), r"gap:\s*8px")
        collapsed = re.search(
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r'#image-shot-stage\[data-shot-context="collapsed"\]\s*\{([^}]*)\}',
            self.styles,
        )
        if collapsed:
            self.assertNotRegex(collapsed.group(1), r"max-height:\s*96px")
            self.assertNotRegex(collapsed.group(1), r"overflow:\s*hidden")
        self.assertRegex(
            self.styles,
            r'\[data-shot-context="collapsed"\]\s+'
            r'[^{}]*\[data-context-group="secondary"\]',
        )
        self.assertNotRegex(
            self.styles,
            r'\[data-shot-context="collapsed"\]\s+'
            r'[^{}]*\[data-empty="true"\]',
        )
        self.assertRegex(
            self.styles,
            r'\[data-shot-context="collapsed"\]\s+'
            r"\.image-shot-context-description\s+dd\s*\{[^}]*"
            r"-webkit-line-clamp:\s*2",
        )
        self.assertRegex(
            self.styles,
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"\.image-shot-detail\s+\.image-shot-context\s+dt\s*\{[^}]*"
            r"white-space:\s*nowrap",
        )
        self.assertRegex(self.styles, r"#image-shot-state::before\s*\{")

        toggle = self.parser.elements.get("image-shot-context-toggle")
        self.assertIsNotNone(toggle)
        self.assertEqual(toggle["tag"], "button")
        self.assertEqual(
            toggle["attrs"].get("aria-controls"), "image-shot-context"
        )
        self.assertEqual(toggle["attrs"].get("aria-expanded"), "false")
        groups = {
            node["attrs"].get("data-context-group")
            for node in self.parser.order
            if node["attrs"].get("data-context-group")
        }
        self.assertEqual(groups, {"core", "secondary"})
        for field_id in (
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
                self.parser.contains("image-shot-context", field_id), field_id
            )

        self.assertTrue(
            self.parser.contains("image-generation-section", "image-shot-refs")
        )
        self.assertLess(
            self.parser.index("image-task-block"),
            self.parser.index("image-shot-refs"),
        )
        self.assertLess(
            self.parser.index("image-shot-refs"),
            self.parser.index("image-prompt-row"),
        )
        refs = re.search(
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"#image-shot-refs\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(refs)
        self.assertRegex(refs.group(1), r"max-height:\s*58px")
        self.assertRegex(
            self.styles,
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"#image-shot-ref-list\s*\{[^}]*overflow-x:\s*auto",
        )
        self.assertRegex(
            self.styles,
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"\.image-shot-ref-thumb\s*\{[^}]*width:\s*36px[^}]*"
            r"height:\s*36px",
        )
        prompt_row = re.search(
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"\.image-prompt-row\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(prompt_row)
        self.assertRegex(prompt_row.group(1), r"max-height:\s*64px")
        chips = re.search(
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r"\.image-shot-pool-pick\s*\{([^}]*background:[^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(chips)
        self.assertRegex(chips.group(1), r"background:\s*#22242a")
        selected_chip = re.search(
            r'#image-panel-public\[data-mode="shot"\]\s+'
            r'\.image-shot-pool-pick\[aria-pressed="true"\]\s*'
            r"\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(selected_chip)
        self.assertRegex(selected_chip.group(1), r"background:\s*#2a2420")
        self.assertRegex(selected_chip.group(1), r"border-color:\s*#c58b60")
        self.assertRegex(selected_chip.group(1), r"color:\s*#c58b60")
        self.assertIn("<h3>引用公共资产</h3>", self.html)
        self.assertRegex(
            self.styles,
            r"@media \(min-width: 1200px\)[\s\S]*?"
            r'#image-panel-public\[data-mode="shot"\]\s+#image-shot-pool\s*\{'
            r"[^}]*flex-wrap:\s*nowrap[^}]*max-height:\s*58px",
        )
        self.assertTrue(
            self.parser.contains("image-prompt-row", "image-details-generate")
        )
        self.assertTrue(
            self.parser.contains("image-prompt-row", "image-upload-pick")
        )
        for marker in (
            "row.dataset.empty = String(empty);",
            'stage.dataset.shotContext = stage.dataset.shotContext === "expanded"',
            "const badge = selected.has(asset.id)",
        ):
            self.assertIn(marker, self.script)

    def test_candidate_gallery_is_three_16_9_contain_previews(self):
        grid = re.search(
            r"#image-workspace\s+\.image-candidate-grid\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(grid)
        self.assertRegex(
            grid.group(1),
            r"grid-template-columns:\s*repeat\(3,\s*minmax\(0,\s*1fr\)\)",
        )
        self.assertRegex(grid.group(1), r"gap:\s*12px")
        thumb = re.search(
            r"#image-workspace\s+\.image-candidate-thumb\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(thumb)
        self.assertRegex(thumb.group(1), r"aspect-ratio:\s*16\s*/\s*9")
        self.assertRegex(thumb.group(1), r"background:\s*#111")
        picture = re.search(
            r"#image-workspace\s+\.image-candidate-thumb\s+img\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(picture)
        self.assertRegex(picture.group(1), r"object-fit:\s*contain")
        self.assertRegex(picture.group(1), r"width:\s*100%")
        self.assertRegex(picture.group(1), r"height:\s*100%")

        gallery = re.search(
            r"#image-workspace\s+\.image-gallery-thumb\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(gallery)
        self.assertRegex(gallery.group(1), r"aspect-ratio:\s*16\s*/\s*9")
        self.assertRegex(gallery.group(1), r"background:\s*#111")
        cards = re.search(
            r"#image-workspace\s+\.image-gallery-grid\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(cards)
        self.assertRegex(cards.group(1), r"grid-auto-rows:\s*1fr")
        for marker in (
            "image-gallery-create-thumb",
            "image-gallery-card",
        ):
            self.assertIn(marker, self.script)

    def test_candidate_actions_overlay_dblclick_and_hover_final(self):
        self.assertNotIn('"源图"', self.script)
        self.assertIn(
            'els.candidateGrid.addEventListener("dblclick"', self.script
        )
        self.assertIn("openLightbox(image)", self.script)
        self.assertIn("async finalizeCandidate(", self.script)
        self.assertIn("await this.flushPending();", self.script)
        self.assertIn("data-image-final-id", self.script)
        self.assertIn("data-image-preview-id", self.script)
        self.assertIn("thumb.append(badge);", self.script)
        self.assertIn(
            "for (const trigger of [els.detailsPreview, els.detailsZoom])",
            self.script,
        )

        badge = re.search(
            r'#image-workspace\s+\.image-candidate-thumb\s+'
            r"\.image-candidate-badge\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(badge)
        self.assertRegex(badge.group(1), r"top:\s*6px")
        self.assertRegex(badge.group(1), r"left:\s*6px")
        self.assertRegex(badge.group(1), r"bottom:\s*auto")
        filename = re.search(
            r'#image-workspace\s+\.image-candidate-meta\s+'
            r"\.image-candidate-path\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(filename)
        self.assertRegex(filename.group(1), r"font-size:\s*10px")
        for current in (
            r'#image-workspace\s+\.image-candidate\[data-selected="true"\]\s+'
            r"\.image-candidate-actions[^{]*\{[^}]*opacity:\s*1",
            r'#image-workspace\s+\.image-candidate\[data-final="true"\]\s+'
            r"\.image-candidate-actions[^{]*\{[^}]*opacity:\s*1",
        ):
            self.assertRegex(self.styles, current)

        actions = re.search(
            r"#image-workspace\s+\.image-candidate-actions\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(actions)
        self.assertRegex(actions.group(1), r"position:\s*absolute")
        self.assertRegex(actions.group(1), r"opacity:\s*0")
        self.assertRegex(
            self.styles,
            r"#image-workspace\s+\.image-candidate:hover\s+"
            r"\.image-candidate-actions[^{]*\{[^}]*opacity:\s*1",
        )
        self.assertRegex(
            self.styles,
            r"#image-workspace\s+\.image-candidate:focus-within\s+"
            r"\.image-candidate-actions[^{]*\{[^}]*opacity:\s*1",
        )
        selected = re.search(
            r'#image-workspace\s+\.image-candidate\[data-selected="true"\]\s*'
            r"\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(selected)
        self.assertRegex(selected.group(1), r"border-color:\s*#b5b2ac")
        final = re.search(
            r'#image-workspace\s+\.image-candidate\[data-final="true"\]\s*'
            r"\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(final)
        self.assertRegex(final.group(1), r"border-color:\s*var\(--accent\)")

    def test_inspector_preview_actions_and_dom_order(self):
        preview = self.parser.elements["image-details-preview"]
        self.assertEqual(preview["tag"], "button")
        self.assertTrue(
            self.parser.contains("image-details-preview", "image-details-thumb")
        )
        zoom = self.parser.elements.get("image-details-zoom")
        self.assertIsNotNone(zoom)
        self.assertEqual(zoom["tag"], "button")
        self.assertIn("放大预览", self.html)
        select = self.parser.elements["image-details-select"]
        self.assertIn("solid", select["attrs"].get("class", "").split())
        for first, second in (
            ("image-details-preview", "image-details-zoom"),
            ("image-details-zoom", "image-details-select"),
            ("image-details-select", "image-details-path"),
            ("image-details-path", "image-details-save-state"),
            ("image-details-save-state", "image-details-prompt"),
            ("image-details-prompt", "image-details-revision"),
        ):
            self.assertLess(self.parser.index(first), self.parser.index(second))
        prompt = self.parser.elements["image-details-prompt"]
        self.assertEqual(prompt["attrs"].get("rows"), "3")
        self.assertTrue(
            self.parser.contains("image-details-fields", "image-details-revision")
        )
        revision = re.search(
            r"#image-workspace\s+\.image-details-revision-field\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(revision)
        self.assertRegex(revision.group(1), r"flex:\s*1\s+1\s+auto")
        self.assertIn("this.els.detailsPath.title =", self.script)
        self.assertIn("baseName(relativePath)", self.script)
        self.assertIn("this.els.detailsZoom", self.script)

    def test_task_strip_is_hidden_until_opened(self):
        strip = self.parser.elements["image-task-block"]
        pending = self.parser.elements["image-task-pending"]
        self.assertIn("hidden", strip["attrs"])
        self.assertIn("hidden", pending["attrs"])
        for marker in (
            "this.taskStripOpen = false;",
            "this.taskStripOpen = true;",
            "this.els.taskBlock.hidden = !open;",
            "this.els.taskPending.hidden = !hasTasks || open;",
            "const open = hasTasks && this.taskStripOpen;",
            "if (!this.els.inbox && !this.els.inboxList) return;",
        ):
            self.assertIn(marker, self.script)
        self.assertIn(
            "#image-workspace .image-task-strip[hidden]", self.styles
        )

    def test_shot_context_inline_editor_autosave_contract(self):
        editor = self.parser.elements["image-shot-editor"]
        self.assertIn("hidden", editor["attrs"])
        self.assertTrue(self.parser.contains("image-shot-stage", "image-shot-editor"))
        expected_fields = {
            "image-shot-edit-description": "description",
            "image-shot-edit-size": "shot_size",
            "image-shot-edit-move": "camera_move",
            "image-shot-edit-duration": "planned_duration",
            "image-shot-edit-characters": "characters",
            "image-shot-edit-scene": "scene",
            "image-shot-edit-narration": "narration",
            "image-shot-edit-audio": "audio_bgm",
            "image-shot-edit-notes": "notes",
        }
        for field_id, field_name in expected_fields.items():
            self.assertTrue(
                self.parser.contains("image-shot-editor", field_id), field_id
            )
            self.assertEqual(
                self.parser.elements[field_id]["attrs"].get(
                    "data-storyboard-edit-field"
                ),
                field_name,
                field_id,
            )

        toggle = self.parser.elements["image-shot-edit-toggle"]
        self.assertEqual(toggle["tag"], "button")
        self.assertEqual(toggle["attrs"].get("aria-controls"), "image-shot-editor")
        self.assertEqual(toggle["attrs"].get("aria-expanded"), "false")
        status = self.parser.elements["image-shot-autosave"]
        self.assertEqual(status["attrs"].get("aria-live"), "polite")
        self.assertIn("hidden", status["attrs"])
        done = self.parser.elements["image-shot-edit-done"]
        self.assertEqual(done["tag"], "button")
        self.assertTrue(
            self.parser.contains("image-shot-editor", "image-shot-edit-done")
        )
        duration = self.parser.elements["image-shot-edit-duration"]
        self.assertEqual(duration["attrs"].get("type"), "number")
        self.assertEqual(duration["attrs"].get("min"), "1")
        self.assertEqual(duration["attrs"].get("step"), "1")

        for marker in (
            "const STORYBOARD_EDIT_DELAY = 350;",
            "this.shotEditorDrafts",
            "scheduleShotEditorSave(",
            "flushShotEditor(",
            "applyShotEditorSaved(",
            "data-storyboard-edit-field",
            "saveStoryboardFields",
            "Object.freeze({",
            "shotEditorContext",
            "changedShotEditorFields",
        ):
            self.assertIn(marker, self.script)

        app_script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        for marker in (
            "async function patchStoryboardFields(",
            '"/api/storyboard/patch"',
            "applyStoryboardSaved(shotId, patch, saved)",
            "saveStoryboardFields: patchStoryboardFields",
        ):
            self.assertIn(marker, app_script)

        for selector in (
            "#image-workspace .image-shot-editor",
            "#image-workspace .image-shot-editor[hidden]",
            "#image-workspace .image-shot-autosave",
        ):
            self.assertIn(selector, self.styles)

    def test_shot_editor_saved_apply_preserves_late_edits(self):
        script = self.script
        save_start = script.index("async saveShotEditorDraft(")
        save_end = script.index("async flushAllShotEditors(", save_start)
        save_body = script[save_start:save_end]
        for marker in (
            "const sentValues = this.shotEditorFieldSnapshot(",
            "this.applyShotEditorSaved(draft, changed.fields, saved, sentValues);",
        ):
            self.assertIn(marker, save_body)

        apply_start = script.index(
            "applyShotEditorSaved(draft, sent, saved, sentValues)"
        )
        apply_end = script.index("async flushAllShotEditors(", apply_start)
        apply_body = script[apply_start:apply_end]
        for marker in (
            "const activeDraft = this.currentShotEditorDraft();",
            "const requestValue =",
            "asText(sentValues[key])",
            "draft.baseline[key] = savedValue;",
            "if (asText(draft.values[key]) !== requestValue) continue;",
            "if (activeDraft === draft)",
            "element.value = savedValue;",
        ):
            self.assertIn(marker, apply_body)
        self.assertLess(
            apply_body.index("draft.baseline[key] = savedValue;"),
            apply_body.index(
                "if (asText(draft.values[key]) !== requestValue) continue;"
            ),
        )
        self.assertLess(
            apply_body.index("if (activeDraft === draft)"),
            apply_body.index("element.value = savedValue;"),
        )

    def test_image_shot_sidebar_add_insert_delete_contract(self):
        add = self.parser.elements.get("image-shot-add")
        self.assertIsNotNone(add)
        self.assertEqual(add["tag"], "button")
        self.assertEqual(add["attrs"].get("type"), "button")
        self.assertIn("加镜", add["attrs"].get("title", ""))
        self.assertTrue(
            self.parser.contains("image-shot-sidebar", "image-shot-add")
        )

        dialog = self.parser.elements.get("image-shot-delete-dialog")
        self.assertIsNotNone(dialog)
        self.assertEqual(dialog["tag"], "dialog")
        self.assertEqual(dialog["attrs"].get("role"), "dialog")
        for child_id in (
            "image-shot-delete-title",
            "image-shot-delete-summary",
            "image-shot-delete-confirm",
            "image-shot-delete-cancel",
        ):
            self.assertTrue(
                self.parser.contains("image-shot-delete-dialog", child_id),
                child_id,
            )
        confirm = self.parser.elements["image-shot-delete-confirm"]
        cancel = self.parser.elements["image-shot-delete-cancel"]
        self.assertEqual(confirm["tag"], "button")
        self.assertEqual(cancel["tag"], "button")
        self.assertIn("确认删除", self.html)
        self.assertIn("取消", self.html)

        for marker in (
            "data-image-shot-insert",
            "data-image-shot-delete",
            "item.append(button, actions);",
            "await this.flushPending();",
            "this.options.insertShot(",
            "this.options.deleteShot(",
            "await this.loadShots();",
            "/api/shot/images?",
            "/api/shots/${encodeURIComponent(snapshot.shotId)}",
            "take.video_asset_id || take.video",
            "videoCount",
            "showModal()",
            "pendingDelete",
            "shotDeleteSnapshot(",
            "shotDeleteContextMatches(",
        ):
            self.assertIn(marker, self.script)
        self.assertNotIn("button.append(actions", self.script)
        self.assertNotIn("actions.append(button", self.script)

        insert_start = self.script.index("async insertShot(")
        insert_end = self.script.index("shotDeleteSnapshot(", insert_start)
        insert_body = self.script[insert_start:insert_end]
        self.assertIn("this.shotEditorMutationBlock()", insert_body)
        self.assertNotIn("above", insert_body)
        self.assertLess(
            insert_body.index("await this.flushPending();"),
            insert_body.index("this.options.insertShot("),
        )
        self.assertLess(
            insert_body.index("this.options.insertShot("),
            insert_body.index("await this.loadShots();"),
        )

        delete_start = self.script.index("async requestShotDelete(")
        delete_end = self.script.index("async confirmShotDelete(", delete_start)
        delete_body = self.script[delete_start:delete_end]
        for marker in (
            "await this.flushPending();",
            "const snapshot = this.shotDeleteSnapshot(shotId);",
            "this.shotDeleteContextMatches(snapshot)",
            "this.pendingDelete = {",
            "showModal()",
        ):
            self.assertIn(marker, delete_body)

        confirm_start = delete_end
        confirm_end = self.script.index("shotDurationLabel(", confirm_start)
        confirm_body = self.script[confirm_start:confirm_end]
        for marker in (
            "await this.flushPending();",
            "this.shotDeleteContextMatches(this.pendingDelete)",
            "this.options.deleteShot(",
            "await this.loadShots();",
        ):
            self.assertIn(marker, confirm_body)
        self.assertLess(
            confirm_body.index("this.options.deleteShot("),
            confirm_body.index("await this.loadShots();"),
        )

        self.assertRegex(
            self.styles,
            r"#image-workspace\s+\.image-shot-row\s*\{[^}]*"
            r"position:\s*relative",
        )
        self.assertRegex(
            self.styles,
            r"#image-workspace\s+\.image-shot-row-actions\s*\{[^}]*"
            r"position:\s*absolute[^}]*opacity:\s*0",
        )
        self.assertRegex(
            self.styles,
            r"#image-workspace\s+\.image-shot-row-actions\s*\{[^}]*right:\s*0",
        )
        self.assertRegex(
            self.styles,
            r"#image-workspace\s+\.image-shot-row:hover\s+"
            r"\.image-shot-row-actions[^{]*\{[^}]*opacity:\s*1",
        )
        self.assertRegex(
            self.styles,
            r"#image-workspace\s+\.image-shot-row:focus-within\s+"
            r"\.image-shot-row-actions[^{]*\{[^}]*opacity:\s*1",
        )

        app_script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        for marker in (
            "insertShot: (shotId, options) =>",
            "deleteShot: (shotId) =>",
            "deleteStoryboardShot(shotId, { confirmed: true })",
            "options.confirmed !== true",
        ):
            self.assertIn(marker, app_script)

    def test_load_shots_restricts_target_to_current_context_ids(self):
        start = self.script.index("async loadShots(preferredId)")
        end = self.script.index("async selectShot(shotId)", start)
        body = self.script[start:end]
        self.assertIn(
            "const requestedId = asText(preferredId) || this.shotId;",
            body,
        )
        self.assertIn(
            "const target = this.shots.some((item) => item.id === requestedId)",
            body,
        )
        self.assertIn("? requestedId", body)
        self.assertIn(': "";', body)
        self.assertNotIn(
            "const target = asText(preferredId) || this.shotId;",
            body,
        )
        self.assertLess(
            body.index("this.shots = context.shots;"),
            body.index("const target ="),
        )


    def test_ticket10_1_four_regressions_contract(self):
        app_script = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

        stage_rule = re.search(
            r'#image-panel-public\[data-mode="shot"\]\s+\.image-split-grid\s+'
            r"#image-stage\s*\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(stage_rule)
        self.assertNotRegex(stage_rule.group(1), r"grid-column")
        self.assertRegex(stage_rule.group(1), r"min-width:\s*0")

        outer_stage = re.search(
            r'body\[data-workspace="image"\]\s+\.workbench\s*>\s*#stage\s*'
            r"\{([^}]*)\}",
            self.styles,
        )
        self.assertIsNotNone(outer_stage)
        self.assertRegex(outer_stage.group(1), r"grid-column:\s*1\s*/\s*-1")
        self.assertRegex(outer_stage.group(1), r"min-width:\s*0")

        open_start = self.script.index("async open(options)")
        open_end = self.script.index("await this.enterMode(requested);", open_start)
        open_body = self.script[open_start:open_end]
        self.assertRegex(open_body, r"this\.pendingMode\(\)\s*\|\|\s*this\.mode")

        apply_start = app_script.index("function applyStoryboardSaved(")
        apply_end = app_script.index(
            "async function saveStoryboardRow(", apply_start
        )
        apply_body = app_script[apply_start:apply_end]
        for marker in (
            "previous",
            "storyboardFieldValue(",
            "updateStoryboardTotal();",
        ):
            self.assertIn(marker, apply_body)
        self.assertIn("applyStoryboardSaved(shotId, patch, saved);", app_script)

        patch_start = app_script.index("async function patchStoryboardFields(")
        patch_end = app_script.index(
            "function scheduleStoryboardSave(", patch_start
        )
        patch_body = app_script[patch_start:patch_end]
        self.assertIn("const previous =", patch_body)
        self.assertIn(
            "applyStoryboardSaved(id, patch, saved, previous)", patch_body
        )

        episode_start = app_script.index("async function selectEpisode(")
        episode_end = app_script.index(
            "function episodeIdMessage(", episode_start
        )
        episode_body = app_script[episode_start:episode_end]
        self.assertEqual(
            episode_body.count("await refreshImageWorkspaceEpisode();"), 2
        )
        self.assertIn("return imageWorkspace.refreshEpisode();", app_script)
        self.assertIn("async refreshEpisode()", self.script)

        label_start = self.script.index("function shotLabel(shot)")
        label_end = self.script.index("function latestDraftTake(", label_start)
        label_body = self.script[label_start:label_end]
        self.assertIn("asText(shot.shot_number)", label_body)
        self.assertNotIn("shot.shot_number > 0", label_body)
        self.assertIn(">+ 新建<", self.html)


if __name__ == "__main__":
    unittest.main()
