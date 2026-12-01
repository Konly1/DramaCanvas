"""Storyboard table decoding and CSV export shared by preview and commit."""

import base64
import binascii
import csv
import io
import posixpath
import re
import zipfile
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree

import canvas_project
import canvas_shots

EXPORT_HEADER = (
    "集号",
    "镜号",
    "画面内容",
    "景别",
    "运镜",
    "时长",
    "人物",
    "场景",
    "台词/旁白",
    "音效/BGM",
    "备注",
    "排序序号",
)

MAX_FIELD_CHARS = 10000
MAX_SORT_ORDER = 1000000000
MAX_FILE_BYTES = 1024 * 1024
MAX_XLSX_ENTRIES = 512
MAX_XLSX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_XML_BYTES = 8 * 1024 * 1024
MAX_XLSX_ROWS = 1048576
MAX_XLSX_COLUMNS = 16384

_EPISODE_RE = re.compile(r"\AEP[0-9]{2,4}\Z")
_SHOT_NUMBER_RE = re.compile(r"\A([0-9]+)([A-Za-z]*)\Z")
_INTEGER_RE = re.compile(r"\A[0-9]+\Z")
_SEPARATOR_RE = re.compile(r"[|｜\t]")
_MARKDOWN_RULE_RE = re.compile(r"\A:?-{3,}:?\Z")
_DTD_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_CELL_REF_RE = re.compile(r"\A\$?([A-Za-z]{1,3})\$?([0-9]{1,7})\Z")
_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

_ALIAS_NAMES = {
    "episode": (
        "集号", "分集", "集数", "分集号", "episode", "episode_id", "ep",
    ),
    "shot_number": (
        "镜号", "镜头号", "镜头编号", "shot_number", "shot_no", "shot",
        "number", "no",
    ),
    "description": (
        "画面内容", "镜头内容", "分镜描述", "描述", "内容", "description",
        "content", "desc",
    ),
    "shot_size": ("景别", "shot_size", "size"),
    "camera_move": (
        "运镜", "镜头运动", "摄影机运动", "camera_move", "movement",
        "camera",
    ),
    "planned_duration": (
        "时长", "计划时长", "镜头时长", "duration", "planned_duration",
        "seconds",
    ),
    "characters": ("人物", "角色", "出场人物", "characters", "character", "cast"),
    "scene": ("场景", "地点", "scene", "location"),
    "narration": (
        "台词/旁白", "台词旁白", "台词", "旁白", "对白", "旁白/台词",
        "narration", "dialogue", "voiceover",
    ),
    "audio_bgm": (
        "音效/BGM", "音效bgm", "音效", "BGM", "音乐", "配乐", "audio_bgm",
        "audio", "sound", "sound_bgm",
    ),
    "notes": ("备注", "注释", "说明", "notes", "note", "remark", "remarks"),
    "sort_order": (
        "排序序号", "排序", "顺序", "sort_order", "sort", "order",
        "order_index",
    ),
}

_EXTRA_FIELDS = canvas_shots.STORYBOARD_EXTRA_FIELDS


class InvalidFormatError(canvas_project.CanvasError, ValueError):
    pass


def _header_key(value):
    text = str(value or "").strip().lstrip("\ufeff").lower()
    text = text.replace("／", "/")
    return re.sub(r"[\s_\-./\\]+", "", text)


_ALIASES = {}
for _canonical, _names in _ALIAS_NAMES.items():
    for _name in _names:
        _ALIASES[_header_key(_name)] = _canonical


def _error(line, message):
    return {"line": line, "message": f"line {line}: {message}"}


def _clean_cells(cells):
    result = []
    for cell in cells:
        if cell is None:
            result.append("")
        else:
            result.append(str(cell).strip().lstrip("\ufeff").strip())
    while result and not result[-1]:
        result.pop()
    return result


def _split_guide_line(raw):
    line = raw.strip()
    if line[:1] in ("|", "｜"):
        line = line[1:]
    if line[-1:] in ("|", "｜"):
        line = line[:-1]
    return _clean_cells(_SEPARATOR_RE.split(line))


def _header_mapping(cells):
    mapping = {}
    duplicates = []
    for index, value in enumerate(cells):
        canonical = _ALIASES.get(_header_key(value))
        if canonical is None:
            continue
        if canonical in mapping:
            duplicates.append(value)
        else:
            mapping[canonical] = index
    return mapping, duplicates


