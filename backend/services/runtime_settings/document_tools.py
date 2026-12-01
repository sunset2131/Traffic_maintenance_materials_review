"""Resolve installed Office tools for one settings snapshot."""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from config import ANTIWORD_MAP, ANTIWORD_PATH, OFFICE_AUTOMATION_ENABLED, OFFICE_AUTOMATION_TIMEOUT, ZIP_FILENAME_ENCODING, settings_scope

_DEPLOYED_LIBREOFFICE = os.environ.get("LIBREOFFICE_PATH", "")
_DEPLOYED_ANTIWORD = ANTIWORD_PATH
_TOOL_ROOTS = (
    *os.environ.get("SETTINGS_TOOL_ROOTS", "").split(os.pathsep),
    *(os.environ.get(name, "") for name in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")),
)
_STARTUP_PATH = tuple(os.environ.get("PATH", os.defpath).split(os.pathsep))
_LIBREOFFICE_NAMES = ("soffice.exe", "soffice.com", "libreoffice.exe") if os.name == "nt" else ("soffice", "libreoffice")
_ANTIWORD_NAMES = ("antiword.exe",) if os.name == "nt" else ("antiword",)


@dataclass(frozen=True)
class DocumentTools:
    libreoffice: str | None
    antiword: str | None
    antiword_map: str
    office_automation_enabled: bool
    timeout: int
    zip_filename_encoding: str
    rejected_settings: tuple[str, ...]


def _local_path(value: str) -> Path | None:
    if not isinstance(value, str) or any(ord(character) < 32 for character in value):
        return None
    path = Path(value)
    if not path.is_absolute() or path.drive.startswith(("\\", "/")) or ":" in str(path)[len(path.drive):]:
        return None
    if str(path).startswith(("\\\\", "//")) or ".." in path.parts:
        return None
    return path


def _resolved_path(path: Path) -> Path | None:
    try:
        return _local_path(str(path.resolve(strict=True)))
    except (OSError, RuntimeError, ValueError):
        return None


def _directories(entries) -> tuple[Path, ...]:
    paths = []
    for entry in entries:
        path = _local_path(entry)
        resolved = _resolved_path(path) if path else None
        if resolved and resolved.is_dir():
            paths.append(resolved)
    return tuple(paths)


def _installed_file(path: Path, names: tuple[str, ...]) -> Path | None:
    if path.name.casefold() not in names:
        return None
    resolved = _resolved_path(path)
    if resolved and resolved.name.casefold() in names and resolved.is_file() and os.access(resolved, os.X_OK):
        return resolved
    return None


def _resolve_executable(value: str, deployed: str, names: tuple[str, ...], roots: tuple[Path, ...]) -> tuple[str | None, bool]:
    if value:
        path = _local_path(value)
        candidate = _installed_file(path, names) if path else None
        if path and candidate:
            if any(path.is_relative_to(root) and candidate.is_relative_to(root) for root in roots):
                return str(candidate), False
            if value == deployed and candidate.is_relative_to(path.parent):
                return str(candidate), False
        if value == deployed and value.casefold() not in {*names, *(Path(name).stem for name in names)}:
            return None, True

    rejected = bool(value and value != deployed)
    search_dirs = tuple(directory for directory in _directories(_STARTUP_PATH) if directory != Path.cwd().resolve())
    for name in names:
        for directory in search_dirs:
            candidate = _installed_file(directory / name, names)
            if candidate and (not rejected or any(candidate.is_relative_to(root) for root in (*search_dirs, *roots))):
                return str(candidate), rejected
    return None, rejected


def resolve_document_tools(values: Mapping | None = None, *, fallback_timeout: int = OFFICE_AUTOMATION_TIMEOUT) -> DocumentTools:
    with settings_scope(values) as snapshot:
        roots = _directories(_TOOL_ROOTS)
        libreoffice, libreoffice_rejected = _resolve_executable(
            snapshot.get("LIBREOFFICE_PATH", _DEPLOYED_LIBREOFFICE), _DEPLOYED_LIBREOFFICE, _LIBREOFFICE_NAMES, roots,
        )
        antiword, antiword_rejected = _resolve_executable(
            snapshot.get("ANTIWORD_PATH", _DEPLOYED_ANTIWORD), _DEPLOYED_ANTIWORD, _ANTIWORD_NAMES, roots,
        )
        mapping = snapshot.get("ANTIWORD_MAP", ANTIWORD_MAP)
        mapping_rejected = not isinstance(mapping, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", mapping)
        return DocumentTools(
            libreoffice=libreoffice,
            antiword=antiword,
            antiword_map="UTF-8.txt" if mapping_rejected else mapping,
            office_automation_enabled=snapshot.get("OFFICE_AUTOMATION_ENABLED", OFFICE_AUTOMATION_ENABLED),
            timeout=snapshot.get("OFFICE_AUTOMATION_TIMEOUT", fallback_timeout),
            zip_filename_encoding=snapshot.get("ZIP_FILENAME_ENCODING", ZIP_FILENAME_ENCODING),
            rejected_settings=tuple(key for key, rejected in (
                ("LIBREOFFICE_PATH", libreoffice_rejected),
                ("ANTIWORD_PATH", antiword_rejected),
                ("ANTIWORD_MAP", mapping_rejected),
            ) if rejected),
        )


def document_tools_probe(values: Mapping) -> dict:
    """Inspect installed tools without launching conversions or returning local paths."""
    tools = resolve_document_tools(values)
    available = {"libreoffice": bool(tools.libreoffice), "antiword": bool(tools.antiword), "word": False, "excel": False}
    if tools.office_automation_enabled and sys.platform == "win32":
        from pipeline.office_worker import _office_executable

        for kind in ("word", "excel"):
            try:
                available[kind] = bool(_office_executable(kind))
            except (OSError, ImportError):
                pass
    labels = {"libreoffice": "LibreOffice", "antiword": "Antiword", "word": "Word", "excel": "Excel"}
    installed = "、".join(labels[kind] for kind, ready in available.items() if ready)
    if tools.rejected_settings:
        status, message = "unavailable", "部分文档工具配置未通过校验。"
    elif installed:
        status, message = "ok", f"可用工具：{installed}。"
    else:
        status, message = "unavailable", "未检测到可用的文档工具。"
    return {"status": status, "message": message, **available, "rejected_settings": list(tools.rejected_settings)}
