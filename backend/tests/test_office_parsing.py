"""ZIP encoding and legacy Office identification remain platform responsibilities."""

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
from pipeline.archive_handler import _fix_filename
from pipeline.office_signature import legacy_office_suffix


class OfficeSignatureTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_legacy_zip_filename_uses_captured_encoding(self):
        filename = "材料.txt"
        member = zipfile.ZipInfo(filename.encode("gbk").decode("cp437"))
        with config.settings_scope({"ZIP_FILENAME_ENCODING": "gbk"}):
            self.assertEqual(_fix_filename(member), filename)
        with config.settings_scope({"ZIP_FILENAME_ENCODING": "cp437"}):
            self.assertEqual(_fix_filename(member), member.filename)
        member.flag_bits = 0x800
        with config.settings_scope({"ZIP_FILENAME_ENCODING": "gbk"}):
            self.assertEqual(_fix_filename(member), member.filename)

    def test_legacy_format_detection_checks_streams_not_extension_or_embedded_zip(self):
        source = self.root / "legacy.docx"
        source.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"compound document")
        for kind, stream, expected in (("word", "WordDocument", ".doc"), ("excel", "Workbook", ".xls"), ("excel", "Book", ".xls")):
            compound = MagicMock()
            compound.__enter__.return_value.exists.side_effect = lambda name: name == stream
            with self.subTest(kind=kind, stream=stream), patch("olefile.OleFileIO", return_value=compound):
                self.assertEqual(legacy_office_suffix(source), expected)

    def test_encrypted_office_container_is_not_mistaken_for_legacy_doc(self):
        source = self.root / "encrypted.docx"
        source.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"encrypted package")
        compound = MagicMock()
        compound.__enter__.return_value.exists.side_effect = lambda name: name in {"EncryptedPackage", "EncryptionInfo"}
        with patch("olefile.OleFileIO", return_value=compound):
            self.assertIsNone(legacy_office_suffix(source))

    def test_invalid_compound_container_preserves_original_format(self):
        source = self.root / "corrupt.docx"
        source.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"not a valid compound file")
        self.assertIsNone(legacy_office_suffix(source))
