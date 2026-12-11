"""Map the document service's original coordinates to platform review blocks."""

import hashlib
import json
import lzma
import re
import time
import zipfile
import zlib
from datetime import date, time as clock_time, timedelta
from pathlib import Path
from xml.etree import ElementTree

from services.document_service_client import DocumentServiceError, PARSE_RESPONSE_LIMIT
from utils.text_utils import clean_text

from .doc_parser import (
    _column_metadata, _document_record, _looks_like_structured_header, _material_error_block, _structured_block, _txt_blocks,
)


_A1 = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
_TEMPORAL = re.compile(r"(?:\d{4}-\d{2}-\d{2}(?:T.*)?|\d{2}:\d{2}:\d{2}(?:\.\d+)?|PT[+-]?\d+(?:\.\d+)?(?:e[+-]?\d+)?S)")
_WARNING_HINTS = {
    "PDF_PAGE_NO_TEXT": "该页没有可提取的文字层",
    "PDF_TABLE_SKIPPED": "该页部分表格结构无法识别",
    "XLSX_ATTACHMENT_POSITION_UNAVAILABLE": "嵌入附件缺少单元格锚点",
    "WORD_PART_UNAVAILABLE": "部分页眉或页脚无法读取",
    "WORD_BLOCK_SKIPPED": "部分 Word 内容无法解析",
    "IMAGE_TEXT_NOT_EXTRACTED": "未从图片提取文字",
}
_WORD_SCOPE = ("word_part", "word_table_path", "word_textbox_path")
_WORD_XML = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_WORD_STYLES_LIMIT = 2 * 1024 * 1024
_TOC_STYLE = re.compile(r"TOC[1-9]", re.I)
_TOC_STYLE_NAME = re.compile(r"(?:TOC|目录)\s*[1-9]", re.I)


class _InvalidCoordinates(Exception):
    pass


def _require(condition):
    if not condition:
        raise _InvalidCoordinates


def _position(block):
    position = block["source_location"]
    _require(position is not None and position.get("origin") == "original")
    return position


def _compat(position, **keys):
    return {"page": None, "sheet": None, "row": None, "line": None, **position, **keys}


def _digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()[:24]


class _Adapter:
    def __init__(self, source, path, result, deadline):
        self.source = source
        self.path = path
        self.request_id = result["request_id"]
        self.deadline = deadline
        self.blocks = []
        self.display_size = 0
        self.markers = set()

    def check_deadline(self):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise DocumentServiceError("DOCUMENT_SERVICE_WORKER_TIMEOUT")

    def charge_display(self, count):
        self.display_size += count
        if self.display_size > PARSE_RESPONSE_LIMIT:
            raise DocumentServiceError("RESULT_LIMIT_EXCEEDED", 422, self.request_id)

    def add(self, kind, coordinate, position, text, *, cells=None, headers=None, prefix_header=False, **fields):
        if prefix_header:
            self.charge_display(sum(map(len, headers)) + len(headers))
            text = "表头：" + "\t".join(headers) + "\n" + text
        self.blocks.append({
            **_structured_block(self.path, text, position, f"docsvc::{kind}-{coordinate}",
                                _column_metadata(cells, headers) if cells is not None else [], headers),
            "source_type": kind,
            **fields,
        })

    def attachment(self, node, position):
        key = node.get("attachment_id")
        _require(bool(key) and key not in self.markers)
        self.markers.add(key)
        self.add("attachment", _digest([position, key]), position, "", attachment_id=key)

    def warning(self, warning, number):
        code = warning["code"] if warning["code"] in _WARNING_HINTS else "DOCUMENT_PARSE_WARNING"
        position = warning.get("source_location", {})
        position = _compat(position, page=position.get("page_number"), sheet=position.get("sheet_name"),
                           row=position.get("row_number"))
        self.add("warning", number, position, "", parse_warning=code,
                 parse_warning_hint=_WARNING_HINTS.get(code, "文档服务报告部分内容无法解析"))


