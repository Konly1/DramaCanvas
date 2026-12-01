"""Sprint 2 storyboard file formats, XLSX import and CSV export coverage."""

import base64
import contextlib
import csv
import http.client
import io
import json
import sqlite3
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import app


HEADER = (
    "集号", "镜号", "画面内容", "景别", "运镜", "时长",
    "人物", "场景", "台词/旁白", "音效/BGM", "备注", "排序序号",
)


def _cell(reference, value, kind="inline"):
    if kind == "inline":
        return (
            f'<c r="{reference}" t="inlineStr"><is><t>{escape(value)}</t>'
            "</is></c>"
        )
    if kind == "shared":
        return f'<c r="{reference}" t="s"><v>{value}</v></c>'
    if kind == "number":
        return f'<c r="{reference}"><v>{value}</v></c>'
    if kind == "formula":
        return f'<c r="{reference}"><f>{escape(value)}</f></c>'
    raise ValueError(kind)


def _xlsx(rows_xml, shared_xml="", extra_rels="", worksheet_xml=None):
    workbook = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/'
        'spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships"><sheets><sheet name="镜头" '
        'sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/'
        '2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
        'openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet1.xml"/>{extra_rels}</Relationships>'
    )
    worksheet = worksheet_xml or (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
        f'2006/main"><sheetData>{rows_xml}</sheetData></worksheet>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", relationships)
        archive.writestr("xl/worksheets/sheet1.xml", worksheet)
        if shared_xml:
            archive.writestr("xl/sharedStrings.xml", shared_xml)
    return buffer.getvalue()


def _encoded(data):
    return base64.b64encode(data).decode("ascii")


class StoryboardFormatsHttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="drama-canvas-formats-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / "demo-project"
        self.project = app.seed_demo(root)
        self.server = app.build_server(self.project, port=0, token="fmt-token")
        self.port = self.server.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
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

    def request(self, method, path, headers=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response, response.read()
        finally:
            conn.close()

    def json_request(self, method, path, headers=None, payload=None):
        headers = dict(headers or {})
        body = None
        if payload is not None:
            headers.setdefault("Content-Type", "application/json")
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        response, data = self.request(method, path, headers, body)
        return response, json.loads(data.decode("utf-8"))

    def write(self, path, payload):
        return self.json_request(
            "POST",
            path,
            {"X-Canvas-Token": self.server.token, "Origin": self.origin},
            payload,
        )

    def preview(self, **payload):
        return self.write("/api/storyboard/import/preview", payload)

    def commit(self, **payload):
        return self.write("/api/storyboard/import/commit", payload)

    def select(self, episode):
        response, data = self.write("/api/episodes/select", {"id": episode})
        self.assertEqual(response.status, 200, data)
        return data

    def shots(self, episode="EP01"):
        self.select(episode)
        response, data = self.json_request("GET", "/api/shots")
        self.assertEqual(response.status, 200, data)
        return data

    def patch(self, episode, shot_id, fields):
        response, data = self.write(
            "/api/storyboard/patch",
            {"episode": episode, "shot_id": shot_id, "fields": fields},
        )
        self.assertEqual(response.status, 200, data)
        return data

    def counts(self):
        with contextlib.closing(
                sqlite3.connect(str(self.project.index_path))) as conn:
            return (
                conn.execute("SELECT COUNT(*) FROM shots").fetchone()[0],
                conn.execute("SELECT COUNT(*) FROM shot_takes").fetchone()[0],
                conn.execute("SELECT COUNT(*) FROM shot_edit_state").fetchone()[0],
            )

    def export(self):
        response, body = self.request("GET", "/api/storyboard/export.csv")
        self.assertEqual(response.status, 200, body)
        self.assertEqual(
            response.getheader("Content-Type"),
            "text/csv; charset=utf-8",
        )
        disposition = response.getheader("Content-Disposition") or ""
        self.assertIn("attachment", disposition)
        self.assertIn(".csv", disposition)
        self.assertTrue(body.startswith(b"\xef\xbb\xbf"), body[:8])
        return list(csv.reader(io.StringIO(
            body.decode("utf-8-sig"), newline="")))

    def error_lines(self, data):
        return [item["line"] for item in data["errors"]]

    def test_csv_text_quoted_fields_extras_and_explicit_sort_order(self):
        text = "\n".join([
            ",".join(HEADER),
            'EP01,401,"雨夜,开场",中景,推,3,"小云,阿离",场景甲,'
            '"第一行\n第二行",钢琴,备注甲,2',
            "EP01,402,第二个,近景,固定,4,小云,场景乙,旁白,BGM,备注乙,1",
        ])
        before = self.counts()
        response, preview = self.preview(text=text)
        self.assertEqual(response.status, 200, preview)
        self.assertTrue(preview["ok"], preview)
        self.assertEqual(len(preview["rows"]), 2)
        self.assertEqual(preview["rows"][0]["description"], "雨夜,开场")
        self.assertEqual(
            preview["rows"][0]["narration"], "第一行\n第二行")
        self.assertEqual(preview["rows"][0]["characters"], "小云,阿离")
        self.assertEqual(preview["rows"][0]["sort_order"], 2)
        self.assertEqual(self.counts(), before)

        response, committed = self.commit(text=text)
        self.assertEqual(response.status, 200, committed)
        self.assertTrue(committed["ok"], committed)
        self.assertEqual(committed["created_count"], 2)
        shots = self.shots()
        self.assertEqual(
            [shot["shot_number"] for shot in shots],
            ["021", "022", "402", "401"],
        )
        first = next(shot for shot in shots if shot["shot_number"] == "401")
        self.assertEqual(first["description"], "雨夜,开场")
        self.assertEqual(first["scene"], "场景甲")
        self.assertEqual(first["narration"], "第一行\n第二行")
        self.assertEqual(first["audio_bgm"], "钢琴")
        self.assertEqual(first["planned_duration"], 3)

    def test_csv_duplicate_and_noninteger_errors_write_nothing(self):
        text = "\n".join([
            ",".join(HEADER),
            "EP01,501,合法,中景,推,3,人物,场景,旁白,音乐,备注,1",
            "EP01,501,重复,近景,拉,4,人物,场景,旁白,音乐,备注,2",
            "EP01,502,小数时长,特写,摇,2.5,人物,场景,旁白,音乐,备注,3",
            "EP01,021,已存在,中景,推,3,人物,场景,旁白,音乐,备注,4",
        ])
        before = self.counts()
        response, preview = self.preview(text=text)
        self.assertEqual(response.status, 200, preview)
        self.assertFalse(preview["ok"], preview)
        self.assertEqual(self.error_lines(preview), [3, 4, 5])
        self.assertEqual(len(preview["rows"]), 3)
        self.assertEqual(self.counts(), before)

        response, committed = self.commit(text=text)
        self.assertEqual(response.status, 400, committed)
        self.assertFalse(committed["ok"], committed)
        self.assertEqual(committed["created_count"], 0)
        self.assertEqual(self.error_lines(committed), [3, 4, 5])
        self.assertEqual(self.counts(), before)

    def test_file_upload_csv_gb18030_tsv_bom_and_identical_commit(self):
        csv_text = "\n".join([
            ",".join(HEADER),
            "EP01,601,广编码,中景,推,3,小云,场景,台词,音乐,备注,1",
        ])
        response, preview = self.preview(
            filename="board.csv",
            file_base64=_encoded(csv_text.encode("gb18030")),
        )
        self.assertEqual(response.status, 200, preview)
        self.assertTrue(preview["ok"], preview)
        self.assertEqual(preview["rows"][0]["description"], "广编码")
        self.assertEqual(preview["rows"][0]["scene"], "场景")

        tsv_text = "\ufeff" + "\n".join([
            "\t".join(HEADER),
            "EP01\t602\tBOM 制表\t近景\t固定\t2\t小云\t场景\t旁白\t音乐\t备注\t1",
        ])
        response, preview = self.preview(
            filename="board.tsv",
            file_base64=_encoded(tsv_text.encode("utf-8")),
        )
        self.assertEqual(response.status, 200, preview)
        self.assertTrue(preview["ok"], preview)
        self.assertEqual(preview["rows"][0]["description"], "BOM 制表")

        response, committed = self.commit(
            filename="board.csv",
            file_base64=_encoded(csv_text.encode("gb18030")),
        )
        self.assertEqual(response.status, 200, committed)
        self.assertTrue(committed["ok"], committed)
        shot = next(
            item for item in self.shots() if item["shot_number"] == "601")
        self.assertEqual(shot["description"], "广编码")
        self.assertEqual(shot["notes"], "备注")

    def test_markdown_guide_aliases_preview(self):
        text = "\n".join([
            "| 集号 | 镜号 | 画面内容 | 景别 | 运镜 | 计划时长 | "
            "角色 | 场景 | 旁白 | 音乐 | 备注 | 排序 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | "
            "--- | --- |",
            "| EP01 | 701 | md 表格 | 中景 | 推 | 3 | 小云 | 雨夜 | "
            "台词 | 钢琴 | 备注 | 1 |",
        ])
        response, preview = self.preview(text=text)
        self.assertEqual(response.status, 200, preview)
        self.assertTrue(preview["ok"], preview)
        row = preview["rows"][0]
        self.assertEqual(row["shot_number"], "701")
        self.assertEqual(row["characters"], "小云")
        self.assertEqual(row["scene"], "雨夜")
        self.assertEqual(row["narration"], "台词")
        self.assertEqual(row["audio_bgm"], "钢琴")
        self.assertEqual(row["notes"], "备注")

    def test_xlsx_inline_shared_sparse_numeric_and_commit(self):
        header_cells = "".join(
            _cell(f"{chr(65 + index)}1", name)
            for index, name in enumerate(HEADER)
        )
        shared = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/'
            '2006/main" count="1" uniqueCount="1"><si><t>共享描述</t></si>'
            "</sst>"
        )
        row = (
            _cell("A2", "EP01")
            + _cell("B2", "801", "number")
            + _cell("C2", "0", "shared")
            + _cell("D2", "中景")
            + _cell("E2", "推")
            + _cell("F2", "3", "number")
            + _cell("G2", "小云")
            + _cell("H2", "雨夜")
            + _cell("I2", "台词")
            + _cell("K2", "备注")
            + _cell("L2", "1", "number")
        )
        fixture = _xlsx(
            f"<row r=\"1\">{header_cells}</row><row r=\"2\">{row}</row>",
            shared,
        )
        response, preview = self.preview(
            filename="board.xlsx", file_base64=_encoded(fixture))
        self.assertEqual(response.status, 200, preview)
        self.assertTrue(preview["ok"], preview)
        item = preview["rows"][0]
        self.assertEqual(item["shot_number"], "801")
        self.assertEqual(item["description"], "共享描述")
        self.assertEqual(item["planned_duration"], 3)
        self.assertEqual(item["audio_bgm"], "")
        self.assertEqual(item["sort_order"], 1)

        response, committed = self.commit(
            filename="board.xlsx", file_base64=_encoded(fixture))
        self.assertEqual(response.status, 200, committed)
        shot = next(
            item for item in self.shots() if item["shot_number"] == "801")
        self.assertEqual(shot["description"], "共享描述")
        self.assertEqual(shot["characters"], "小云")
        self.assertEqual(shot["scene"], "雨夜")
        self.assertEqual(shot["notes"], "备注")

    def test_xlsx_rejects_uncached_formula_and_external_relationship(self):
        header_cells = "".join(
            _cell(f"{chr(65 + index)}1", name)
            for index, name in enumerate(HEADER)
        )
        formula_row = (
            _cell("A2", "EP01")
            + _cell("B2", "901", "number")
            + _cell("C2", "=1+1", "formula")
        )
        fixture = _xlsx(
            f"<row r=\"1\">{header_cells}</row>"
            f"<row r=\"2\">{formula_row}</row>"
        )
        response, data = self.preview(
            filename="formula.xlsx", file_base64=_encoded(fixture))
        self.assertEqual(response.status, 400, data)
        self.assertIn("公式", data["error"])

        external = (
            '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/hyperlink" '
            'Target="http://example.com" TargetMode="External"/>'
        )
        ok_fixture = _xlsx(
            f"<row r=\"1\">{header_cells}</row>"
            f"<row r=\"2\">{_cell('A2', 'EP01')}"
            f"{_cell('B2', '902', 'number')}{_cell('C2', '内容')}</row>",
            extra_rels=external,
        )
        response, data = self.preview(
            filename="external.xlsx", file_base64=_encoded(ok_fixture))
        self.assertEqual(response.status, 400, data)
        self.assertIn("外部关系", data["error"])

    def test_upload_contract_errors_and_body_limit(self):
        cases = [
            {"text": "EP01|001|x|中景|推|3", "filename": "a.csv",
             "file_base64": "YQ=="},
            {},
            {"filename": "a.csv"},
            {"file_base64": "YQ=="},
            {"filename": "a.csv", "file_base64": "not base64!!"},
            {"filename": "a.pdf", "file_base64": "YQ=="},
        ]
        for payload in cases:
            response, data = self.preview(**payload)
            self.assertEqual(response.status, 400, (payload, data))
            self.assertIn("error", data)

        body = json.dumps(
            {"text": "EP01|001|x|中景|推|3"}).encode("utf-8")
        response, data = self.request(
            "POST",
            "/api/storyboard/import/preview",
            {
                "X-Canvas-Token": self.server.token,
                "Origin": self.origin,
                "Content-Type": "application/json",
                "Content-Length": str(app.MAX_BODY + 1),
            },
            body,
        )
        payload = json.loads(data.decode("utf-8"))
        self.assertEqual(response.status, 413, payload)
        self.assertIn("请求体过大", payload["error"])

    def test_xlsx_zip_limits_and_unsafe_content_write_nothing(self):
        before = self.counts()

        response, data = self.preview(
            filename="broken.xlsx", file_base64=_encoded(b"not a zip"))
        self.assertEqual(response.status, 400, data)
        self.assertIn("ZIP", data["error"])

        many = io.BytesIO()
        with zipfile.ZipFile(many, "w", zipfile.ZIP_DEFLATED) as archive:
            for index in range(513):
                archive.writestr(f"entry-{index}.txt", "")
        response, data = self.preview(
            filename="many.xlsx", file_base64=_encoded(many.getvalue()))
        self.assertEqual(response.status, 400, data)
        self.assertIn("条目", data["error"])

        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("xl/bomb.bin", b"\0" * (16 * 1024 * 1024 + 1))
        response, data = self.preview(
            filename="bomb.xlsx", file_base64=_encoded(bomb.getvalue()))
        self.assertEqual(response.status, 400, data)
        self.assertIn("解压后大小", data["error"])

        response, data = self.preview(
            filename="huge.xlsx",
            file_base64=_encoded(_xlsx(" " * (8 * 1024 * 1024 + 1))),
        )
        self.assertEqual(response.status, 400, data)
        self.assertIn("XML", data["error"])

        dtd = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<!DOCTYPE worksheet [<!ENTITY boom "x">]>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/'
            'spreadsheetml/2006/main"><sheetData/></worksheet>'
        )
        response, data = self.preview(
            filename="dtd.xlsx",
            file_base64=_encoded(_xlsx("", worksheet_xml=dtd)),
        )
        self.assertEqual(response.status, 400, data)
        self.assertIn("DTD", data["error"])

        response, committed = self.commit(
            filename="bomb.xlsx", file_base64=_encoded(bomb.getvalue()))
        self.assertEqual(response.status, 400, committed)
        self.assertIn("error", committed)
        self.assertEqual(committed.get("created_count", 0), 0)
        self.assertEqual(self.counts(), before)

    def test_export_csv_bom_header_display_order_and_formula_guard(self):
        shots = self.shots()
        first, second = shots[0], shots[1]
        self.patch(
            "EP01",
            first["id"],
            {
                "planned_duration": 5,
                "characters": "人物,含逗号",
                "scene": "雨夜场景",
                "narration": "台词\n旁白",
                "audio_bgm": "BGM",
                "notes": "=HYPERLINK(\"http://example.com\")",
            },
        )
        response, data = self.write(
            "/api/storyboard/reorder",
            {"episode": "EP01", "shot_ids": [second["id"], first["id"]]},
        )
        self.assertEqual(response.status, 200, data)

        rows = self.export()
        self.assertEqual(tuple(rows[0]), HEADER)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][0], "EP01")
        self.assertEqual(rows[1][1], "022")
        self.assertEqual(rows[2][1], "021")
        self.assertEqual(rows[1][11], "1")
        self.assertEqual(rows[2][11], "2")
        self.assertEqual(rows[2][5], "5")
        self.assertEqual(rows[2][6], "人物,含逗号")
        self.assertEqual(rows[2][7], "雨夜场景")
        self.assertEqual(rows[2][8], "台词\n旁白")
        self.assertTrue(rows[2][10].startswith("'="), rows[2][10])
        self.assertIn("雨夜场景", "\n".join(rows[2]))


if __name__ == "__main__":
    unittest.main()