def _is_header(cells):
    mapping, _ = _header_mapping(cells)
    return len(mapping) >= 2 and (
        "shot_number" in mapping or "description" in mapping
    )


def _is_separator_row(cells):
    return bool(cells) and all(
        not cell or _MARKDOWN_RULE_RE.fullmatch(cell) for cell in cells
    )


def _shot_number(value):
    match = _SHOT_NUMBER_RE.fullmatch(value)
    if match is None:
        return None
    return f"{int(match.group(1)):03d}{match.group(2).upper()}"


def _row(line, episode, number, description, shot_size="", camera_move="",
         planned_duration=None, characters="", scene="", narration="",
         audio_bgm="", notes="", sort_order=None):
    return {
        "line": line,
        "episode": episode,
        "shot_number": number,
        "description": description,
        "shot_size": shot_size,
        "camera_move": camera_move,
        "planned_duration": planned_duration,
        "characters": characters,
        "scene": scene,
        "narration": narration,
        "audio_bgm": audio_bgm,
        "notes": notes,
        "sort_order": sort_order,
    }


def _legacy_explicit_row(cells, line_number):
    episode, raw_number, description, shot_size, camera_move, raw_duration = cells
    if not episode or not raw_number or not description:
        return None, "episode, shot_number and description are required"
    if _EPISODE_RE.fullmatch(episode) is None:
        return None, "episode must look like EP01"
    number = _shot_number(raw_number)
    if number is None:
        return None, "shot_number must be digits with an optional letter suffix"
    if len(description) > MAX_FIELD_CHARS:
        return None, f"field exceeds {MAX_FIELD_CHARS} characters"
    if shot_size not in canvas_shots.SHOT_SIZES:
        return None, f"invalid shot_size {shot_size!r}"
    if camera_move not in canvas_shots.CAMERA_MOVES:
        return None, f"invalid camera_move {camera_move!r}"
    if not raw_duration or _INTEGER_RE.fullmatch(raw_duration) is None:
        return None, "planned_duration must be an integer number of seconds"
    duration = int(raw_duration)
    if duration < 1 or duration > 3600:
        return None, "planned_duration must be between 1 and 3600 seconds"
    return _row(line_number, episode, number, description, shot_size,
                camera_move, duration), None


def _legacy_row(cells, line_number, fallback_episode):
    scene, raw_number, description = cells
    if not scene or not raw_number or not description:
        return None, "scene, shot_number and description are required"
    number = _shot_number(raw_number)
    if number is None:
        return None, "shot_number must be digits with an optional letter suffix"
    if max(len(scene), len(description)) > MAX_FIELD_CHARS:
        return None, f"field exceeds {MAX_FIELD_CHARS} characters"
    return _row(line_number, fallback_episode, number, description), None


def _duration_value(raw, messages):
    if not raw:
        return None
    if _INTEGER_RE.fullmatch(raw) is None:
        messages.append(
            "planned_duration must be an integer number of seconds")
        return None
    duration = int(raw)
    if duration < 1 or duration > 3600:
        messages.append(
            "planned_duration must be between 1 and 3600 seconds")
        return None
    return duration


def _sort_value(raw, messages):
    if not raw:
        return None
    if _INTEGER_RE.fullmatch(raw) is None:
        messages.append("sort_order must be an integer")
        return None
    value = int(raw)
    if value < 1 or value > MAX_SORT_ORDER:
        messages.append(
            f"sort_order must be between 1 and {MAX_SORT_ORDER}")
        return None
    return value


def _header_row(cells, line_number, mapping, fallback_episode):
    def value(name):
        index = mapping.get(name)
        if index is None or index >= len(cells):
            return ""
        return cells[index]

    messages = []
    episode = value("episode") or fallback_episode
    raw_number = value("shot_number")
    description = value("description")
    shot_size = value("shot_size")
    camera_move = value("camera_move")

    if not episode:
        messages.append("episode is required")
    elif _EPISODE_RE.fullmatch(episode) is None:
        messages.append("episode must look like EP01")

    number = None
    if not raw_number:
        messages.append("shot_number is required")
    else:
        number = _shot_number(raw_number)
        if number is None:
            messages.append(
                "shot_number must be digits with an optional letter suffix")

    if not description:
        messages.append("description is required")
    elif len(description) > MAX_FIELD_CHARS:
        messages.append(f"field exceeds {MAX_FIELD_CHARS} characters")

    if shot_size and shot_size not in canvas_shots.SHOT_SIZES:
        messages.append(f"invalid shot_size {shot_size!r}")
    if camera_move and camera_move not in canvas_shots.CAMERA_MOVES:
        messages.append(f"invalid camera_move {camera_move!r}")

    duration = _duration_value(value("planned_duration"), messages)
    extras = {}
    for name in _EXTRA_FIELDS:
        text = value(name)
        if len(text) > MAX_FIELD_CHARS:
            messages.append(
                f"{name} exceeds {MAX_FIELD_CHARS} characters")
        extras[name] = text
    sort_order = _sort_value(value("sort_order"), messages)

    if messages:
        return None, messages
    return _row(
        line_number,
        episode,
        number,
        description,
        shot_size,
        camera_move,
        duration,
        extras["characters"],
        extras["scene"],
        extras["narration"],
        extras["audio_bgm"],
        extras["notes"],
        sort_order,
    ), []


