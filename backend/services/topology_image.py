"""Find verified raster pictures anchored to the topology worksheet."""
from __future__ import annotations

import hashlib
import posixpath
import zipfile
from io import BytesIO
from xml.etree import ElementTree

from PIL import Image


TOPOLOGY_SHEET = "系统拓扑图"
TEMPLATE_EXAMPLE_ID = "25158d378ec617bc1846349e8ba37433202fe91de366f57ad49c76e0a9bcc36f"
MAX_PICTURES = 8
MAX_BYTES = 12 * 1024 * 1024
MAX_SCANNED_BYTES = 48 * 1024 * 1024
MAX_PIXELS = 24_000_000
MAX_XML_BYTES = 2 * 1024 * 1024
RASTER_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "GIF": "image/gif", "WEBP": "image/webp"}
RELATIONSHIP_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _read_part(book, name, limit):
    member = book.getinfo(name)
    if member.file_size > limit:
        raise ValueError("Workbook part exceeds limit")
    with book.open(member) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Workbook part exceeds limit")
    return data


def _xml(book, name):
    data = _read_part(book, name, MAX_XML_BYTES)
    if b"<!DOCTYPE" in data.upper().replace(b"\x00", b""):
        raise ValueError("Workbook XML cannot use a DTD")
    return ElementTree.fromstring(data)


def _relationships(book, part, kind):
    parent, name = posixpath.split(part)
    rels = posixpath.join(parent, "_rels", f"{name}.rels")
    result = {}
    for rel in _xml(book, rels):
        if rel.get("TargetMode") == "External" or not rel.get("Type", "").endswith(f"/{kind}"):
            continue
        target = rel.get("Target", "")
        path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join(parent, target))
        if path.startswith("xl/"):
            result[rel.get("Id")] = path
    return result


def topology_images(book: zipfile.ZipFile):
    """Yield the image descriptor and bytes for each distinct submitted picture."""
    workbook_part = "xl/workbook.xml"
    try:
        sheet = next((item for item in _xml(book, workbook_part).findall(".//{*}sheet") if item.get("name") == TOPOLOGY_SHEET), None)
        if sheet is None:
            return
        worksheet_part = _relationships(book, workbook_part, "worksheet").get(sheet.get(RELATIONSHIP_NS + "id"))
        if not worksheet_part:
            return
        drawing = _xml(book, worksheet_part).find("{*}drawing")
        if drawing is None:
            return
        drawing_part = _relationships(book, worksheet_part, "drawing").get(drawing.get(RELATIONSHIP_NS + "id"))
        if not drawing_part:
            return
        image_targets = _relationships(book, drawing_part, "image")
        image_paths = dict.fromkeys(
            image_targets.get(blip.get(RELATIONSHIP_NS + "embed"), "")
            for picture in _xml(book, drawing_part).findall(".//{*}pic")
            for blip in picture.findall(".//{*}blip")
        )
    except (KeyError, OSError, ValueError, RuntimeError, ElementTree.ParseError, zipfile.BadZipFile):
        return

    seen = set()
    scanned_bytes = 0
    for path in (path for path in image_paths if path.startswith("xl/media/")):
        if len(seen) >= MAX_PICTURES:
            break
        try:
            size = book.getinfo(path).file_size
            if size > MAX_BYTES:
                continue
            if scanned_bytes + size > MAX_SCANNED_BYTES:
                break
            scanned_bytes += size
            data = _read_part(book, path, MAX_BYTES)
            image_id = hashlib.sha256(data).hexdigest()
            if image_id == TEMPLATE_EXAMPLE_ID or image_id in seen:
                continue
            with Image.open(BytesIO(data), formats=tuple(RASTER_TYPES)) as image:
                width, height = image.size
                if width * height > MAX_PIXELS:
                    continue
                media_type = RASTER_TYPES[image.format]
                image.load()
        except (KeyError, OSError, ValueError, SyntaxError, RuntimeError, EOFError, Image.DecompressionBombError, zipfile.BadZipFile):
            continue
        seen.add(image_id)
        yield {"id": image_id, "media_type": media_type, "width": width, "height": height}, data
