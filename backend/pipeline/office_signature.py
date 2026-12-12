"""Identify mislabeled legacy Office files for actionable errors only."""
from pathlib import Path

import olefile


def legacy_office_suffix(source: Path) -> str | None:
    try:
        with source.open("rb") as handle:
            if handle.read(8) != olefile.MAGIC:
                return None
        with olefile.OleFileIO(source) as compound:
            if compound.exists("EncryptedPackage"):
                return None
            if compound.exists("WordDocument"):
                return ".doc"
            if compound.exists("Workbook") or compound.exists("Book"):
                return ".xls"
    except (OSError, ValueError):
        return None
    return None
