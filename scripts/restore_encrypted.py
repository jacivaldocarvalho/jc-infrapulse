"""E3.2: isolated restore of a disposable E2.2 encrypted simulation object."""

import hashlib
import json
import os
import re
import resource
import subprocess
import tarfile
import tempfile
from pathlib import Path

from backup_external import (
    _hash,
    _key,
    _private_directory,
    _private_file,
    verify_receipt,
)
from restore_postgres import restore_local

MAX_PLAINTEXT_BYTES = 64 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_CIPHERTEXT_OVERHEAD = 1024 * 1024
MAX_GPG_ADDRESS_SPACE = 256 * 1024 * 1024


def _limit_output(size: int) -> None:
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
    resource.setrlimit(
        resource.RLIMIT_AS, (MAX_GPG_ADDRESS_SPACE, MAX_GPG_ADDRESS_SPACE)
    )


def _extract_verified_bundle(bundle: Path, capture_dir: Path, limit: int) -> None:
    """Stream exactly two regular members into private files without path extraction."""
    total = 0
    names: set[str] = set()
    with tarfile.open(bundle, mode="r:") as source:
        while (member := source.next()) is not None:
            if (
                len(names) == 2
                or member.name not in {"database.dump", "manifest.json"}
                or member.name in names
                or not member.isfile()
            ):
                raise ValueError("Unsafe encrypted bundle entries")
            names.add(member.name)
            if member.size < 1 or member.size > (
                MAX_MANIFEST_BYTES if member.name == "manifest.json" else limit
            ):
                raise ValueError("Encrypted bundle member exceeds size limit")
            total += member.size
            if total > limit:
                raise ValueError("Encrypted bundle exceeds plaintext limit")
            entry = source.extractfile(member)
            if entry is None:
                raise ValueError("Missing encrypted bundle member")
            destination = capture_dir / member.name
            descriptor = os.open(
                destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
            )
            with os.fdopen(descriptor, "wb") as output:
                remaining = member.size
                while remaining:
                    chunk = entry.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ValueError("Truncated encrypted bundle member")
                    output.write(chunk)
                    remaining -= len(chunk)
            _private_file(destination)
    if names != {"database.dump", "manifest.json"}:
        raise ValueError("Missing encrypted bundle member")


def _snapshot_object(object_dir: Path, destination: Path, limit: int) -> dict[str, str]:
    """Copy only private evidence files and require the source to match each copy."""
    _private_directory(object_dir)
    if not re.fullmatch(r"object-[0-9a-f]{32}", object_dir.name):
        raise ValueError("Expected an E2.2 simulated object")
    destination.mkdir(mode=0o700)
    hashes: dict[str, str] = {}
    for name in ("capture.gpg", "object.json", "receipt.json", "receipt.sig"):
        source = object_dir / name
        _private_file(source)
        maximum = (
            limit + MAX_CIPHERTEXT_OVERHEAD
            if name == "capture.gpg"
            else MAX_MANIFEST_BYTES
        )
        if source.stat().st_size > maximum:
            raise ValueError("Encrypted evidence exceeds disposable size limit")
        target = destination / name
        descriptor = os.open(
            target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
        )
        copied = 0
        digest = hashlib.sha256()
        with source.open("rb") as input_file, os.fdopen(descriptor, "wb") as output:
            for chunk in iter(lambda: input_file.read(1024 * 1024), b""):
                copied += len(chunk)
                if copied > maximum:
                    raise ValueError("Encrypted evidence grew during copying")
                output.write(chunk)
                digest.update(chunk)
        if _hash(source) != digest.hexdigest():
            raise ValueError("Encrypted evidence changed during copying")
        hashes[name] = digest.hexdigest()
    return hashes


