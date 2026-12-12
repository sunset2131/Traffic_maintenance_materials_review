"""Validate and read ZIP members for item materials and evidence comparisons."""
import os
import re
import stat
import time
import unicodedata
import zipfile
from pathlib import PurePosixPath, PureWindowsPath

from pipeline.archive_handler import _fix_filename, _should_ignore, _zip_datetime, is_legacy_office_file
from pipeline.doc_parser import SUPPORTED_EXTS
from services.material_workbooks import account_filename

MAX_ARCHIVE_ENTRIES = 5000
MAX_ARCHIVE_BYTES = 500 * 1024 * 1024
MAX_MEMBER_BYTES = 100 * 1024 * 1024
_SENSITIVE_PATH = re.compile(r"账号|账户|口令|密码")


class ArchiveGap(ValueError):
    pass


def _member_path(name):
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or PureWindowsPath(normalized).drive or any(ord(char) < 32 for char in normalized):
        raise ArchiveGap("ARCHIVE_MEMBER_PATH_UNSAFE")
    parts = [part.rstrip(" .") for part in path.parts]
    if not parts or any(not part or ":" in part for part in parts):
        raise ArchiveGap("ARCHIVE_MEMBER_PATH_UNSAFE")
    return "/".join(path.parts)


def canonical_path(name):
    parts = [part.rstrip(" .") for part in _member_path(name).split("/")]
    for position, part in enumerate(parts):
        if re.match(r"^\d+[.．、 -]", part):
            return "/".join(parts[position:])
    return "/".join(parts)


def _archive_stamp(stream):
    value = os.fstat(stream.fileno())
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)


def _identity(entry):
    return (entry.orig_filename, entry.header_offset, entry.CRC, entry.file_size, entry.flag_bits,
            entry.compress_type, entry.compress_size, entry.external_attr)


def _scan_archive(root, item, deadline, *, catalog_dirs=None):
    """Catalog mode keeps full paths and unsupported files, including skipped legacy Office names."""
    if item.get("type") == "gap":
        raise ArchiveGap("SOURCE_CHAIN_INCOMPLETE")
    if not item.get("path"):
        raise ArchiveGap("ARCHIVE_MISSING")
    path = (root / item["path"]).resolve()
    if root not in path.parents:
        raise ArchiveGap("ARCHIVE_PATH_UNSAFE")
    if not path.is_file():
        raise ArchiveGap("ARCHIVE_MISSING")
    with path.open("rb") as stream, zipfile.ZipFile(stream) as archive:
        stamp = _archive_stamp(stream)
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_ENTRIES or sum(entry.file_size for entry in entries) > MAX_ARCHIVE_BYTES:
            raise ArchiveGap("ARCHIVE_LIMIT")
        seen, additions = set(), {}
        for ordinal, entry in enumerate(entries):
            if time.monotonic() >= deadline:
                raise TimeoutError()
            if "\x00" in entry.orig_filename:
                raise ArchiveGap("ARCHIVE_MEMBER_PATH_UNSAFE")
            repaired = _fix_filename(entry)
            member = _member_path(repaired)
            directory = entry.is_dir() or repaired.endswith("\\")
            if catalog_dirs is not None:
                if _should_ignore(repaired.replace("\\", "/")):
                    continue
                # Match the directory tree created by archive_handler before domain detection.
                if directory or ("/" in member and not is_legacy_office_file(member)):
                    catalog_dirs.add(member if directory else member.rsplit("/", 1)[0])
            if directory:
                continue
            canonical = canonical_path(member) if catalog_dirs is None else member
            suffix = PurePosixPath(canonical).suffix.lower()
            if PurePosixPath(member).name.startswith("~$"):
                continue
            if catalog_dirs is None and suffix not in SUPPORTED_EXTS and not is_legacy_office_file(member):
                continue
            key = unicodedata.normalize("NFC", canonical).casefold()
            if key in seen:
                raise ArchiveGap("ARCHIVE_MEMBER_CONFLICT")
            seen.add(key)
            additions[key] = {
                "file": member, "canonical_path": canonical, "suffix": suffix,
                "source_run_id": item["run_id"], "archive": path, "stamp": stamp, "ordinal": ordinal,
                "identity": _identity(entry), "modified_at": _zip_datetime(entry),
                "sensitive": bool(_SENSITIVE_PATH.search(unicodedata.normalize("NFKC", member)) or account_filename(repaired)),
            }
        return additions


def _read_member(item):
    with item["archive"].open("rb") as stream, zipfile.ZipFile(stream) as archive:
        if _archive_stamp(stream) != item["stamp"]:
            raise ArchiveGap("ARCHIVE_CHANGED")
        entries = archive.infolist()
        if item["ordinal"] >= len(entries) or _identity(entry := entries[item["ordinal"]]) != item["identity"]:
            raise ArchiveGap("ARCHIVE_CHANGED")
        with archive.open(entry) as source:
            content = source.read(MAX_MEMBER_BYTES + 1)
        if len(content) != entry.file_size:
            raise ArchiveGap("ARCHIVE_MEMBER_UNREADABLE")
        return content


def _member_error(item):
    _name, _offset, _crc, size, flags, _method, _compressed_size, attributes = item["identity"]
    if size > MAX_MEMBER_BYTES or len(item["file"]) > 1024:
        return "ARCHIVE_MEMBER_LIMIT"
    if flags & 1:
        return "ARCHIVE_MEMBER_ENCRYPTED"
    if stat.S_ISLNK(attributes >> 16):
        return "ARCHIVE_MEMBER_UNSAFE"
    return None