def _parse_records(records, fallback_episode, mixed_legacy=False):
    entries = [
        (line, cells) for line, cells in records
        if any(cell.strip() for cell in cells)
    ]
    if not entries:
        return [], [{"line": 0, "message": "text is empty"}]

    header_line, header_cells = entries[0]
    mapping, duplicates = _header_mapping(header_cells)
    header_like = len(mapping) >= 2 and (
        not mixed_legacy
        or "shot_number" in mapping
        or "description" in mapping
    )
    if header_like:
        if duplicates:
            return [], [_error(
                header_line,
                "duplicate column(s): " + ", ".join(duplicates),
            )]
        missing = [
            name for name in ("shot_number", "description")
            if name not in mapping
        ]
        if missing:
            return [], [_error(
                header_line,
                "missing required column(s): " + ", ".join(missing),
            )]
        rows = []
        errors = []
        for line_number, cells in entries[1:]:
            if _is_separator_row(cells) or _is_header(cells):
                continue
            if (mixed_legacy and len(cells) != len(header_cells)
                    and len(cells) in (3, 6)):
                if len(cells) == 6:
                    row, message = _legacy_explicit_row(cells, line_number)
                else:
                    row, message = _legacy_row(
                        cells, line_number, fallback_episode)
                if message is not None:
                    errors.append(_error(line_number, message))
                else:
                    rows.append(row)
                continue
            row, messages = _header_row(
                cells, line_number, mapping, fallback_episode)
            if messages:
                errors.append(_error(line_number, "; ".join(messages)))
            elif row is not None:
                rows.append(row)
        return rows, errors

    rows = []
    errors = []
    for line_number, cells in entries:
        if _is_header(cells):
            continue
        if len(cells) == 6:
            row, message = _legacy_explicit_row(cells, line_number)
        elif len(cells) == 3:
            row, message = _legacy_row(cells, line_number, fallback_episode)
        else:
            row, message = None, "expected 3 or 6 columns"
        if message is not None:
            errors.append(_error(line_number, message))
        else:
            rows.append(row)
    return rows, errors


