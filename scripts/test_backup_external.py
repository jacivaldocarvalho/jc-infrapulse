"""E2.2 simulation tests with disposable GPG homes and synthetic capture bytes."""

import fcntl
import hashlib
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backup_external import publish_simulated, verify_receipt, verify_simulated
from backup_monitor import observe


def _gpg(home: Path, arguments: list[str], source: bytes | None = None) -> bytes:
    return subprocess.run(
        [
            "gpg",
            "--no-options",
            "--homedir",
            str(home),
            "--batch",
            "--no-tty",
            *arguments,
        ],
        input=source,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=30,
    ).stdout


def _new_key(home: Path, label: str) -> str:
    _gpg(
        home,
        [
            "--pinentry-mode",
            "loopback",
            "--passphrase",
            "",
            "--quick-generate-key",
            f"{label} <{label.lower()}@test.invalid>",
            "default",
            "default",
            "never",
        ],
    )
    listing = _gpg(home, ["--with-colons", "--fingerprint", "--list-secret-keys"])
    return next(
        line.split(":")[9]
        for line in listing.decode().splitlines()
        if line.startswith("fpr:")
    )


def _stop_agents(homes: tuple[Path, ...]) -> None:
    for home in homes:
        subprocess.run(
            ["gpgconf", "--homedir", str(home), "--kill", "gpg-agent"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=10,
        )


class ExternalSimulationTests(unittest.TestCase):
    base: Path
    recipient_home: Path
    public_home: Path
    signer_home: Path
    trusted_home: Path
    recipient: str
    signer: str

    @classmethod
    def setUpClass(cls) -> None:
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.base = Path(temporary.name)
        cls.recipient_home = cls.base / "recipient-home"
        cls.public_home = cls.base / "public-home"
        cls.signer_home = cls.base / "signer-home"
        cls.trusted_home = cls.base / "trusted-home"
        for home in (
            cls.recipient_home,
            cls.public_home,
            cls.signer_home,
            cls.trusted_home,
        ):
            home.mkdir(mode=0o700)
        cls.addClassCleanup(
            _stop_agents,
            (cls.recipient_home, cls.public_home, cls.signer_home, cls.trusted_home),
        )
        cls.recipient = _new_key(cls.recipient_home, "Recipient")
        cls.signer = _new_key(cls.signer_home, "Signer")
        _gpg(
            cls.public_home,
            ["--import"],
            _gpg(cls.recipient_home, ["--export", cls.recipient]),
        )
        _gpg(
            cls.trusted_home,
            ["--import"],
            _gpg(cls.signer_home, ["--export", cls.signer]),
        )

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.capture = root / "capture-synthetic"
        self.capture.mkdir(mode=0o700)
        self.destination = root / "simulated-remote"
        self.destination.mkdir(mode=0o700)
        archive = b"PGDMP synthetic disposable bytes"
        (self.capture / "database.dump").write_bytes(archive)
        (self.capture / "database.dump").chmod(0o600)
        manifest = {
            "database": "backup_test",
            "archive_bytes": len(archive),
            "archive_sha256": hashlib.sha256(archive).hexdigest(),
            "scope": "local_capture_only",
            "external_backup_valid": False,
        }
        (self.capture / "manifest.json").write_text(json.dumps(manifest))
        (self.capture / "manifest.json").chmod(0o600)

    def publish(self) -> Path:
        return publish_simulated(
            self.capture, self.destination, self.public_home, self.recipient
        )

    def verify(self, object_dir: Path) -> dict[str, object]:
        verify_simulated(
            object_dir,
            self.recipient_home,
            self.recipient,
            self.signer_home,
            self.signer,
        )
        return verify_receipt(object_dir, self.trusted_home, self.signer)

    def test_encrypted_publication_and_signed_receipt(self) -> None:
        published = self.publish()
        self.assertFalse((published / "database.dump").exists())
        self.assertFalse((published / "manifest.json").exists())
        self.assertEqual((published / "capture.gpg").stat().st_mode & 0o777, 0o600)
        self.assertFalse(list(self.destination.glob(".pending-*")))
        receipt = self.verify(published)
        self.assertTrue(receipt["simulated_destination_verified"])
        self.assertFalse(receipt["external_backup_valid"])
        self.assertEqual(receipt["recipient_fingerprint"], self.recipient)
        self.assertEqual(receipt["signer_fingerprint"], self.signer)
        self.assertEqual(
            json.loads((self.capture / "manifest.json").read_text())[
                "external_backup_valid"
            ],
            False,
        )
        self.assertEqual((published / "receipt.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual((published / "receipt.sig").stat().st_mode & 0o777, 0o600)
        self.assertFalse(_gpg(self.public_home, ["--list-secret-keys"]).strip())

    def test_observer_accepts_signed_simulation_but_rejects_forgery(self) -> None:
        evidence = self.capture.parent / "observer"
        evidence.mkdir(mode=0o700)
        simulated = evidence / "simulated"
        simulated.mkdir(mode=0o700)
        published = publish_simulated(
            self.capture, simulated, self.public_home, self.recipient
        )
        verify_simulated(
            published,
            self.recipient_home,
            self.recipient,
            self.signer_home,
            self.signer,
        )
        snapshot = observe(
            evidence,
            enabled=True,
            trusted_signer_home=self.trusted_home,
            signer_fingerprint=self.signer,
            now=time.time() + 1,
        )
        self.assertGreater(snapshot.last_timestamp["simulated"], 0)
        self.assertEqual(snapshot.external_valid, 0)
        self.assertEqual(snapshot.last_timestamp["external"], 0)

        (published / "receipt.json").write_text("{}")
        forged = observe(
            evidence,
            enabled=True,
            trusted_signer_home=self.trusted_home,
            signer_fingerprint=self.signer,
            now=time.time() + 1,
        )
        self.assertEqual(forged.evidence_invalid, 1)
        self.assertEqual(forged.last_timestamp["simulated"], 0)
        self.assertEqual(forged.external_valid, 0)

    def test_corrupt_ciphertext_is_rejected(self) -> None:
        published = self.publish()
        (published / "capture.gpg").write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            self.verify(published)
        self.assertFalse((published / "receipt.json").exists())

    def test_wrong_decryption_key_is_rejected(self) -> None:
        published = self.publish()
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            verify_simulated(
                published,
                self.signer_home,
                self.signer,
                self.signer_home,
                self.signer,
            )
        self.assertFalse((published / "receipt.json").exists())

    def test_forged_receipt_is_rejected(self) -> None:
        published = self.publish()
        self.verify(published)
        receipt = published / "receipt.json"
        forged = json.loads(receipt.read_text())
        forged["external_backup_valid"] = True
        receipt.write_text(json.dumps(forged))
        with self.assertRaises(subprocess.CalledProcessError):
            verify_receipt(published, self.trusted_home, self.signer)

    def test_receipt_from_wrong_signer_is_rejected(self) -> None:
        published = self.publish()
        self.verify(published)
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            verify_receipt(published, self.public_home, self.recipient)

    def test_manifest_binding_change_is_rejected(self) -> None:
        published = self.publish()
        self.verify(published)
        object_metadata = published / "object.json"
        metadata = json.loads(object_metadata.read_text())
        metadata["manifest_sha256"] = "0" * 64
        object_metadata.write_text(json.dumps(metadata))
        with self.assertRaises(ValueError):
            verify_receipt(published, self.trusted_home, self.signer)

    def test_concurrent_publication_preserves_existing_set(self) -> None:
        previous = self.publish()
        descriptor = os.open(self.destination / ".publish.lock", os.O_RDWR)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                self.publish()
        finally:
            os.close(descriptor)
        self.assertTrue(previous.exists())
        self.assertEqual(len(list(self.destination.glob("object-*"))), 1)

    def test_encryption_failure_preserves_previous_receipt(self) -> None:
        previous = self.publish()
        self.verify(previous)
        from backup_external import _gpg as actual_gpg

        def fail_encryption(home: Path, command: list[str], timeout: int = 60) -> str:
            if "--encrypt" in command:
                raise subprocess.CalledProcessError(1, command)
            return actual_gpg(home, command, timeout)

        with (
            patch("backup_external._gpg", side_effect=fail_encryption),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            self.publish()
        self.assertTrue((previous / "receipt.sig").exists())
        self.assertFalse(list(self.destination.glob(".pending-*")))
        self.assertEqual(len(list(self.destination.glob("object-*"))), 1)

    def test_destination_write_failure_preserves_previous_receipt(self) -> None:
        previous = self.publish()
        self.verify(previous)
        from backup_external import _write_private as actual_write

        def fail_metadata(path: Path, content: bytes) -> None:
            if path.name == "object.json":
                raise OSError("simulated destination I/O failure")
            actual_write(path, content)

        with (
            patch("backup_external._write_private", side_effect=fail_metadata),
            self.assertRaises(OSError),
        ):
            self.publish()
        self.assertTrue((previous / "receipt.sig").exists())
        self.assertFalse(list(self.destination.glob(".pending-*")))
        self.assertEqual(len(list(self.destination.glob("object-*"))), 1)

    def test_signature_failure_preserves_previous_receipt(self) -> None:
        previous = self.publish()
        self.verify(previous)
        pending = self.publish()
        from backup_external import _gpg as actual_gpg

        def fail_signature(home: Path, command: list[str], timeout: int = 60) -> str:
            if "--detach-sign" in command:
                raise subprocess.CalledProcessError(1, command)
            return actual_gpg(home, command, timeout)

        with (
            patch("backup_external._gpg", side_effect=fail_signature),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            self.verify(pending)
        self.assertTrue((previous / "receipt.sig").exists())
        self.assertFalse((pending / "receipt.json").exists())
        self.assertFalse((pending / "receipt.sig").exists())

    def test_preexisting_orphan_is_preserved(self) -> None:
        orphan = self.destination / ".pending-preexisting"
        orphan.mkdir(mode=0o700)
        (orphan / "inspect-me").write_text("synthetic")
        self.publish()
        self.assertEqual((orphan / "inspect-me").read_text(), "synthetic")

    def test_wrong_public_fingerprint_is_rejected(self) -> None:
        with self.assertRaises((ValueError, subprocess.CalledProcessError)):
            publish_simulated(
                self.capture, self.destination, self.public_home, self.signer
            )
        self.assertFalse(list(self.destination.glob("object-*")))

    def test_publisher_refuses_private_key_home(self) -> None:
        with self.assertRaises(ValueError):
            publish_simulated(
                self.capture, self.destination, self.recipient_home, self.recipient
            )
        self.assertFalse(list(self.destination.glob("object-*")))

    def test_verifier_requires_separate_private_key_homes(self) -> None:
        published = self.publish()
        with self.assertRaises(ValueError):
            verify_simulated(
                published,
                self.recipient_home,
                self.recipient,
                self.recipient_home,
                self.signer,
            )
        self.assertFalse((published / "receipt.json").exists())

    def test_receipt_write_failure_leaves_pending_object(self) -> None:
        published = self.publish()
        from backup_external import _write_private as actual_write

        def partial_receipt(path: Path, content: bytes) -> None:
            if path.name == "receipt.json":
                path.write_bytes(b"partial")
                raise OSError("simulated receipt I/O failure")
            actual_write(path, content)

        with (
            patch("backup_external._write_private", side_effect=partial_receipt),
            self.assertRaises(OSError),
        ):
            self.verify(published)
        self.assertFalse((published / "receipt.json").exists())
        self.assertFalse((published / "receipt.sig").exists())


if __name__ == "__main__":
    unittest.main()
