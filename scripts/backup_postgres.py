"""Create a local, unencrypted PostgreSQL capture for isolated E2.1 tests.

This is not an externally valid backup. No production schedule or destination is set.
"""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _private_directory(path: Path) -> None:
    details = path.lstat()
    if not stat.S_ISDIR(details.st_mode) or details.st_uid != os.getuid():
        raise ValueError("Capture directory must be an owned directory")
    if stat.S_IMODE(details.st_mode) != 0o700:
        raise ValueError("Capture directory must have mode 0700")


def _private_passfile(path: Path) -> None:
    details = path.lstat()
    if (
        not stat.S_ISREG(details.st_mode)
        or details.st_uid != os.getuid()
        or details.st_nlink != 1
    ):
        raise ValueError("Password file must be an owned regular file")
    if stat.S_IMODE(details.st_mode) != 0o600:
        raise ValueError("Password file must have mode 0600")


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


def _metadata(
    environment: dict[str, str],
    database: str,
    host: str,
    port: int,
    user: str,
    timeout: int,
) -> dict[str, str]:
    query = (
        "SELECT current_setting('server_version') || E'\\t' || "
        "string_agg(version_num, ',' ORDER BY version_num) "
        "FROM alembic_version"
    )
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
    result = _output(
        ["psql", "-XAt", "-v", "ON_ERROR_STOP=1", *connection, "-c", query],
        environment,
        timeout,
    )
    parts = result.split("\t")
    if len(parts) != 2 or not all(parts) or "\n" in result:
        raise ValueError("Missing or ambiguous PostgreSQL/Alembic version")
    return {"postgresql_version": parts[0], "alembic_revision": parts[1]}


def capture(
    directory: Path,
    passfile: Path,
    database: str,
    host: str,
    port: int,
    user: str,
    timeout: int,
    *,
    disposable_test_data: bool = False,
) -> Path:
    """Publish one verified local capture; leave earlier captures untouched on failure."""
    if timeout < 1 or not 1 <= port <= 65535:
        raise ValueError("Invalid timeout or port")
    if not disposable_test_data or not (
        database == "test" or database.endswith("_test")
    ):
        raise ValueError("E2.1 requires explicit disposable test data")
    _private_directory(directory)
    _private_passfile(passfile)
    environment = dict(os.environ)
    environment.pop("PGPASSWORD", None)
    environment["PGPASSFILE"] = str(passfile.resolve())
    # Prevent ambient libpq settings from redirecting the capture.
    for key in ("PGSERVICE", "PGSERVICEFILE", "PGHOSTADDR", "PGOPTIONS"):
        environment.pop(key, None)
    lock_path = directory / ".capture.lock"
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        lock_stat = os.fstat(lock_fd)
        if (
            not stat.S_ISREG(lock_stat.st_mode)
            or lock_stat.st_uid != os.getuid()
            or lock_stat.st_nlink != 1
            or stat.S_IMODE(lock_stat.st_mode) != 0o600
        ):
            raise ValueError("Lock file must have mode 0600")
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stage = Path(tempfile.mkdtemp(prefix=".capture-", dir=directory))
        try:
            os.chmod(stage, 0o700)
            archive = stage / "database.dump"
            started = datetime.now(UTC)
            before = _metadata(environment, database, host, port, user, timeout)
            tool_versions = {
                tool: _output([tool, "--version"], environment, timeout)
                for tool in ("pg_dump", "pg_restore", "psql")
            }
            if not all(tool_versions.values()):
                raise ValueError("Missing PostgreSQL tool version")
            descriptor = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(descriptor)
            _run(
                [
                    "pg_dump",
                    "-Fc",
                    "--file",
                    str(archive),
                    "--host",
                    host,
                    "--port",
                    str(port),
                    "--username",
                    user,
                    "--dbname",
                    database,
                    "--no-password",
                ],
                environment,
                timeout,
            )
            archive_stat = archive.lstat()
            if (
                not stat.S_ISREG(archive_stat.st_mode)
                or archive_stat.st_uid != os.getuid()
                or archive_stat.st_nlink != 1
                or stat.S_IMODE(archive_stat.st_mode) != 0o600
            ):
                raise ValueError("Archive must be an owned private regular file")
            _run(["pg_restore", "--list", str(archive)], environment, timeout)
            after = _metadata(environment, database, host, port, user, timeout)
            if before != after:
                raise ValueError("PostgreSQL or Alembic version changed during capture")
            digest = hashlib.sha256()
            with archive.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            if archive.stat().st_size == 0:
                raise ValueError("Empty archive")
            with archive.open("rb") as stream:
                os.fsync(stream.fileno())
            manifest = {
                "format": "pg_dump-custom",
                "database": database,
                "started_at_utc": started.isoformat(),
                "completed_at_utc": datetime.now(UTC).isoformat(),
                "archive_bytes": archive.stat().st_size,
                "archive_sha256": digest.hexdigest(),
                **before,
                "tool_versions": tool_versions,
                "scope": "local_capture_only",
                "external_backup_valid": False,
            }
            manifest_path = stage / "manifest.json"
            manifest_fd = os.open(
                manifest_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
            )
            with os.fdopen(manifest_fd, "w", encoding="utf-8") as output:
                json.dump(manifest, output, sort_keys=True)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            _sync_directory(stage)
            published = (
                directory / f"capture-{started:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex}"
            )
            os.rename(stage, published)
            try:
                _sync_directory(directory)
            except OSError:
                # A failed parent fsync cannot establish durable publication.
                shutil.rmtree(published)
                _sync_directory(directory)
                raise
            return published
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    finally:
        os.close(lock_fd)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--passfile", type=Path, required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--user", required=True)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--disposable-test-data", action="store_true")
    arguments = parser.parse_args()
    try:
        published = capture(
            arguments.directory,
            arguments.passfile,
            arguments.database,
            arguments.host,
            arguments.port,
            arguments.user,
            arguments.timeout,
            disposable_test_data=arguments.disposable_test_data,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Local capture failed: {type(error).__name__}\n")
    print(f"Local capture only: {published}")


if __name__ == "__main__":
    main()