def adapt_document_response(file_path: str, relative_path: str, result: dict, deadline: float | None) -> dict:
    """Use one validated response for full text and all evidence blocks."""
    adapter = _Adapter(Path(file_path), relative_path, result, deadline)
    kind = result["doc"]["format"]
    nodes = result["blocks"]
    review_text = None
    try:
        if kind == "txt":
            text = result["doc"]["text"]
            adapter.blocks = _txt_blocks(text.split("\n"), relative_path)
            for block in adapter.blocks:
                block["block_id"] = "docsvc::" + block["block_id"]
        elif kind == "xlsx":
            text = _excel_text(adapter, nodes)
        elif kind == "docx":
            text, review_text = _WordAdapter(adapter).text(nodes)
        else:
            _require(kind == "pdf")
            text = _pdf_text(adapter, nodes)
        # Compare before filtering navigation. Empty containers, markers and
        # warnings cannot account for non-empty text advertised by the service.
        text = clean_text(text)
        if result["doc"]["text"].strip():
            _require(bool(text))
        for number, warning in enumerate(result["warnings"], 1):
            adapter.warning(warning, number)
    except _InvalidCoordinates:
        raise DocumentServiceError("DOCUMENT_SERVICE_RESPONSE_INVALID", 200, adapter.request_id) from None
    adapter.check_deadline()
    doc = _document_record(file_path, text)
    if doc is None:
        error = DocumentServiceError("DOCUMENT_NO_USABLE_CONTENT", 422, adapter.request_id)
        adapter.blocks.append(_material_error_block(relative_path, error, error.file_hint))
    elif review_text is not None:
        doc["review_content"] = clean_text(review_text)
    adapter.check_deadline()
    return {"doc": doc, "blocks": adapter.blocks}


def _address(address):
    match = _A1.fullmatch(address or "")
    _require(match is not None)
    column = 0
    for letter in match[1]:
        column = column * 26 + ord(letter) - ord("A") + 1
    row = int(match[2])
    _require(column <= 16_384 and row <= 1_048_576)
    return row, column


def _merged_cells(adapter, ranges):
    covered, blanks = {}, set()
    size = 0
    for region in ranges:
        start, separator, end = region.partition(":")
        _require(not separator or bool(end))
        top, left = _address(start)
        bottom, right = _address(end or start)
        _require(top <= bottom and left <= right)
        size += (bottom - top + 1) * (right - left + 1)
        if size > 500_000:
            raise DocumentServiceError("RESULT_LIMIT_EXCEEDED", 422, adapter.request_id)
        for row in range(top, bottom + 1):
            covered.setdefault(row, []).append(region)
            offset = (row - 1) * 16_384
            blanks.update(range(offset + left + (row == top), offset + right + 1))
    return covered, blanks