def restore_encrypted(
    object_dir: Path,
    recipient_home: Path,
    recipient_fingerprint: str,
    trusted_signer_home: Path,
    signer_fingerprint: str,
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
    max_plaintext_bytes: int = MAX_PLAINTEXT_BYTES,
    disposable_test_data: bool = False,
    scratch_root: Path | None = None,
) -> dict[str, object]:
    """Verify receipt, decrypt a bounded bundle, then call the E3.1 restore."""
    if (
        not disposable_test_data
        or not 1 <= max_plaintext_bytes <= MAX_PLAINTEXT_BYTES
        or recipient_home.resolve() == trusted_signer_home.resolve()
    ):
        raise ValueError(
            "E3.2 requires disposable data, separate keys, and a bounded bundle"
        )
    _private_directory(recipient_home)
    recipient = _key(recipient_home, recipient_fingerprint, secret=True)
    if scratch_root is not None:
        _private_directory(scratch_root)
        if any(
            child.name.startswith(("infrapulse-e31-", "infrapulse-e32-"))
            for child in scratch_root.iterdir()
        ):
            raise ValueError("Sensitive temporary orphan requires operator review")
    with tempfile.TemporaryDirectory(
        prefix="infrapulse-e32-", dir=scratch_root
    ) as temporary:
        root = Path(temporary)
        verified_object = root / object_dir.name
        evidence_hashes = _snapshot_object(
            object_dir, verified_object, max_plaintext_bytes
        )
        receipt = verify_receipt(
            verified_object, trusted_signer_home, signer_fingerprint
        )
        if receipt.get("recipient_fingerprint") != recipient:
            raise ValueError("Receipt recipient does not match pinned private key")
        ciphertext = verified_object / "capture.gpg"
        ciphertext_digest = evidence_hashes["capture.gpg"]
        bundle = root / "capture.tar"
        capture_dir = root / "capture-decrypted"
        capture_dir.mkdir(mode=0o700)
        descriptor = os.open(
            bundle, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
        )
        try:
            with os.fdopen(descriptor, "wb") as output:
                subprocess.run(
                    [
                        "gpg",
                        "--no-options",
                        "--homedir",
                        str(recipient_home),
                        "--batch",
                        "--no-tty",
                        "--decrypt",
                        str(ciphertext),
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                    check=True,
                    timeout=timeout,
                    preexec_fn=lambda: _limit_output(max_plaintext_bytes),
                )
        except subprocess.CalledProcessError as error:
            raise ValueError("Encrypted bundle decryption failed") from error
        if bundle.stat().st_size > max_plaintext_bytes:
            raise ValueError("Decrypted bundle exceeds size limit")
        if _hash(ciphertext) != ciphertext_digest:
            raise ValueError("Ciphertext changed during decryption")
        _extract_verified_bundle(bundle, capture_dir, max_plaintext_bytes)
        manifest_path = capture_dir / "manifest.json"
        archive_path = capture_dir / "database.dump"
        manifest_bytes = manifest_path.read_bytes()
        if len(manifest_bytes) > MAX_MANIFEST_BYTES:
            raise ValueError("Manifest exceeds size limit")
        manifest = json.loads(manifest_bytes)
        if (
            not isinstance(manifest, dict)
            or manifest.get("external_backup_valid") is not False
            or manifest.get("scope") != "local_capture_only"
            or hashlib.sha256(manifest_bytes).hexdigest()
            != receipt.get("manifest_sha256")
            or _hash(archive_path) != receipt.get("archive_sha256")
            or archive_path.stat().st_size != manifest.get("archive_bytes")
            or manifest.get("archive_sha256") != receipt.get("archive_sha256")
        ):
            raise ValueError("Decrypted capture does not match signed receipt")
        result = restore_local(
            capture_dir,
            passfile,
            database=database,
            host=host,
            port=port,
            user=user,
            restore_role=restore_role,
            expected_cluster_name=expected_cluster_name,
            expected_revision=expected_revision,
            timeout=timeout,
            disposable_test_data=True,
            scratch_root=scratch_root,
        )
        if result.get("external_backup_valid") is not False:
            raise ValueError("An isolated simulation restore is never externally valid")
        if any(
            _hash(object_dir / name) != digest
            for name, digest in evidence_hashes.items()
        ):
            raise ValueError("Signed evidence changed during isolated restore")
        return result