def _delimited_records(text, delimiter):
    reader = csv.reader(
        io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    records = []
    previous = 0
    try:
        for cells in reader:
            start = previous + 1
            previous = reader.line_num
            records.append((start, _clean_cells(cells)))
    except csv.Error as exc:
        raise InvalidFormatError(f"CSV 解析失败: {exc}") from exc
    return records


def _guide_records(text):
    records = []
    for line_number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        records.append((line_number, _split_guide_line(raw)))
    return records


def _text_records(text):
    first = next(
        (line for line in text.splitlines() if line.strip()), "")
    if "," in first:
        try:
            cells = next(csv.reader([first], strict=True))
        except (csv.Error, StopIteration):
            cells = []
        mapping, _ = _header_mapping(_clean_cells(cells))
        if len(mapping) >= 2:
            return _delimited_records(text, ",")
    return _guide_records(text)


def _decode_text(data, allow_gb18030):
    encodings = ["utf-8-sig"]
    if allow_gb18030:
        encodings.append("gb18030")
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise InvalidFormatError("文件编码无法识别，请使用 UTF-8 或 GB18030")


def _decode_base64(value):
    if not isinstance(value, str):
        raise InvalidFormatError("file_base64 必须是文本")
    raw = re.sub(r"\s+", "", value)
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    if len(raw) > (MAX_FILE_BYTES * 4 // 3) + 8:
        raise InvalidFormatError(
            f"文件超过 {MAX_FILE_BYTES} 字节上限")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise InvalidFormatError("file_base64 不是有效的 Base64") from exc
    if len(data) > MAX_FILE_BYTES:
        raise InvalidFormatError(
            f"文件超过 {MAX_FILE_BYTES} 字节上限")
    return data


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _has_dtd(data):
    if data[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):
        text = data.decode("utf-32", errors="ignore")
    elif data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16", errors="ignore")
    elif b"\x00" in data[:64]:
        text = data.decode("utf-16-le", errors="ignore")
    else:
        text = data.decode("utf-8", errors="ignore")
    return _DTD_RE.search(text) is not None


def _parse_xml(data, label):
    if _has_dtd(data):
        raise InvalidFormatError(
            f"{label} 包含不允许的 DTD/ENTITY 声明")
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise InvalidFormatError(f"{label} XML 无效: {exc}") from exc


def _read_member(archive, name, label, required=False):
    try:
        info = archive.getinfo(name)
    except KeyError:
        if required:
            raise InvalidFormatError(f"XLSX 缺少 {label}") from None
        return None
    if info.flag_bits & 0x1:
        raise InvalidFormatError("XLSX 不支持加密条目")
    if info.file_size > MAX_XML_BYTES:
        raise InvalidFormatError(f"XLSX {label} 超过 XML 大小上限")
    try:
        with archive.open(info) as handle:
            data = handle.read(MAX_XML_BYTES + 1)
    except (RuntimeError, NotImplementedError, OSError, zipfile.BadZipFile) as exc:
        raise InvalidFormatError(f"XLSX {label} 无法解压: {exc}") from exc
    if len(data) > MAX_XML_BYTES:
        raise InvalidFormatError(f"XLSX {label} 超过 XML 大小上限")
    return data


def _check_archive(archive):
    infos = archive.infolist()
    if len(infos) > MAX_XLSX_ENTRIES:
        raise InvalidFormatError("XLSX 条目数量超过上限")
    total = sum(info.file_size for info in infos)
    if total > MAX_XLSX_TOTAL_BYTES:
        raise InvalidFormatError("XLSX 解压后大小超过上限")
    for info in infos:
        if info.flag_bits & 0x1:
            raise InvalidFormatError("XLSX 不支持加密条目")
        if info.file_size > MAX_XLSX_TOTAL_BYTES:
            raise InvalidFormatError("XLSX 单个条目超过解压上限")


def _relationship_target_allowed(target, base):
    target = target.replace("\\", "/")
    if not target:
        return None
    if re.match(r"\A[A-Za-z][A-Za-z0-9+.-]*:", target) or target.startswith("//"):
        return None
    if target.startswith("/"):
        path = target.lstrip("/")
    elif target.startswith("xl/"):
        path = target
    else:
        path = posixpath.normpath(posixpath.join(base, target))
    path = posixpath.normpath(path)
    if (not path or path.startswith("../") or path.startswith("/")
            or not path.startswith("xl/")):
        return None
    return path


def _reject_unsafe_xml(archive):
    for info in archive.infolist():
        name = info.filename.lower()
        if not (name.endswith(".xml") or name.endswith(".rels")):
            continue
        data = _read_member(archive, info.filename, info.filename)
        if data is not None and _has_dtd(data):
            raise InvalidFormatError(
                f"{info.filename} 包含不允许的 DTD/ENTITY 声明")


def _reject_external_relationships(archive):
    for info in archive.infolist():
        if not info.filename.lower().endswith(".rels"):
            continue
        data = _read_member(archive, info.filename, info.filename)
        if data is None:
            continue
        root = _parse_xml(data, info.filename)
        for node in root.iter():
            if _local(node.tag) != "Relationship":
                continue
            if (node.get("TargetMode") or "").strip().lower() == "external":
                raise InvalidFormatError("XLSX 不支持外部关系")
            target = node.get("Target") or ""
            if re.match(r"\A[A-Za-z][A-Za-z0-9+.-]*:", target) or target.startswith("//"):
                raise InvalidFormatError("XLSX 不支持外部关系")


def _first_sheet_path(archive):
    workbook = _read_member(archive, "xl/workbook.xml", "workbook", required=True)
    root = _parse_xml(workbook, "xl/workbook.xml")
    sheet = None
    for node in root.iter():
        if _local(node.tag) == "sheet":
            sheet = node
            break
    if sheet is None:
        raise InvalidFormatError("unsupported XLSX: 工作簿没有工作表")
    relationship_id = sheet.get(_REL_NS + "id") or sheet.get("r:id")
    if not relationship_id:
        raise InvalidFormatError("unsupported XLSX: 首个工作表缺少关系 ID")
    rels = _read_member(
        archive, "xl/_rels/workbook.xml.rels", "workbook relationships",
        required=True,
    )
    rel_root = _parse_xml(rels, "xl/_rels/workbook.xml.rels")
    target = None
    target_type = ""
    for node in rel_root.iter():
        if _local(node.tag) != "Relationship":
            continue
        if (node.get("TargetMode") or "").strip().lower() == "external":
            raise InvalidFormatError("XLSX 不支持外部关系")
        if node.get("Id") == relationship_id:
            target = node.get("Target")
            target_type = node.get("Type") or ""
    if not target:
        raise InvalidFormatError("unsupported XLSX: 无法定位首个工作表")
    if target_type and not target_type.rstrip("/").endswith("/worksheet"):
        raise InvalidFormatError("unsupported XLSX: 首个工作表类型不受支持")
    path = _relationship_target_allowed(target, "xl")
    if path is None:
        raise InvalidFormatError("unsupported XLSX: 工作表路径越界")
    try:
        archive.getinfo(path)
    except KeyError:
        raise InvalidFormatError(
            "unsupported XLSX: 首个工作表文件不存在") from None
    return path


def _rich_text(element):
    if element is None:
        return ""
    return "".join(
        node.text or "" for node in element.iter() if _local(node.tag) == "t"
    )


def _shared_strings(archive):
    data = _read_member(
        archive, "xl/sharedStrings.xml", "shared strings")
    if data is None:
        return []
    root = _parse_xml(data, "xl/sharedStrings.xml")
    return [
        _rich_text(node) for node in root if _local(node.tag) == "si"
    ]


def _column_index(reference):
    match = _CELL_REF_RE.fullmatch(reference or "")
    if match is None:
        raise InvalidFormatError(f"unsupported XLSX: 单元格引用无效 {reference!r}")
    index = 0
    for char in match.group(1).upper():
        index = index * 26 + (ord(char) - 64)
    index -= 1
    if index < 0 or index >= MAX_XLSX_COLUMNS:
        raise InvalidFormatError("unsupported XLSX: 单元格列超出上限")
    return index


def _numeric_text(raw):
    text = raw.strip()
    if not text or len(text) > 64:
        return text
    try:
        number = Decimal(text)
    except InvalidOperation:
        return text
    if not number.is_finite() or number.adjusted() > 15:
        return text
    if number == number.to_integral_value():
        return str(int(number))
    return text


def _cell_value(cell, shared, reference):
    formula = None
    value = None
    inline = None
    for node in cell:
        name = _local(node.tag)
        if name == "f":
            formula = node
        elif name == "v":
            value = node
        elif name == "is":
            inline = node
    if formula is not None and value is None:
        raise InvalidFormatError(
            f"XLSX 公式缺少缓存值 (cell {reference or '?'})")
    cell_type = (cell.get("t") or "n").strip().lower()
    if cell_type == "inlinestr":
        return _rich_text(inline) if inline is not None else (
            (value.text or "") if value is not None else "")
    if cell_type == "s":
        raw = (value.text or "").strip() if value is not None else ""
        if not raw.isdigit():
            raise InvalidFormatError("XLSX 共享字符串索引无效")
        index = int(raw)
        if index >= len(shared):
            raise InvalidFormatError("XLSX 共享字符串索引越界")
        return shared[index]
    if cell_type == "e":
        raise InvalidFormatError(
            f"XLSX 错误单元格 (cell {reference or '?'})")
    if cell_type == "str":
        return (value.text or "") if value is not None else ""
    if cell_type == "b":
        raw = (value.text or "").strip() if value is not None else ""
        return "1" if raw == "1" else "0" if raw == "0" else raw
    if value is None:
        return ""
    return _numeric_text(value.text or "")


def _worksheet_records(archive, path, shared):
    data = _read_member(archive, path, "worksheet", required=True)
    root = _parse_xml(data, path)
    sheet_data = None
    for node in root.iter():
        if _local(node.tag) == "sheetData":
            sheet_data = node
            break
    if sheet_data is None:
        return []
    records = []
    row_cursor = 0
    for row in sheet_data:
        if _local(row.tag) != "row":
            continue
        raw_row = row.get("r")
        if raw_row:
            if not raw_row.isdigit():
                raise InvalidFormatError("XLSX 行号无效")
            row_number = int(raw_row)
        else:
            row_number = row_cursor + 1
        if row_number < 1 or row_number > MAX_XLSX_ROWS:
            raise InvalidFormatError("XLSX 行号超出上限")
        row_cursor = row_number
        cells = []
        column_cursor = -1
        for cell in row:
            if _local(cell.tag) != "c":
                continue
            reference = cell.get("r")
            if reference:
                column = _column_index(reference)
            else:
                column = column_cursor + 1
            if column >= MAX_XLSX_COLUMNS:
                raise InvalidFormatError("XLSX 列号超出上限")
            while len(cells) < column:
                cells.append("")
            value = _cell_value(cell, shared, reference)
            if column < len(cells):
                cells[column] = value
            else:
                cells.append(value)
            column_cursor = column
        records.append((row_number, _clean_cells(cells)))
    return records


def _xlsx_records(data):
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise InvalidFormatError("XLSX 不是有效的 ZIP 文件") from exc
    try:
        _check_archive(archive)
        _reject_unsafe_xml(archive)
        _reject_external_relationships(archive)
        path = _first_sheet_path(archive)
        shared = _shared_strings(archive)
        return _worksheet_records(archive, path, shared)
    except (zipfile.BadZipFile, OSError) as exc:
        raise InvalidFormatError(f"XLSX 无法读取: {exc}") from exc
    finally:
        archive.close()


def _file_records(filename, file_base64):
    if not isinstance(filename, str) or not filename.strip():
        raise InvalidFormatError("filename 必须是非空文本")
    if file_base64 is None:
        raise InvalidFormatError("filename 与 file_base64 必须同时提供")
    extension = posixpath.splitext(filename.strip())[1].lower()
    data = _decode_base64(file_base64)
    if extension == ".xlsx":
        return _xlsx_records(data)
    if extension == ".csv":
        return _delimited_records(
            _decode_text(data, allow_gb18030=True), ",")
    if extension == ".tsv":
        return _delimited_records(
            _decode_text(data, allow_gb18030=False), "\t")
    if extension in (".txt", ".md"):
        return _guide_records(
            _decode_text(data, allow_gb18030=False))
    raise InvalidFormatError(
        f"不支持的文件类型: {extension or filename}")


def parse_import(text=None, *, filename=None, file_base64=None,
                 fallback_episode=None):
    """Decode text or an uploaded file into canonical rows and row errors."""
    fallback = (canvas_shots.DEFAULT_EPISODE
                if fallback_episode is None else fallback_episode)
    has_text = text is not None
    has_file = filename is not None or file_base64 is not None
    if has_text and has_file:
        raise InvalidFormatError(
            "text 与 filename/file_base64 不能同时提供")
    if not has_text and not has_file:
        raise InvalidFormatError(
            "必须提供 text 或 filename + file_base64")
    if has_text:
        if not isinstance(text, str):
            raise InvalidFormatError("text 必须是文本")
        records = _text_records(text)
        return _parse_records(records, fallback, mixed_legacy=True)
    if filename is None or file_base64 is None:
        raise InvalidFormatError(
            "filename 与 file_base64 必须同时提供")
    records = _file_records(filename, file_base64)
    return _parse_records(records, fallback)


def export_filename(episode):
    return f"storyboard-{episode}.csv"


def _guard_formula(value):
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _duration_text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def export_csv(project, episode):
    """Return the BOM-prefixed CSV body for one episode in displayed order."""
    shots = canvas_shots.list_shots(project, episode=episode)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(EXPORT_HEADER)
    for position, shot in enumerate(shots, 1):
        writer.writerow([
            _guard_formula(shot.get("episode_id", episode)),
            _guard_formula(shot.get("shot_number", "")),
            _guard_formula(shot.get("description", "")),
            _guard_formula(shot.get("shot_size", "")),
            _guard_formula(shot.get("camera_move", "")),
            _guard_formula(_duration_text(shot.get("planned_duration"))),
            _guard_formula(shot.get("characters", "")),
            _guard_formula(shot.get("scene", "")),
            _guard_formula(shot.get("narration", "")),
            _guard_formula(shot.get("audio_bgm", "")),
            _guard_formula(shot.get("notes", "")),
            position,
        ])
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")
