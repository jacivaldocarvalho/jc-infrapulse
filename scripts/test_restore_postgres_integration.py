"""E3.1 isolated PostgreSQL 17 restore; Docker containers and data are disposable."""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import UUID

from backup_external import publish_simulated, verify_simulated
from backup_postgres import capture
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import SecretStr
from restore_encrypted import restore_encrypted
from restore_postgres import restore_local
from test_backup_external import _gpg, _new_key, _stop_agents
from validate_restore import Settings, validate_functional_restore

ROOT = Path(__file__).resolve().parents[1]


def _docker(command: list[str], *, environment: dict[str, str] | None = None) -> str:
    return subprocess.run(
        ["docker", *command],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        check=True,
        timeout=45,
    ).stdout.strip()


def _sql(container: str, database: str, statement: str) -> str:
    return _docker(
        [
            "exec",
            container,
            "psql",
            "-XAt",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "admin_test",
            "-d",
            database,
            "-c",
            statement,
        ]
    )


@unittest.skipUnless(
    os.environ.get("INFRAPULSE_RUN_BACKUP_INTEGRATION") == "1",
    "Set INFRAPULSE_RUN_BACKUP_INTEGRATION=1 for disposable Docker test",
)
class DisposableRestoreTests(unittest.TestCase):
    def test_isolated_restore_privileges_rollback_and_integrity(self) -> None:
        suffix = secrets.token_hex(6)
        cluster = f"infrapulse-e31-{suffix}"
        source = f"{cluster}-source"
        target = f"{cluster}-target"
        password = secrets.token_hex(24)
        run_id = os.environ.get("INFRAPULSE_RECOVERY_TEST_RUN")
        labels = ["--label", f"infrapulse.recovery-test={run_id}"] if run_id else []
        started: list[str] = []
        try:
            for name, database in ((source, "source_test"), (target, "restore_test")):
                environment = dict(
                    os.environ,
                    POSTGRES_PASSWORD=password,
                    POSTGRES_USER="admin_test",
                    POSTGRES_DB=database,
                )
                _docker(
                    [
                        "run",
                        "--detach",
                        "--rm",
                        *labels,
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
                        "postgres",
                        "-c",
                        f"cluster_name={cluster}",
                    ],
                    environment=environment,
                )
                started.append(name)
            deadline = time.monotonic() + 60
            for name, database in ((source, "source_test"), (target, "restore_test")):
                while True:
                    status = subprocess.run(
                        [
                            "docker",
                            "exec",
                            name,
                            "pg_isready",
                            "-U",
                            "admin_test",
                            "-d",
                            database,
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                        timeout=5,
                    )
                    if status.returncode == 0:
                        break
                    if time.monotonic() > deadline:
                        self.fail("Disposable PostgreSQL did not become ready")
                    time.sleep(1)
            source_port = int(_docker(["port", source, "5432/tcp"]).rsplit(":", 1)[1])
            target_port = int(_docker(["port", target, "5432/tcp"]).rsplit(":", 1)[1])
            with tempfile.TemporaryDirectory(prefix="infrapulse-e31-") as temporary:
                root = Path(temporary)
                passfile = root / "pgpass"
                passfile.write_text(
                    f"127.0.0.1:{source_port}:source_test:admin_test:{password}\n"
                    f"127.0.0.1:{target_port}:restore_test:admin_test:{password}\n"
                )
                passfile.chmod(0o600)
                env = dict(
                    os.environ,
                    POSTGRES_HOST="127.0.0.1",
                    POSTGRES_PORT=str(source_port),
                    POSTGRES_DB="source_test",
                    POSTGRES_USER="admin_test",
                    POSTGRES_PASSWORD=password,
                )
                subprocess.run(
                    [sys.executable, "-m", "alembic", "upgrade", "head"],
                    cwd=ROOT / "backend",
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=True,
                    timeout=30,
                )
                service_id = "11111111-1111-4111-8111-111111111111"
                check_id = "22222222-2222-4222-8222-222222222222"
                _sql(
                    source,
                    "source_test",
                    (
                        "INSERT INTO services (id,name,url,check_interval_seconds,timeout_seconds,is_active) "
                        f"VALUES ('{service_id}','Synthetic','http://127.0.0.1/health',60,5,false); "
                        "INSERT INTO check_results (id,service_id,checked_at,status,http_status_code,response_time_ms) "
                        f"VALUES ('{check_id}','{service_id}',now(),'UP',200,12.5)"
                    ),
                )
                captures = root / "captures"
                captures.mkdir(mode=0o700)
                published = capture(
                    captures,
                    passfile,
                    "source_test",
                    "127.0.0.1",
                    source_port,
                    "admin_test",
                    30,
                    disposable_test_data=True,
                )
                before_marker_at = datetime.fromisoformat(
                    _sql(
                        source,
                        "source_test",
                        f"SELECT checked_at FROM check_results WHERE id='{check_id}'",
                    )
                )
                capture_completed_at = datetime.fromisoformat(
                    json.loads((published / "manifest.json").read_text())[
                        "completed_at_utc"
                    ]
                )
                after_id = "33333333-3333-4333-8333-333333333333"
                _sql(
                    source,
                    "source_test",
                    "INSERT INTO check_results "
                    "(id,service_id,checked_at,status,http_status_code,response_time_ms) "
                    f"VALUES ('{after_id}','{service_id}',now(),'UP',200,11.0)",
                )
                after_marker_at = datetime.fromisoformat(
                    _sql(
                        source,
                        "source_test",
                        f"SELECT checked_at FROM check_results WHERE id='{after_id}'",
                    )
                )
                incident_at = datetime.now(UTC)
                incident_monotonic = time.monotonic()
                archive = published / "database.dump"
                before = hashlib.sha256(archive.read_bytes()).hexdigest()
                manifest_before = hashlib.sha256(
                    (published / "manifest.json").read_bytes()
                ).hexdigest()
                _sql(
                    target,
                    "restore_test",
                    "CREATE ROLE writer_test NOLOGIN NOSUPERUSER NOCREATEDB; GRANT CONNECT ON DATABASE restore_test TO writer_test",
                )

                def run_restore() -> dict[str, object]:
                    return restore_local(
                        published,
                        passfile,
                        database="restore_test",
                        host="127.0.0.1",
                        port=target_port,
                        user="admin_test",
                        restore_role="writer_test",
                        expected_cluster_name=cluster,
                        expected_revision="0002",
                        disposable_test_data=True,
                    )

                with self.assertRaises(subprocess.CalledProcessError):
                    run_restore()
                self.assertEqual(
                    _sql(
                        target,
                        "restore_test",
                        "SELECT count(*) FROM pg_class WHERE relname IN ('services','check_results','alembic_version')",
                    ),
                    "0",
                )
                _sql(
                    target,
                    "restore_test",
                    "GRANT USAGE, CREATE ON SCHEMA public TO writer_test",
                )
                _sql(
                    target,
                    "restore_test",
                    "CREATE FUNCTION e31_fail_second() RETURNS event_trigger "
                    "LANGUAGE plpgsql SECURITY DEFINER AS $$ BEGIN "
                    "IF (SELECT count(*) FROM pg_class WHERE relname IN "
                    "('services','check_results','alembic_version')) >= 2 "
                    "THEN RAISE EXCEPTION 'synthetic restore interruption'; END IF; "
                    "END $$; "
                    "CREATE EVENT TRIGGER e31_fail_second ON ddl_command_end "
                    "WHEN TAG IN ('CREATE TABLE') EXECUTE FUNCTION e31_fail_second()",
                )
                with self.assertRaises(subprocess.CalledProcessError):
                    run_restore()
                self.assertEqual(
                    _sql(
                        target,
                        "restore_test",
                        "SELECT count(*) FROM pg_class WHERE relname IN ('services','check_results','alembic_version')",
                    ),
                    "0",
                )
                _sql(
                    target,
                    "restore_test",
                    "DROP EVENT TRIGGER e31_fail_second; DROP FUNCTION e31_fail_second()",
                )
                result = run_restore()
                self.assertTrue(result["isolated_restore_completed"])
                self.assertIs(result["external_backup_valid"], False)
                self.assertEqual(result["alembic_revision"], "0002")
                self.assertEqual(
                    _sql(target, "restore_test", "SELECT count(*) FROM services"), "1"
                )
                self.assertEqual(
                    _sql(target, "restore_test", "SELECT count(*) FROM check_results"),
                    "1",
                )
                self.assertEqual(
                    _sql(
                        target,
                        "restore_test",
                        "SELECT count(*) FROM check_results c LEFT JOIN services s ON s.id=c.service_id WHERE s.id IS NULL",
                    ),
                    "0",
                )
                self.assertEqual(
                    _sql(
                        target,
                        "restore_test",
                        "SELECT count(*) FROM pg_constraint WHERE contype='f' AND conrelid='check_results'::regclass",
                    ),
                    "1",
                )
                with self.assertRaises(ValueError):
                    run_restore()
                self.assertEqual(
                    hashlib.sha256(archive.read_bytes()).hexdigest(), before
                )
                self.assertEqual(
                    hashlib.sha256(
                        (published / "manifest.json").read_bytes()
                    ).hexdigest(),
                    manifest_before,
                )
                self.assertEqual(
                    _sql(source, "source_test", "SELECT count(*) FROM check_results"),
                    "2",
                )
                homes = [
                    root / name for name in ("recipient", "public", "signer", "trusted")
                ]
                scratch_context = tempfile.TemporaryDirectory(
                    prefix="infrapulse-e32-test-", dir="/dev/shm"
                )
                self.addCleanup(scratch_context.cleanup)
                scratch_root = Path(scratch_context.name)
                for home in homes:
                    home.mkdir(mode=0o700)
                try:
                    recipient = _new_key(homes[0], "RecipientE32Integration")
                    signer = _new_key(homes[2], "SignerE32Integration")
                    _gpg(
                        homes[1], ["--import"], _gpg(homes[0], ["--export", recipient])
                    )
                    _gpg(homes[3], ["--import"], _gpg(homes[2], ["--export", signer]))
                    simulated = root / "simulated"
                    simulated.mkdir(mode=0o700)
                    object_dir = publish_simulated(
                        published, simulated, homes[1], recipient
                    )
                    verify_simulated(object_dir, homes[0], recipient, homes[2], signer)
                    object_hashes = {
                        name: hashlib.sha256(
                            (object_dir / name).read_bytes()
                        ).hexdigest()
                        for name in (
                            "capture.gpg",
                            "object.json",
                            "receipt.json",
                            "receipt.sig",
                        )
                    }
                    _sql(target, "restore_test", "CREATE DATABASE encrypted_test")
                    _sql(
                        target,
                        "encrypted_test",
                        "GRANT CONNECT ON DATABASE encrypted_test TO writer_test; "
                        "GRANT USAGE, CREATE ON SCHEMA public TO writer_test",
                    )
                    passfile.write_text(
                        passfile.read_text()
                        + f"127.0.0.1:{target_port}:encrypted_test:admin_test:{password}\n"
                    )
                    passfile.chmod(0o600)

                    def run_encrypted() -> dict[str, object]:
                        return restore_encrypted(
                            object_dir,
                            homes[0],
                            recipient,
                            homes[3],
                            signer,
                            passfile,
                            database="encrypted_test",
                            host="127.0.0.1",
                            port=target_port,
                            user="admin_test",
                            restore_role="writer_test",
                            expected_cluster_name=cluster,
                            expected_revision="0002",
                            disposable_test_data=True,
                            scratch_root=scratch_root,
                        )

                    _sql(
                        target,
                        "encrypted_test",
                        "CREATE FUNCTION e32_fail_second() RETURNS event_trigger "
                        "LANGUAGE plpgsql SECURITY DEFINER AS $$ BEGIN "
                        "IF (SELECT count(*) FROM pg_class WHERE relname IN "
                        "('services','check_results','alembic_version')) >= 2 "
                        "THEN RAISE EXCEPTION 'synthetic encrypted restore interruption'; END IF; "
                        "END $$; "
                        "CREATE EVENT TRIGGER e32_fail_second ON ddl_command_end "
                        "WHEN TAG IN ('CREATE TABLE') EXECUTE FUNCTION e32_fail_second()",
                    )
                    with self.assertRaises(subprocess.CalledProcessError):
                        run_encrypted()
                    self.assertEqual(
                        _sql(
                            target,
                            "encrypted_test",
                            "SELECT count(*) FROM pg_class WHERE relname IN ('services','check_results','alembic_version')",
                        ),
                        "0",
                    )
                    _sql(
                        target,
                        "encrypted_test",
                        "DROP EVENT TRIGGER e32_fail_second; DROP FUNCTION e32_fail_second()",
                    )
                    encrypted_result = run_encrypted()
                    self.assertTrue(encrypted_result["isolated_restore_completed"])
                    self.assertIs(encrypted_result["external_backup_valid"], False)
                    settings = Settings(
                        metrics_enabled=False,
                        telemetry_enabled=False,
                        postgres_host="127.0.0.1",
                        postgres_port=target_port,
                        postgres_db="encrypted_test",
                        postgres_user="admin_test",
                        postgres_password=SecretStr(password),
                    )

                    def validate(expected_checks: int) -> dict[str, object]:
                        return validate_functional_restore(
                            settings,
                            encrypted_result,
                            expected_cluster_name=cluster,
                            expected_revision="0002",
                            service_id=UUID(service_id),
                            before_marker_id=UUID(check_id),
                            after_marker_id=UUID(after_id),
                            before_marker_at=before_marker_at,
                            after_marker_at=after_marker_at,
                            capture_completed_at=capture_completed_at,
                            incident_at=incident_at,
                            incident_monotonic=incident_monotonic,
                            expected_services=1,
                            expected_checks=expected_checks,
                            disposable_test_data=True,
                        )

                    validation = validate(1)
                    self.assertTrue(validation["functional_recovery_completed"])
                    self.assertIs(validation["external_backup_valid"], False)
                    self.assertIs(validation["rpo_rto_proven"], False)
                    for key in (
                        "synthetic_loss_seconds",
                        "capture_age_at_incident_seconds",
                        "incident_to_functional_recovery_seconds",
                    ):
                        measurement = validation[key]
                        assert isinstance(measurement, float)
                        self.assertGreater(measurement, 0)
                    print(
                        "E3.3 synthetic measurements (seconds): "
                        f"capture_age={validation['capture_age_at_incident_seconds']:.3f}, "
                        f"loss={validation['synthetic_loss_seconds']:.3f}, "
                        f"recovery={validation['incident_to_functional_recovery_seconds']:.3f}"
                    )

                    original_get = TestClient.get

                    def unavailable_ready(
                        client: TestClient, url: str, **kwargs: Any
                    ) -> Response:
                        if url == "/ready":
                            return Response(503, json={"status": "not_ready"})
                        return original_get(client, url, **kwargs)

                    with (
                        patch.object(TestClient, "get", unavailable_ready),
                        self.assertRaises(ValueError),
                    ):
                        validate(1)
                    with self.assertRaises(ValueError):
                        validate(2)
                    _sql(
                        target,
                        "encrypted_test",
                        "INSERT INTO check_results "
                        "(id,service_id,checked_at,status,http_status_code,response_time_ms) "
                        f"VALUES ('{after_id}','{service_id}',now(),'UP',200,11.0)",
                    )
                    with self.assertRaises(ValueError):
                        validate(2)
                    _sql(
                        target,
                        "encrypted_test",
                        f"DELETE FROM check_results WHERE id='{after_id}'",
                    )
                    self.assertEqual(
                        _sql(target, "encrypted_test", "SELECT count(*) FROM services"),
                        "1",
                    )
                    self.assertEqual(
                        _sql(
                            target,
                            "encrypted_test",
                            "SELECT count(*) FROM check_results",
                        ),
                        "1",
                    )
                    self.assertEqual(
                        _sql(
                            target,
                            "encrypted_test",
                            "SELECT count(*) FROM check_results c LEFT JOIN services s ON s.id=c.service_id WHERE s.id IS NULL",
                        ),
                        "0",
                    )
                    for name, digest in object_hashes.items():
                        self.assertEqual(
                            hashlib.sha256(
                                (object_dir / name).read_bytes()
                            ).hexdigest(),
                            digest,
                        )
                    self.assertFalse(list(scratch_root.iterdir()))
                finally:
                    _stop_agents(tuple(homes))
                    scratch_context.cleanup()
                self.assertFalse(scratch_root.exists())
            self.assertFalse(root.exists())
        finally:
            for name in reversed(started):
                subprocess.run(
                    ["docker", "stop", name],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=30,
                )
