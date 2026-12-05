"""E3.1: restore a disposable E2.1 capture into an empty PostgreSQL 17 test DB.

No production destination, external validity, cutover, or deletion is supported.
"""

import hashlib
import os
import re
import stat
import subprocess
import tempfile
import time
from pathlib import Path

from backup_external import _capture, _hash, _private_directory

_TEST_NAME = re.compile(r"[a-z][a-z0-9_]*_test\Z")


def _output(command: list[str], environment: dict[str, str], timeout: int) -> str:
    result = subprocess.run(
        command,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        check=True,
        timeout=timeout,
    )
    return result.stdout.strip()


def _run(command: list[str], environment: dict[str, str], timeout: int) -> None:
    subprocess.run(
        command,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=timeout,
    )


def restore_local(
    capture_dir: Path,
    passfile: Path,
    *,
    database: str,
    host: str,
    port: int,
    user: str,
    restore_role: str,
    expected_cluster_name: str,
    expected_revision: str,
    timeout: int = 120,
    disposable_test_data: bool = False,
    scratch_root: Path | None = None,
) -> dict[str, object]:
    """Verify a local capture and restore with transactional DDL in a new test DB."""
    if (
        not disposable_test_data
        or host != "127.0.0.1"
        or not 1 <= port <= 65535
        or timeout < 1
        or not _TEST_NAME.fullmatch(database)
        or not _TEST_NAME.fullmatch(user)
        or not _TEST_NAME.fullmatch(restore_role)
        or not re.fullmatch(r"infrapulse-e31-[0-9a-f]{12}", expected_cluster_name)
        or database == user
        or database == restore_role
        or user == restore_role
        or expected_revision != "0002"
    ):
        raise ValueError(
            "E3.1 requires a distinct disposable PostgreSQL 17 test DB and roles"
        )
    details = passfile.lstat()
    if (
        not stat.S_ISREG(details.st_mode)
        or details.st_uid != os.getuid()
        or details.st_nlink != 1
        or stat.S_IMODE(details.st_mode) != 0o600
    ):
        raise ValueError("Expected owned private libpq passfile")
    if scratch_root is not None:
        _private_directory(scratch_root)
    archive, manifest_path, manifest = _capture(capture_dir)
    manifest_digest = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    tool_versions = manifest.get("tool_versions")
    if (
        manifest.get("format") != "pg_dump-custom"
        or manifest.get("database") == database
        or manifest.get("alembic_revision") != expected_revision
        or not str(manifest.get("postgresql_version", "")).startswith("17.")
        or not isinstance(tool_versions, dict)
        or any(
            not str(tool_versions.get(tool, "")).startswith(tool + " (PostgreSQL) 17.")
            for tool in ("pg_dump", "pg_restore", "psql")
        )
    ):
        raise ValueError(
            "Incompatible capture format, PostgreSQL version, or Alembic revision"
        )
    environment = dict(os.environ)
    environment.pop("PGPASSWORD", None)
    for key in ("PGSERVICE", "PGSERVICEFILE", "PGHOSTADDR", "PGOPTIONS"):
        environment.pop(key, None)
    environment["PGPASSFILE"] = str(passfile.resolve())
    connection = [
        "--host",
        host,
        "--port",
        str(port),
        "--username",
        user,
        "--dbname",
        database,
        "--no-password",
    ]
    server = _output(
        [
            "psql",
            "-XAt",
            "-v",
            "ON_ERROR_STOP=1",
            *connection,
            "-c",
            "SHOW server_version",
        ],
        environment,
        timeout,
    )
    client = _output(["pg_restore", "--version"], environment, timeout)
    if not server.startswith("17.") or not client.startswith(
        "pg_restore (PostgreSQL) 17."
    ):
        raise ValueError("Restore requires PostgreSQL 17 server and client")
    cluster = _output(
        [
            "psql",
            "-XAt",
            "-v",
            "ON_ERROR_STOP=1",
            *connection,
            "-c",
            "SHOW cluster_name",
        ],
        environment,
        timeout,
    )
    if cluster != expected_cluster_name:
        raise ValueError("Destination is not the approved disposable cluster")
    role_query = (
        "SELECT rolsuper::int || ',' || rolcreatedb::int || ',' || rolcanlogin::int "
        "FROM pg_roles WHERE rolname = '" + restore_role + "'"
    )
    if (
        _output(
            ["psql", "-XAt", "-v", "ON_ERROR_STOP=1", *connection, "-c", role_query],
            environment,
            timeout,
        )
        != "0,0,0"
    ):
        raise ValueError(
            "Restore role must exist without superuser, createdb, or login"
        )
    nonempty = _output(
        [
            "psql",
            "-XAt",
            "-v",
            "ON_ERROR_STOP=1",
            *connection,
            "-c",
            (
                "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname NOT IN ('pg_catalog','information_schema') "
                "AND n.nspname NOT LIKE 'pg_toast%' AND c.relkind IN ('r','p','v','m','S','f')"
            ),
        ],
        environment,
        timeout,
    )
    if nonempty != "0":
        raise ValueError("Restore database is not empty")
    extra_schemas = _output(
        [
            "psql",
            "-XAt",
            "-v",
            "ON_ERROR_STOP=1",
            *connection,
            "-c",
            (
                "SELECT count(*) FROM pg_namespace WHERE nspname NOT IN "
                "('pg_catalog','information_schema','public') AND nspname NOT LIKE 'pg_toast%'"
            ),
        ],
        environment,
        timeout,
    )
    if extra_schemas != "0":
        raise ValueError("Restore database has a non-default schema")
    started = time.monotonic()
    with tempfile.TemporaryDirectory(
        prefix="infrapulse-e31-", dir=scratch_root
    ) as temporary:
        verified_archive = Path(temporary) / "database.dump"
        digest = hashlib.sha256()
        copied_bytes = 0
        descriptor = os.open(
            verified_archive,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
        )
        with archive.open("rb") as source, os.fdopen(descriptor, "wb") as destination:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                destination.write(chunk)
                digest.update(chunk)
                copied_bytes += len(chunk)
            destination.flush()
            os.fsync(destination.fileno())
        if (
            digest.hexdigest() != manifest["archive_sha256"]
            or copied_bytes != manifest["archive_bytes"]
        ):
            raise ValueError("Verified restore snapshot does not match capture")
        _run(
            [
                "pg_restore",
                "--no-owner",
                "--no-acl",
                "--exit-on-error",
                "--single-transaction",
                "--role",
                restore_role,
                *connection,
                str(verified_archive),
            ],
            environment,
            timeout,
        )
        if _hash(verified_archive) != digest.hexdigest():
            raise ValueError("Verified restore snapshot changed during restore")
    revision = _output(
        [
            "psql",
            "-XAt",
            "-v",
            "ON_ERROR_STOP=1",
            *connection,
            "-c",
            "SELECT version_num FROM alembic_version",
        ],
        environment,
        timeout,
    )
    if revision != expected_revision:
        raise ValueError("Restored Alembic revision mismatch")
    if _hash(archive) != manifest["archive_sha256"]:
        raise ValueError("Capture changed during restore")
    if hashlib.sha256(manifest_path.read_bytes()).hexdigest() != manifest_digest:
        raise ValueError("Capture manifest changed during restore")
    return {
        "isolated_restore_completed": True,
        "external_backup_valid": False,
        "alembic_revision": revision,
        "restore_seconds": time.monotonic() - started,
    }