def _excel_text(adapter, nodes):
    sheets, temporal_cells = [], {}
    names = set()
    for sheet in nodes:
        position = _position(sheet)
        name = position.get("sheet_name")
        _require(sheet["type"] == "sheet" and name and name.casefold() not in names)
        _require("row_number" not in position and "cell_address" not in position)
        names.add(name.casefold())
        covered, blanks = _merged_cells(adapter, sheet.get("merge_ranges", []))
        rows = []
        previous_row = 0
        for row in sheet.get("children", []):
            row_position = _position(row)
            _require(row_position.get("sheet_name") == name)
            if row["type"] == "attachment":
                if address := row_position.get("cell_address"):
                    anchor_row, _ = _address(address)
                    _require(anchor_row == row_position.get("row_number"))
                else:
                    _require("row_number" not in row_position)
                _require(not row.get("children"))
                adapter.attachment(row, _compat(row_position, sheet=name, row=row_position.get("row_number")))
                continue
            row_number = row_position.get("row_number", 0)
            _require(row["type"] == "sheet_row" and previous_row < row_number <= 1_048_576)
            _require("cell_address" not in row_position)
            previous_row = row_number
            cells, previous_column = {}, 0
            for cell in row.get("children", []):
                cell_position = _position(cell)
                _require(cell["type"] == "cell" and "value" in cell and not cell.get("children"))
                actual_row, column = _address(cell_position.get("cell_address"))
                _require(cell_position.get("sheet_name") == name and cell_position.get("row_number") == row_number)
                _require(actual_row == row_number and column > previous_column)
                previous_column = column
                if (row_number - 1) * 16_384 + column in blanks:
                    continue
                value = cell["value"]
                cells[column] = "" if value is None else str(value).strip()
                if isinstance(value, str) and _TEMPORAL.fullmatch(value):
                    temporal_cells.setdefault(name, []).append((row_number, column, cells))
            rows.append((row, row_number, cells, covered.get(row_number, [])))
        sheets.append((sheet, name, rows))

    _restore_excel_times(adapter, temporal_cells)
    parts = []
    for sheet, name, rows in sheets:
        header = None
        sheet_parts = []
        for row, number, sparse, merges in rows:
            if not any(sparse.values()):
                continue
            width = max(column for column, value in sparse.items() if value)
            adapter.charge_display(sum(map(len, sparse.values())) + width)
            cells = [sparse.get(column, "") for column in range(1, width + 1)]
            raw = "\t".join(cells)
            row_position = _compat(_position(row), sheet=name, row=number, sheet_hidden=sheet.get("hidden", False),
                                   row_hidden=row.get("hidden", False))
            if merges:
                row_position["merge_ranges"] = merges
            is_header = header is None and _looks_like_structured_header(cells)
            if is_header:
                header = cells
            context = header if not is_header else None
            adapter.add("sheet_row", f"{_digest(name)}-{number}", row_position, raw,
                        cells=cells, headers=context, prefix_header=bool(context))
            sheet_parts.append(raw)
        if sheet_parts:
            if parts:
                parts.append(f"=== {name} ===")
            parts.extend(sheet_parts)
        if sheet.get("merge_ranges") or sheet.get("hidden"):
            adapter.add("sheet", _digest(name), _compat(_position(sheet), sheet=name, sheet_hidden=sheet.get("hidden", False),
                                                       merge_ranges=sheet.get("merge_ranges", [])), "")
    return "\n".join(parts)


def _restore_excel_times(adapter, candidates):
    if not candidates:
        return
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException

    adapter.check_deadline()
    # The type check works only on the same bounded OOXML input accepted by the service.
    # Sparse coordinates can be inspected without materializing a rectangular range of blank cells.
    try:
        with zipfile.ZipFile(adapter.source) as package:
            entries = package.infolist()
            if len(entries) > 5_000 or sum(entry.file_size for entry in entries) > 128 * 1024 * 1024:
                raise DocumentServiceError("INPUT_LIMIT_EXCEEDED", 413, adapter.request_id)
        with adapter.source.open("rb") as stream:
            workbook = load_workbook(stream, data_only=True, keep_links=False)
    except (OSError, zipfile.BadZipFile, InvalidFileException, ValueError, KeyError, SyntaxError):
        raise DocumentServiceError("DOCUMENT_CORRUPT", 422, adapter.request_id) from None
    try:
        for name, cells in candidates.items():
            adapter.check_deadline()
            _require(name in workbook.sheetnames)
            sheet = workbook[name]
            for row, column, values in cells:
                actual = sheet.cell(row, column).value
                if isinstance(actual, (date, clock_time, timedelta)):
                    values[column] = str(actual)
    finally:
        workbook.close()


def _read_word_xml(package, name, limit):
    try:
        entry = package.getinfo(name)
        if entry.file_size > limit:
            return None
        with package.open(entry) as stream:
            data = stream.read(limit + 1)
        if len(data) > limit or b"<!DOCTYPE" in data.upper().replace(b"\x00", b""):
            return None
        return ElementTree.fromstring(data)
    except (OSError, EOFError, LookupError, ValueError, RuntimeError, zipfile.BadZipFile,
            lzma.LZMAError, zlib.error, ElementTree.ParseError):
        return None


