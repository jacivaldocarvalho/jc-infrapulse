"""E3.1 validation and transaction tests use only synthetic captures."""

import hashlib
import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from restore_postgres import restore_local


class RestoreValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.capture = root / "capture-synthetic"
        self.capture.mkdir(mode=0o700)
        self.archive = self.capture / "database.dump"
        self.archive.write_bytes(b"PGDMP synthetic bytes")
        self.archive.chmod(0o600)
        self.manifest = self.capture / "manifest.json"
        self.data = {
            "format": "pg_dump-custom",
            "database": "source_test",
            "scope": "local_capture_only",
            "external_backup_valid": False,
            "archive_bytes": self.archive.stat().st_size,
            "archive_sha256": hashlib.sha256(self.archive.read_bytes()).hexdigest(),
            "alembic_revision": "0002",
            "postgresql_version": "17.11",
            "tool_versions": {
                tool: f"{tool} (PostgreSQL) 17.11"
                for tool in ("pg_dump", "pg_restore", "psql")
            },
        }
        self.write_manifest()
        self.passfile = root / "pgpass"
        self.passfile.write_text("127.0.0.1:5432:restore_test:admin_test:synthetic\n")
        self.passfile.chmod(0o600)

    def write_manifest(self) -> None:
        self.manifest.write_text(json.dumps(self.data))
        self.manifest.chmod(0o600)

    def restore(self) -> dict[str, object]:
        return restore_local(
            self.capture,
            self.passfile,
            database="restore_test",
            host="127.0.0.1",
            port=5432,
            user="admin_test",
            restore_role="writer_test",
            expected_cluster_name="infrapulse-e31-aaaaaaaaaaaa",
            expected_revision="0002",
            disposable_test_data=True,
        )

    def test_rejects_corrupt_capture_before_connection(self) -> None:
        self.archive.write_bytes(b"corrupt")
        with patch("restore_postgres._output") as output, self.assertRaises(ValueError):
            self.restore()
        output.assert_not_called()

    def test_rejects_incompatible_revision_and_version(self) -> None:
        for field, value in (
            ("alembic_revision", "0001"),
            ("postgresql_version", "16.9"),
        ):
            with self.subTest(field=field):
                self.data[field] = value
                self.write_manifest()
                with (
                    patch("restore_postgres._output") as output,
                    self.assertRaises(ValueError),
                ):
                    self.restore()
                output.assert_not_called()
                self.data[field] = "0002" if field == "alembic_revision" else "17.11"

    def test_rejects_non_disposable_destination(self) -> None:
        with self.assertRaises(ValueError):
            restore_local(
                self.capture,
                self.passfile,
                database="production",
                host="127.0.0.1",
                port=5432,
                user="admin_test",
                restore_role="writer_test",
                expected_cluster_name="infrapulse-e31-aaaaaaaaaaaa",
                expected_revision="0002",
                disposable_test_data=True,
            )

    def test_rejects_nonempty_database_before_restore(self) -> None:
        def query(command: list[str], _env: dict[str, str], _timeout: int) -> str:
            text = " ".join(command)
            if "SHOW server_version" in text:
                return "17.11"
            if "pg_restore --version" in text:
                return "pg_restore (PostgreSQL) 17.11"
            if "SHOW cluster_name" in text:
                return "infrapulse-e31-aaaaaaaaaaaa"
            if "FROM pg_roles" in text:
                return "0,0,0"
            return "1"

        with (
            patch("restore_postgres._output", side_effect=query),
            patch("restore_postgres._run") as run,
            self.assertRaises(ValueError),
        ):
            self.restore()
        run.assert_not_called()

    def test_pg_restore_reads_only_verified_private_snapshot(self) -> None:
        source_bytes = self.archive.read_bytes()
        snapshot_path: Path | None = None

        def query(command: list[str], _env: dict[str, str], _timeout: int) -> str:
            text = " ".join(command)
            if "SHOW server_version" in text:
                return "17.11"
            if "pg_restore --version" in text:
                return "pg_restore (PostgreSQL) 17.11"
            if "SHOW cluster_name" in text:
                return "infrapulse-e31-aaaaaaaaaaaa"
            if "FROM pg_roles" in text:
                return "0,0,0"
            if "SELECT version_num" in text:
                return "0002"
            return "0"

        def run(command: list[str], _env: dict[str, str], _timeout: int) -> None:
            nonlocal snapshot_path
            snapshot_path = Path(command[-1])
            self.assertNotEqual(snapshot_path, self.archive)
            self.assertEqual(snapshot_path.read_bytes(), source_bytes)
            self.assertEqual(stat.S_IMODE(snapshot_path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(snapshot_path.parent.stat().st_mode), 0o700)

        with (
            patch("restore_postgres._output", side_effect=query),
            patch("restore_postgres._run", side_effect=run),
        ):
            result = self.restore()
        self.assertTrue(result["isolated_restore_completed"])
        self.assertIsNotNone(snapshot_path)
        assert snapshot_path is not None
        self.assertFalse(snapshot_path.exists())
        self.assertEqual(self.archive.read_bytes(), source_bytes)

    def test_changed_source_before_snapshot_is_rejected(self) -> None:
        def query(command: list[str], _env: dict[str, str], _timeout: int) -> str:
            text = " ".join(command)
            if "SHOW server_version" in text:
                return "17.11"
            if "pg_restore --version" in text:
                return "pg_restore (PostgreSQL) 17.11"
            if "SHOW cluster_name" in text:
                return "infrapulse-e31-aaaaaaaaaaaa"
            if "FROM pg_roles" in text:
                return "0,0,0"
            if "FROM pg_namespace WHERE" in text:
                self.archive.write_bytes(b"changed after initial validation")
            return "0"

        with (
            patch("restore_postgres._output", side_effect=query),
            patch("restore_postgres._run") as run,
            self.assertRaises(ValueError),
        ):
            self.restore()
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
