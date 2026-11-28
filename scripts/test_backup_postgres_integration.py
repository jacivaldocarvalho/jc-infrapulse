"""Optional E2.1 round trip against a disposable PostgreSQL tmpfs container."""

import hashlib
import json
import os
import secrets
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from backup_postgres import capture


@unittest.skipUnless(
    os.environ.get("INFRAPULSE_RUN_BACKUP_INTEGRATION") == "1",
    "Set INFRAPULSE_RUN_BACKUP_INTEGRATION=1 for disposable Docker test",
)
class DisposablePostgresTests(unittest.TestCase):
    def test_real_custom_dump_from_disposable_database(self) -> None:
        name = f"infrapulse-backup-test-{secrets.token_hex(6)}"
        password = secrets.token_hex(24)
        environment = dict(os.environ)
        environment["POSTGRES_PASSWORD"] = password
        environment["POSTGRES_USER"] = "backup_test"
        environment["POSTGRES_DB"] = "backup_test"
        command = [
            "docker",
            "run",
            "--detach",
            "--rm",
            "--name",
            name,
            "--tmpfs",
            "/var/lib/postgresql/data",
            "--publish",
            "127.0.0.1::5432",
            "--env",
            "POSTGRES_PASSWORD",
            "--env",
            "POSTGRES_USER",
            "--env",
            "POSTGRES_DB",
            "postgres:17-bookworm",
        ]
        subprocess.run(
            command,
            env=environment,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
        try:
            deadline = time.monotonic() + 60
            while True:
                ready = subprocess.run(
                    ["docker", "exec", name, "pg_isready", "-U", "backup_test"],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                if ready.returncode == 0:
                    break
                if time.monotonic() >= deadline:
                    self.fail("Disposable PostgreSQL did not become ready")
                time.sleep(1)
            subprocess.run(
                [
                    "docker",
                    "exec",
                    "-i",
                    name,
                    "psql",
                    "-U",
                    "backup_test",
                    "-d",
                    "backup_test",
                    "-v",
                    "ON_ERROR_STOP=1",
                ],
                input=(
                    b"CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY); "
                    b"INSERT INTO alembic_version VALUES ('0002'); "
                    b"CREATE TABLE e21_sample (id integer PRIMARY KEY); "
                    b"INSERT INTO e21_sample VALUES (1);"
                ),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=10,
            )
            mapping = subprocess.run(
                ["docker", "port", name, "5432/tcp"],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            ).stdout.strip()
            port = int(mapping.rsplit(":", 1)[1])
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                directory = root / "captures"
                directory.mkdir(mode=0o700)
                passfile = root / "pgpass"
                passfile.write_text(
                    f"127.0.0.1:{port}:backup_test:backup_test:{password}\n"
                )
                passfile.chmod(0o600)
                published = capture(
                    directory,
                    passfile,
                    "backup_test",
                    "127.0.0.1",
                    port,
                    "backup_test",
                    30,
                    disposable_test_data=True,
                )
                manifest = json.loads((published / "manifest.json").read_text())
                self.assertGreater(manifest["archive_bytes"], 0)
                self.assertFalse(manifest["external_backup_valid"])
                self.assertEqual(manifest["scope"], "local_capture_only")
                self.assertEqual(manifest["database"], "backup_test")
                self.assertEqual(manifest["alembic_revision"], "0002")
                self.assertTrue(manifest["postgresql_version"].startswith("17."))
                for tool in ("pg_dump", "pg_restore", "psql"):
                    self.assertIn("17.", manifest["tool_versions"][tool])
                archive = published / "database.dump"
                self.assertEqual(manifest["archive_bytes"], archive.stat().st_size)
                self.assertEqual(
                    manifest["archive_sha256"],
                    hashlib.sha256(archive.read_bytes()).hexdigest(),
                )
                self.assertEqual(published.stat().st_mode & 0o777, 0o700)
                self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
                self.assertEqual(
                    (published / "manifest.json").stat().st_mode & 0o777, 0o600
                )
                self.assertEqual(
                    (directory / ".capture.lock").stat().st_mode & 0o777, 0o600
                )
                self.assertFalse(list(directory.glob(".capture-*")))
                self.assertEqual(list(directory.glob("capture-*")), [published])
                listing = subprocess.run(
                    ["pg_restore", "--list", str(published / "database.dump")],
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=10,
                ).stdout
                self.assertIn("e21_sample", listing)
            self.assertFalse(root.exists())
        finally:
            subprocess.run(
                ["docker", "stop", name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=30,
            )