def _word_toc_style_ids(styles):
    xml = _WORD_XML
    if styles is None or styles.tag != f"{xml}styles":
        return set()
    toc_ids, derived = set(), {}
    for style in styles.findall(f"{xml}style"):
        style_id = style.get(f"{xml}styleId")
        if not style_id or style.get(f"{xml}type", "paragraph") != "paragraph":
            continue
        name = style.find(f"{xml}name")
        if _TOC_STYLE.fullmatch(style_id) or (
            name is not None and _TOC_STYLE_NAME.fullmatch(name.get(f"{xml}val", "").strip())
        ):
            toc_ids.add(style_id)
        base = style.find(f"{xml}basedOn")
        if base is not None and (base_id := base.get(f"{xml}val")):
            derived.setdefault(base_id, []).append(style_id)

    # Follow the descendants of TOC styles once, including in cyclic style tables.
    pending = list(toc_ids)
    while pending:
        for style_id in derived.get(pending.pop(), ()):
            if style_id not in toc_ids:
                toc_ids.add(style_id)
                pending.append(style_id)
    return toc_ids


def _word_toc_paths(source):
    # Read only the OOXML roles. Text and physical positions come from the service response.
    try:
        with zipfile.ZipFile(source) as package:
            document = _read_word_xml(package, "word/document.xml", PARSE_RESPONSE_LIMIT)
            if document is None:
                return set(), None
            toc_ids = _word_toc_style_ids(_read_word_xml(package, "word/styles.xml", _WORD_STYLES_LIMIT))
    except (OSError, ValueError, zipfile.BadZipFile):
        return set(), None
    xml = _WORD_XML
    body, body_index = next(((node, number) for number, node in enumerate(document, 1)
                             if node.tag == f"{xml}body"), (None, None))
    if body is None:
        return set(), None
    result = set()
    pending = [(body, (body_index,), False)]
    while pending:
        node, path, in_toc = pending.pop()
        if node.tag == f"{xml}p":
            style = node.find(f"{xml}pPr/{xml}pStyle")
            style_id = style.get(f"{xml}val", "") if style is not None else ""
            if in_toc or style_id in toc_ids or _TOC_STYLE.fullmatch(style_id):
                result.add(path)
            continue
        if node.tag == f"{xml}sdt":
            gallery = node.find(f"{xml}sdtPr/{xml}docPartObj/{xml}docPartGallery")
            if gallery is not None and gallery.get(f"{xml}val", "").casefold() in {"table of contents", "目录"}:
                in_toc = True
        pending.extend((child, (*path, number), in_toc) for number, child in enumerate(node, 1))
    return result, body_index


