"""Migration CLI contracts without writing any configured database."""
import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

spec = importlib.util.spec_from_file_location("migration_cli", Path(__file__).resolve().parents[1] / "scripts" / "migrate_sqlite_to_postgresql.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


class MigrationCLITest(unittest.TestCase):
    def invoke(self, source, extra):
        target = Mock(dialect=SimpleNamespace(name="postgresql"))
        with patch.object(sys, "argv", ["migrate", "--source", str(source), *extra]), patch.object(cli, "engine", target), patch.object(cli, "upgrade_schema") as upgrade, patch.object(cli, "transfer", return_value={"mode": "dry_run", "tables": {}, "unmapped_tables": []}) as transfer, redirect_stdout(io.StringIO()) as output:
            cli.main()
        return target, upgrade, transfer, output.getvalue()

    def test_preview_does_not_initialize_without_flag(self):
        with tempfile.NamedTemporaryFile() as source:
            target, upgrade, transfer, output = self.invoke(source.name, [])
        upgrade.assert_not_called()
        self.assertFalse(transfer.call_args.kwargs["apply"])
        self.assertIn("预检通过", output)
        target.dispose.assert_called_once()

    def test_explicit_schema_initialization(self):
        with tempfile.NamedTemporaryFile() as source:
            target, upgrade, transfer, output = self.invoke(source.name, ["--init-schema"])
        upgrade.assert_called_once_with(target)
        self.assertFalse(transfer.call_args.kwargs["apply"])

    def test_apply_requires_backup_before_schema_changes(self):
        with tempfile.NamedTemporaryFile() as source:
            with patch.object(sys, "argv", ["migrate", "--source", source.name, "--apply", "--init-schema"]), patch.object(cli, "engine", Mock(dialect=SimpleNamespace(name="postgresql"))), patch.object(cli, "upgrade_schema") as upgrade, patch.object(cli, "transfer") as transfer, patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    cli.main()
        self.assertEqual(1, raised.exception.code)
        upgrade.assert_not_called()
        transfer.assert_not_called()

    def test_apply_passes_explicit_options(self):
        with tempfile.NamedTemporaryFile() as source:
            target, upgrade, transfer, output = self.invoke(source.name, ["--apply", "--backup", "backup.db", "--allow-unmapped-tables", "--repair-missing-summary-source"])
        self.assertTrue(transfer.call_args.kwargs["apply"])
        self.assertEqual(Path("backup.db"), transfer.call_args.kwargs["backup_path"])
        self.assertTrue(transfer.call_args.kwargs["allow_unmapped_tables"])
        self.assertTrue(transfer.call_args.kwargs["repair_missing_summary_source"])


if __name__ == "__main__":
    unittest.main()
