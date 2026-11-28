"""Failure-safe E2.1 tests; all capture bytes are synthetic and disposable."""

import fcntl
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backup_postgres import capture


class CaptureTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "captures"
        self.root.mkdir(mode=0o700)
        self.passfile = Path(temporary.name) / "pgpass"
        self.passfile.write_text("test:5432:test:test:synthetic\n")
        self.passfile.chmod(0o600)
        self.metadata_patch = patch(
            "backup_postgres._metadata",
            return_value={"postgresql_version": "17.11", "alembic_revision": "0002"},
        )
        versions = patch("backup_postgres._output", return_value="PostgreSQL 17.11")
        self.metadata_patch.start()
        versions.start()
        self.addCleanup(self.metadata_patch.stop)
        self.addCleanup(versions.stop)

    def run_capture(self) -> Path:
        return capture(
            self.root,
            self.passfile,
            "test",
            "test",
            5432,
            "test",
            2,
            disposable_test_data=True,
        )

    def fake_run(self, command: list[str], *_args: object, **_kwargs: object) -> None:
        if command[0] == "pg_dump":
            Path(command[command.index("--file") + 1]).write_bytes(b"synthetic archive")

    def test_publishes_private_local_capture_with_checksum(self) -> None:
        with patch("backup_postgres._run", side_effect=self.fake_run) as process:
            published = self.run_capture()
        archive = published / "database.dump"
        manifest = json.loads((published / "manifest.json").read_text())
        self.assertEqual(manifest["archive_bytes"], len(b"synthetic archive"))
        self.assertEqual(manifest["scope"], "local_capture_only")
        self.assertFalse(manifest["external_backup_valid"])
        self.assertEqual(manifest["postgresql_version"], "17.11")
        self.assertEqual(manifest["alembic_revision"], "0002")
        self.assertEqual(
            set(manifest["tool_versions"]), {"pg_dump", "pg_restore", "psql"}
        )
        self.assertEqual(
            manifest["archive_sha256"], hashlib.sha256(b"synthetic archive").hexdigest()
        )
        self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
        self.assertEqual((published / "manifest.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual(published.stat().st_mode & 0o777, 0o700)
        self.assertEqual(
            process.call_args_list[1].args[0][0:2], ["pg_restore", "--list"]
        )

    def test_concurrent_run_does_not_replace_previous_capture(self) -> None:
        with patch("backup_postgres._run", side_effect=self.fake_run):
            previous = self.run_capture()
        descriptor = os.open(self.root / ".capture.lock", os.O_RDWR)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # flock is per open file description, so a second open in this process conflicts.
            with self.assertRaises(BlockingIOError):
                self.run_capture()
        finally:
            os.close(descriptor)
        self.assertTrue(previous.exists())
        self.assertEqual(len(list(self.root.glob("capture-*"))), 1)

    def test_interrupted_dump_keeps_previous_capture(self) -> None:
        with patch("backup_postgres._run", side_effect=self.fake_run):
            previous = self.run_capture()
        with (
            patch(
                "backup_postgres._run",
                side_effect=subprocess.TimeoutExpired("pg_dump", 2),
            ),
            self.assertRaises(subprocess.TimeoutExpired),
        ):
            self.run_capture()
        self.assertTrue(previous.exists())
        self.assertEqual(len(list(self.root.glob(".capture-*"))), 0)

    def test_keyboard_interrupt_cleans_staging(self) -> None:
        with (
            patch("backup_postgres._run", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.run_capture()
        self.assertFalse(list(self.root.glob(".capture-*")))
        self.assertFalse(list(self.root.glob("capture-*")))

    def test_preexisting_orphan_is_not_deleted(self) -> None:
        orphan = self.root / ".capture-preexisting"
        orphan.mkdir(mode=0o700)
        (orphan / "inspect-me").write_text("synthetic")
        with patch("backup_postgres._run", side_effect=self.fake_run):
            published = self.run_capture()
        self.assertTrue(published.exists())
        self.assertEqual((orphan / "inspect-me").read_text(), "synthetic")

    def test_corrupt_archive_fails_list_check(self) -> None:
        def corrupt(command: list[str], *_args: object, **_kwargs: object) -> None:
            if command[0] == "pg_dump":
                Path(command[command.index("--file") + 1]).write_bytes(b"corrupt")
            else:
                raise subprocess.CalledProcessError(1, command)

        with (
            patch("backup_postgres._run", side_effect=corrupt),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            self.run_capture()
        self.assertEqual(len(list(self.root.glob("capture-*"))), 0)

    def test_io_failure_before_publication_keeps_previous_capture(self) -> None:
        with patch("backup_postgres._run", side_effect=self.fake_run):
            previous = self.run_capture()
        with (
            patch("backup_postgres._run", side_effect=self.fake_run),
            patch("backup_postgres._sync_directory", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            self.run_capture()
        self.assertTrue(previous.exists())
        self.assertEqual(len(list(self.root.glob("capture-*"))), 1)

    def test_rejects_public_permissions(self) -> None:
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            self.run_capture()

    def test_rejects_archive_made_public_by_dump(self) -> None:
        def public_dump(command: list[str], *_args: object, **_kwargs: object) -> None:
            if command[0] == "pg_dump":
                archive = Path(command[command.index("--file") + 1])
                archive.write_bytes(b"synthetic archive")
                archive.chmod(0o644)

        with (
            patch("backup_postgres._run", side_effect=public_dump),
            self.assertRaises(ValueError),
        ):
            self.run_capture()
        self.assertFalse(list(self.root.glob("capture-*")))

    def test_rejects_real_database_even_with_confirmation(self) -> None:
        with self.assertRaises(ValueError):
            capture(
                self.root,
                self.passfile,
                "infrapulse",
                "test",
                5432,
                "test",
                2,
                disposable_test_data=True,
            )

    def test_rejects_capture_without_disposable_confirmation(self) -> None:
        with self.assertRaises(ValueError):
            capture(self.root, self.passfile, "test", "test", 5432, "test", 2)

    def test_metadata_requires_alembic_revision(self) -> None:
        self.metadata_patch.stop()
        from backup_postgres import _metadata

        with (
            patch("backup_postgres._output", return_value="17.11\t"),
            self.assertRaises(ValueError),
        ):
            _metadata({}, "test", "test", 5432, "test", 2)

    def test_metadata_parses_server_and_revision(self) -> None:
        self.metadata_patch.stop()
        from backup_postgres import _metadata

        with patch("backup_postgres._output", return_value="17.11\t0002"):
            self.assertEqual(
                _metadata({}, "test", "test", 5432, "test", 2),
                {"postgresql_version": "17.11", "alembic_revision": "0002"},
            )

    def test_revision_change_prevents_publication(self) -> None:
        with (
            patch(
                "backup_postgres._metadata",
                side_effect=[
                    {"postgresql_version": "17.11", "alembic_revision": "0002"},
                    {"postgresql_version": "17.11", "alembic_revision": "0003"},
                ],
            ),
            patch("backup_postgres._run", side_effect=self.fake_run),
            self.assertRaises(ValueError),
        ):
            self.run_capture()
        self.assertFalse(list(self.root.glob("capture-*")))

    def test_parent_fsync_failure_removes_new_set(self) -> None:
        from backup_postgres import _sync_directory

        failed = [False]

        def fail_once(path: Path) -> None:
            if path == self.root and not failed[0]:
                failed[0] = True
                raise OSError("parent fsync failed")
            _sync_directory(path)

        with (
            patch("backup_postgres._run", side_effect=self.fake_run),
            patch("backup_postgres._sync_directory", side_effect=fail_once),
            self.assertRaises(OSError),
        ):
            self.run_capture()
        self.assertFalse(list(self.root.glob("capture-*")))


if __name__ == "__main__":
    unittest.main()