class _WordAdapter:
    def __init__(self, adapter):
        self.adapter = adapter
        self.coordinates = set()
        self.toc_paths, self.body_index = _word_toc_paths(adapter.source)

    def is_navigation(self, position):
        if not self.toc_paths or position.get("word_part") or position.get("word_textbox_path"):
            return False
        path = position.get("word_xml_path") or [self.body_index, position["block_index"]]
        paths = position.get("word_paragraph_xml_paths") or [path]
        return all(tuple(path) in self.toc_paths for path in paths)

    def text(self, nodes):
        body, parts = [], []
        part_paths = set()
        for node in nodes:
            if node["type"] not in {"word_header", "word_footer"}:
                _require(not part_paths)
                body.append(node)
                continue
            position = _position(node)
            part = position.get("word_part", {})
            _require(node["type"] == f"word_{part.get('kind')}" and part.get("path") and part["path"] not in part_paths)
            _require(all(key not in position for key in _WORD_SCOPE[1:]))
            part_paths.add(part["path"])
            parts.append(node)
        paragraphs, tables, navigation = self.story_parts(body, None, "")
        body_text = self.story_text(paragraphs, tables)
        part_text = [self.story(node.get("children", []), node) for node in parts]
        text = "\n\n".join(filter(None, [body_text, *part_text]))
        if not navigation:
            return text, None
        review_body = self.story_text([paragraph for number, paragraph in enumerate(paragraphs)
                                       if number not in navigation], tables)
        return text, "\n\n".join(filter(None, [review_body, *part_text]))

    @staticmethod
    def story_text(paragraphs, tables):
        return "\n\n".join(filter(None, ["\n".join(paragraphs), *tables]))

    def story(self, nodes, owner=None, title=""):
        paragraphs, tables, _navigation = self.story_parts(nodes, owner, title)
        return self.story_text(paragraphs, tables)

    def story_parts(self, nodes, owner, title):
        paragraphs, tables = [], []
        navigation_paragraphs = set()
        in_cell = owner is not None and owner["type"] == "cell"
        paragraph_number = table_number = 0
        host = None
        for node in nodes:
            position = self.story_position(node, owner, host)
            kind = node["type"]
            # The legacy body ordinals count direct paragraphs and tables. Blocks in
            # revisions and content controls carry their physical XML coordinates.
            numbered = owner is not None or len(position.get("word_xml_path", [])) <= 2
            if kind == "paragraph":
                _require("text" in node and not node.get("children"))
                coordinate = self.coordinate(kind, position)
                paragraph = None
                if numbered:
                    paragraph = paragraph_number + 1
                    paragraph_number += len(position.get("word_paragraph_xml_paths", [])) or 1
                host = position
                text = clean_text(node["text"])
                navigation = not in_cell and self.is_navigation(position)
                if node.get("heading_level") and text and not navigation:
                    title = text
                if in_cell:
                    paragraphs.append(node["text"])
                elif text:
                    if navigation:
                        navigation_paragraphs.add(len(paragraphs))
                    paragraphs.append(text)
                    self.adapter.add(kind, coordinate, self.compat(position, paragraph=paragraph), text,
                                     section=title, **({"source_navigation": True} if navigation else {}))
            elif kind == "table":
                self.coordinate(kind, position)
                host = None
                table_number += numbered
                tables.append(self.table(node, table_number if numbered else None, title))
            elif kind == "word_textbox":
                self.coordinate(kind, position)
                text = self.story(node.get("children", []), node, title)
                (tables if in_cell else paragraphs).append(text)
            else:
                _require(kind in {"attachment", "image"} and not node.get("children"))
                if kind == "attachment":
                    self.adapter.attachment(node, self.compat(position))
        return paragraphs, tables, navigation_paragraphs

    def story_position(self, node, owner, host):
        position = _position(node)
        outer = _position(owner) if owner is not None else {}
        _require(position.get("word_part") == outer.get("word_part") and "block_index" in position)
        if owner is None and (xml_path := position.get("word_xml_path")):
            _require(len(xml_path) >= 2 and xml_path[1] == position["block_index"])
        if node["type"] == "word_textbox":
            path = position.get("word_textbox_path", [])
            _require(host is not None and path and path[:-1] == host.get("word_textbox_path", []))
            _require("word_table_path" not in position and "block_index" not in path[-1])
            anchor = path[-1].get("anchor_table_path")
            if "word_table_path" in host:
                self.cell_child_path(anchor, outer["word_table_path"])
                _require(anchor[:-1] == host["word_table_path"][:-1])
                _require(anchor[-1]["cell_block_index"] in self.fragment_indices(host, "cell_block_index"))
            else:
                _require(anchor is None)
            _require(position["block_index"] in self.fragment_indices(host, "block_index"))
        elif owner is not None and owner["type"] == "word_textbox":
            path = position.get("word_textbox_path", [])
            parent_path = outer["word_textbox_path"]
            _require(path and path[:-1] == parent_path[:-1] and "block_index" in path[-1])
            _require({k: v for k, v in path[-1].items() if k != "block_index"} == parent_path[-1])
            _require("word_table_path" not in position and position["block_index"] == outer["block_index"])
        elif owner is not None and owner["type"] == "cell":
            self.cell_child_path(position.get("word_table_path"), outer["word_table_path"])
            _require(position.get("word_textbox_path") == outer.get("word_textbox_path"))
            _require(position["block_index"] == outer["block_index"])
        else:
            _require(all(key not in position for key in _WORD_SCOPE[1:]))
        if fragments := position.get("word_paragraph_xml_paths"):
            _require(node["type"] == "paragraph" and all(path[:-1] == fragments[0][:-1] for path in fragments))
            _require(all(first[-1] < second[-1] for first, second in zip(fragments, fragments[1:])))
            _require(position.get("word_xml_path", fragments[0]) == fragments[0])
        return position

    @staticmethod
    def cell_child_path(path, parent):
        _require(path and path[:-1] == parent[:-1] and "cell_block_index" in path[-1])
        _require({k: v for k, v in path[-1].items() if k != "cell_block_index"} == parent[-1])

    @staticmethod
    def fragment_indices(host, key):
        if key == "cell_block_index":
            # A cell's compatibility block number excludes its properties node.
            index = host["word_table_path"][-1][key]
        else:
            index = host[key]
        fragments = host.get("word_paragraph_xml_paths", [])
        return {index, *(index + path[-1] - fragments[0][-1] for path in fragments)}

    def coordinate(self, kind, position):
        coordinate = _digest(position)
        _require((kind, coordinate) not in self.coordinates)
        self.coordinates.add((kind, coordinate))
        return coordinate

    @staticmethod
    def compat(position, **keys):
        keys.setdefault("paragraph", None)
        part = position.get("word_part")
        if part:
            keys.update(section=part["section_number"], part=part["kind"])
        if position.get("word_textbox_path"):
            keys["part"] = "text_box"
        return _compat(position, **keys)

    def table(self, table, table_number, title):
        position = _position(table)
        rows = table.get("children", [])
        previous_row = 0
        continuation = {}
        header = None
        parts = []
        for visible_row, row in enumerate(rows, 1):
            row_position = _position(row)
            path = row_position.get("word_table_path", [])
            _require(row["type"] == "table_row" and path and path[:-1] == position.get("word_table_path", []))
            original_row = path[-1].get("row_number", 0)
            _require(set(path[-1]) == {"row_number"} and original_row > previous_row)
            self.same_story(row_position, position)
            previous_row = original_row
            continuation = {col: value for col, value in continuation.items() if value[1] >= visible_row}
            values = {col: value[0] for col, value in continuation.items()}
            extra, paragraph_paths = [], []
            previous_column = 0
            for cell in row.get("children", []):
                source = _position(cell)
                cell_path = source.get("word_table_path", [])
                _require(cell["type"] == "cell" and cell_path and cell_path[:-1] == path[:-1])
                _require(set(cell_path[-1]) == {"row_number", "column_number"}
                         and cell_path[-1]["row_number"] == original_row)
                self.same_story(source, row_position)
                column = cell_path[-1]["column_number"]
                end_column = column + cell.get("column_span", 1)
                end_row = visible_row + cell.get("row_span", 1) - 1
                _require(previous_column < column < end_column <= 16_385 and end_row <= len(rows))
                previous_column = end_column - 1
                cell_children = cell.get("children", [])
                paragraphs, nested, _navigation = self.story_parts(cell_children, cell, title)
                value = clean_text("\n".join(paragraphs))
                for col in range(column, end_column):
                    _require(col not in values)
                    values[col] = value
                    if end_row > visible_row:
                        continuation[col] = (value, end_row)
                extra.extend(nested)
                paragraph_paths.extend(p["source_location"] for p in cell_children if p["type"] == "paragraph"
                                       and any(key in p["source_location"] for key in ("word_xml_path", "word_paragraph_xml_paths")))
            width = max(values, default=0)
            self.adapter.charge_display(width + sum(map(len, values.values())))
            cells = [values.get(col, "") for col in range(1, width + 1)]
            text = "\t".join(cells)
            parts.extend([text, *extra])
            coordinate = self.coordinate("table_row", row_position)
            if any(cells):
                is_header = header is None and (row.get("is_header") or _looks_like_structured_header(cells))
                if is_header:
                    header = cells
                context = header if not is_header else None
                location = self.compat(row_position, table=table_number, row=visible_row)
                if paragraph_paths:
                    location["word_cell_paragraphs"] = paragraph_paths
                self.adapter.add("table_row", coordinate, location, text, cells=cells if context else None, headers=context,
                                 prefix_header=bool(context), section=title)
        return "\n".join(parts)

    @staticmethod
    def same_story(position, parent):
        for key in ("block_index", "word_part", "word_textbox_path"):
            _require(position.get(key) == parent.get(key))
        if prefix := parent.get("word_xml_path"):
            _require(position.get("word_xml_path", [])[:len(prefix)] == prefix)


