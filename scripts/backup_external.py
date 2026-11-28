"""E2.2 simulation: encrypt a disposable capture and verify a staged copy.

No network destination or production credential is supported. A signed receipt
records simulation evidence, never an externally valid backup.
"""

import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

_FINGERPRINT = re.compile(r"[0-9A-F]{40}")


def _private_directory(path: Path) -> None:
    details = path.lstat()
    if (
        not stat.S_ISDIR(details.st_mode)
        or details.st_uid != os.getuid()
        or stat.S_IMODE(details.st_mode) != 0o700
    ):
        raise ValueError("Expected owned directory with mode 0700")


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _private_file(path: Path) -> None:
    details = path.lstat()
    if (
        not stat.S_ISREG(details.st_mode)
        or details.st_uid != os.getuid()
        or details.st_nlink != 1
        or stat.S_IMODE(details.st_mode) != 0o600
    ):
        raise ValueError("Expected owned regular file with mode 0600")


def _write_private(path: Path, content: bytes) -> None:
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "wb") as output:
        output.write(content)
        output.flush()
        os.fsync(output.fileno())


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _gpg(home: Path, arguments: list[str], timeout: int = 60) -> str:
    _private_directory(home)
    result = subprocess.run(
        [
            "gpg",
            "--no-options",
            "--homedir",
            str(home),
            "--batch",
            "--no-tty",
            *arguments,
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        check=True,
        timeout=timeout,
    )
    return result.stdout


def _key(home: Path, fingerprint: str, *, secret: bool) -> str:
    normalized = fingerprint.upper()
    if not _FINGERPRINT.fullmatch(normalized):
        raise ValueError("Expected full 40-character GPG fingerprint")
    listing = _gpg(
        home,
        [
            "--with-colons",
            "--fingerprint",
            "--list-secret-keys" if secret else "--list-keys",
            normalized,
        ],
    )
    fingerprints = {
        fields[9].upper()
        for line in listing.splitlines()
        if (fields := line.split(":"))[0] == "fpr" and len(fields) > 9
    }
    if normalized not in fingerprints:
        raise ValueError("Pinned GPG fingerprint not present")
    return normalized


def _public_only(home: Path) -> None:
    listing = _gpg(home, ["--with-colons", "--list-secret-keys"])
    if any(line.startswith(("sec:", "ssb:")) for line in listing.splitlines()):
        raise ValueError("Public GPG home must not contain private keys")


@contextmanager
def _lock(root: Path) -> Iterator[None]:
    _private_directory(root)
    descriptor = os.open(
        root / ".publish.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    try:
        details = os.fstat(descriptor)
        if (
            not stat.S_ISREG(details.st_mode)
            or details.st_uid != os.getuid()
            or details.st_nlink != 1
            or stat.S_IMODE(details.st_mode) != 0o600
        ):
            raise ValueError("Invalid publication lock")
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


def _capture(capture_dir: Path) -> tuple[Path, Path, dict[str, object]]:
    _private_directory(capture_dir)
    manifest_path = capture_dir / "manifest.json"
    archive_path = capture_dir / "database.dump"
    for path in (manifest_path, archive_path):
        _private_file(path)
    manifest = json.loads(manifest_path.read_text())
    if not isinstance(manifest, dict):
        raise TypeError("Invalid capture manifest")
    database = manifest.get("database")
    if (
        manifest.get("scope") != "local_capture_only"
        or manifest.get("external_backup_valid") is not False
        or not isinstance(database, str)
        or not (database == "test" or database.endswith("_test"))
        or archive_path.stat().st_size != manifest.get("archive_bytes")
        or _hash(archive_path) != manifest.get("archive_sha256")
    ):
        raise ValueError("Capture manifest or checksum mismatch")
    return archive_path, manifest_path, manifest


def publish_simulated(
    capture_dir: Path,
    destination: Path,
    public_home: Path,
    recipient_fingerprint: str,
) -> Path:
    """Publish only ciphertext into an owned simulated destination."""
    archive, manifest, _ = _capture(capture_dir)
    _public_only(public_home)
    recipient = _key(public_home, recipient_fingerprint, secret=False)
    with _lock(destination):
        stage = Path(tempfile.mkdtemp(prefix=".pending-", dir=destination))
        try:
            os.chmod(stage, 0o700)
            with tempfile.TemporaryDirectory(prefix="e22-bundle-") as temporary:
                bundle = Path(temporary) / "capture.tar"
                with tarfile.open(bundle, "w") as output:
                    output.add(archive, arcname="database.dump", recursive=False)
                    output.add(manifest, arcname="manifest.json", recursive=False)
                local_ciphertext = Path(temporary) / "capture.gpg"
                _gpg(
                    public_home,
                    [
                        "--trust-model",
                        "always",
                        "--recipient",
                        recipient,
                        "--output",
                        str(local_ciphertext),
                        "--encrypt",
                        str(bundle),
                    ],
                )
                ciphertext = stage / "capture.gpg"
                with local_ciphertext.open("rb") as source:
                    _write_private(ciphertext, source.read())
            metadata = {
                "capture_id": capture_dir.name,
                "recipient_fingerprint": recipient,
                "ciphertext_sha256": _hash(ciphertext),
                "manifest_sha256": _hash(manifest),
                "state": "pending_independent_verification",
                "external_backup_valid": False,
            }
            _write_private(stage / "object.json", _json(metadata))
            _sync_directory(stage)
            published = destination / f"object-{uuid.uuid4().hex}"
            os.rename(stage, published)
            _sync_directory(destination)
            return published
        finally:
            if stage.exists():
                shutil.rmtree(stage)


def _json(value: dict[str, object]) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _read_bundle(bundle: Path) -> tuple[bytes, bytes]:
    with tarfile.open(bundle, "r:") as source:
        members = source.getmembers()
        if {member.name for member in members} != {"database.dump", "manifest.json"}:
            raise ValueError("Unexpected bundle entries")
        if len(members) != 2 or not all(member.isfile() for member in members):
            raise ValueError("Unsafe bundle entries")
        archive = source.extractfile("database.dump")
        manifest = source.extractfile("manifest.json")
        if archive is None or manifest is None:
            raise ValueError("Missing bundle member")
        return archive.read(), manifest.read()


def verify_simulated(
    object_dir: Path,
    recipient_home: Path,
    recipient_fingerprint: str,
    signer_home: Path,
    signer_fingerprint: str,
) -> Path:
    """Independently decrypt and sign a simulation receipt; preserve old receipts."""
    destination = object_dir.parent
    if recipient_home.resolve() == signer_home.resolve():
        raise ValueError("Recipient and signer private keys require separate homes")
    recipient = _key(recipient_home, recipient_fingerprint, secret=True)
    signer = _key(signer_home, signer_fingerprint, secret=True)
    if recipient == signer:
        raise ValueError("Recipient and signer require distinct keys")
    with _lock(destination):
        _private_directory(object_dir)
        _private_file(object_dir / "object.json")
        _private_file(object_dir / "capture.gpg")
        metadata = json.loads((object_dir / "object.json").read_text())
        ciphertext = object_dir / "capture.gpg"
        if (
            metadata.get("state") != "pending_independent_verification"
            or metadata.get("external_backup_valid") is not False
            or metadata.get("recipient_fingerprint") != recipient
            or metadata.get("ciphertext_sha256") != _hash(ciphertext)
            or (object_dir / "receipt.json").exists()
        ):
            raise ValueError("Invalid pending object")
        with tempfile.TemporaryDirectory(prefix="e22-verify-") as temporary:
            bundle = Path(temporary) / "capture.tar"
            _gpg(
                recipient_home, ["--output", str(bundle), "--decrypt", str(ciphertext)]
            )
            archive, manifest_bytes = _read_bundle(bundle)
        manifest = json.loads(manifest_bytes)
        if (
            manifest.get("external_backup_valid") is not False
            or manifest.get("scope") != "local_capture_only"
            or hashlib.sha256(manifest_bytes).hexdigest()
            != metadata.get("manifest_sha256")
            or hashlib.sha256(archive).hexdigest() != manifest.get("archive_sha256")
            or len(archive) != manifest.get("archive_bytes")
        ):
            raise ValueError("Decrypted archive or manifest mismatch")
        receipt = {
            "object_id": object_dir.name,
            "capture_id": metadata["capture_id"],
            "ciphertext_sha256": metadata["ciphertext_sha256"],
            "manifest_sha256": metadata["manifest_sha256"],
            "archive_sha256": manifest["archive_sha256"],
            "recipient_fingerprint": recipient,
            "signer_fingerprint": signer,
            "verified_at_utc": datetime.now(UTC).isoformat(),
            "simulated_destination_verified": True,
            "external_backup_valid": False,
        }
        receipt_path = object_dir / "receipt.json"
        signature_path = object_dir / "receipt.sig"
        try:
            _write_private(receipt_path, _json(receipt))
            _gpg(
                signer_home,
                [
                    "--pinentry-mode",
                    "loopback",
                    "--local-user",
                    signer,
                    "--output",
                    str(signature_path),
                    "--detach-sign",
                    str(receipt_path),
                ],
            )
            signature_path.chmod(0o600)
            _private_file(signature_path)
            with signature_path.open("rb") as signature:
                os.fsync(signature.fileno())
            _sync_directory(object_dir)
            _sync_directory(destination)
        except BaseException:
            receipt_path.unlink(missing_ok=True)
            signature_path.unlink(missing_ok=True)
            raise
        return receipt_path


def verify_receipt(
    object_dir: Path, trusted_signer_home: Path, signer_fingerprint: str
) -> dict[str, object]:
    """Check signature and exact binding before trusting a simulation receipt."""
    _public_only(trusted_signer_home)
    signer = _key(trusted_signer_home, signer_fingerprint, secret=False)
    _private_directory(object_dir)
    for name in ("receipt.json", "receipt.sig", "object.json", "capture.gpg"):
        _private_file(object_dir / name)
    receipt_path = object_dir / "receipt.json"
    signature_path = object_dir / "receipt.sig"
    status = _gpg(
        trusted_signer_home,
        ["--status-fd", "1", "--verify", str(signature_path), str(receipt_path)],
    )
    if not any(
        line.startswith(f"[GNUPG:] VALIDSIG {signer} ") for line in status.splitlines()
    ):
        raise ValueError("Untrusted receipt signature")
    receipt = json.loads(receipt_path.read_text())
    metadata = json.loads((object_dir / "object.json").read_text())
    if (
        receipt.get("object_id") != object_dir.name
        or receipt.get("capture_id") != metadata.get("capture_id")
        or receipt.get("ciphertext_sha256") != _hash(object_dir / "capture.gpg")
        or receipt.get("ciphertext_sha256") != metadata.get("ciphertext_sha256")
        or receipt.get("manifest_sha256") != metadata.get("manifest_sha256")
        or receipt.get("recipient_fingerprint") != metadata.get("recipient_fingerprint")
        or receipt.get("signer_fingerprint") != signer
        or receipt.get("simulated_destination_verified") is not True
        or receipt.get("external_backup_valid") is not False
    ):
        raise ValueError("Receipt binding mismatch")
    return receipt