def _pdf_text(adapter, pages):
    parts = []
    for number, page in enumerate(pages, 1):
        position = _position(page)
        _require(page["type"] == "pdf_page" and position.get("page_number") == number)
        dimensions = {key: page[key] for key in ("page_width", "page_height") if key in page}
        page_bounds = (0, 0, page["page_width"], page["page_height"]) if len(dimensions) == 2 else None
        lines = []
        tables = []
        for node in page.get("children", []):
            location = _pdf_position(node, number, page_bounds)
            if node["type"] == "text":
                _require(bool(node.get("text", "").strip()) and not node.get("children"))
                line = len(lines) + 1
                _require(location.get("line_number", line) == line)
                lines.append(node["text"])
                adapter.add("pdf_line", f"{number}-{line}", _compat(location, page=number, line=line, line_number=line),
                            node["text"])
            else:
                _require(node["type"] == "table")
                tables.append(node)
        text = "\n".join(lines)
        adapter.add("pdf_page", number, _compat(position, page=number, **dimensions), text)
        if lines:
            parts.append(text)
        for table_number, table in enumerate(tables, 1):
            _pdf_rows(adapter, table, number, table_number)
    _require(bool(parts))
    return "\n".join(parts)


def _pdf_position(node, page, parent_bounds=None):
    position = _position(node)
    _require(position.get("page_number") == page and "bbox" in position)
    x0, y0, x1, y1 = position["bbox"]
    _require(x0 <= x1 and y0 <= y1)
    if parent_bounds is not None:
        left, top, right, bottom = parent_bounds
        # The service rounds locations to thousandths of a point.
        _require(left - 0.001 <= x0 and top - 0.001 <= y0 and x1 <= right + 0.001 and y1 <= bottom + 0.001)
    return position


def _pdf_rows(adapter, table, page, table_number):
    header = None
    table_bounds = _position(table)["bbox"]
    for row_number, row in enumerate(table.get("children", []), 1):
        position = _pdf_position(row, page, table_bounds)
        _require(row["type"] == "table_row")
        cells = []
        for cell in row.get("children", []):
            _require(cell["type"] == "cell" and "text" in cell and not cell.get("children"))
            if cell["source_location"] is not None:
                _pdf_position(cell, page, position["bbox"])
            else:
                _require(not cell["text"])
            cells.append(clean_text(cell["text"]))
        if not any(cells):
            continue
        prefix_header = header is not None
        if header is None:
            header = cells
        adapter.add("table_row", f"{page}-{table_number}-{row_number}",
                    _compat(position, page=page, table=table_number, row=row_number), "\t".join(cells),
                    cells=cells, headers=header, prefix_header=prefix_header)
