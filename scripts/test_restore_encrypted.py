"""E3.2 tests use synthetic E2.2 objects and disposable GPG keys."""

import hashlib
import io
import json
import stat
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backup_external import publish_simulated, verify_simulated
from restore_encrypted import _extract_verified_bundle, restore_encrypted
from test_backup_external import _gpg, _new_key, _stop_agents


class EncryptedRestoreTests(unittest.TestCase):
    key_root: Path
    recipient_home: Path
    public_home: Path
    signer_home: Path
    trusted_home: Path
    wrong_home: Path
    recipient: str
    signer: str
    wrong_recipient: str

    @classmethod
    def setUpClass(cls) -> None:
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.key_root = Path(temporary.name)
        cls.recipient_home = cls.key_root / "recipient"
        cls.public_home = cls.key_root / "public"
        cls.signer_home = cls.key_root / "signer"
        cls.trusted_home = cls.key_root / "trusted"
        cls.wrong_home = cls.key_root / "wrong-recipient"
        for home in (
            cls.recipient_home,
            cls.public_home,
            cls.signer_home,
            cls.trusted_home,
            cls.wrong_home,
        ):
            home.mkdir(mode=0o700)
        cls.addClassCleanup(
            _stop_agents,
            (
                cls.recipient_home,
                cls.public_home,
                cls.signer_home,
                cls.trusted_home,
                cls.wrong_home,
            ),
        )
        cls.recipient = _new_key(cls.recipient_home, "RecipientE32")
        cls.signer = _new_key(cls.signer_home, "SignerE32")
        cls.wrong_recipient = _new_key(cls.wrong_home, "WrongRecipientE32")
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
        self.root = Path(temporary.name)
        capture = self.root / "capture-synthetic"
        capture.mkdir(mode=0o700)
        archive = b"PGDMP synthetic disposable bytes"
        (capture / "database.dump").write_bytes(archive)
        (capture / "database.dump").chmod(0o600)
        manifest = {
            "database": "source_test",
            "scope": "local_capture_only",
            "external_backup_valid": False,
            "archive_bytes": len(archive),
            "archive_sha256": hashlib.sha256(archive).hexdigest(),
        }
        (capture / "manifest.json").write_text(json.dumps(manifest))
        (capture / "manifest.json").chmod(0o600)
        destination = self.root / "simulated"
        destination.mkdir(mode=0o700)
        self.object_dir = publish_simulated(
            capture, destination, self.public_home, self.recipient
        )
        verify_simulated(
            self.object_dir,
            self.recipient_home,
            self.recipient,
            self.signer_home,
            self.signer,
        )
        self.passfile = self.root / "pgpass"
        self.passfile.write_text("127.0.0.1:5432:restore_test:admin_test:synthetic\n")
        self.passfile.chmod(0o600)

    def restore(self) -> dict[str, object]:
        return restore_encrypted(
            self.object_dir,
            self.recipient_home,
            self.recipient,
            self.trusted_home,
            self.signer,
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

    def test_verified_plaintext_only_and_cleanup(self) -> None:
        original_temp = tempfile.TemporaryDirectory

        def make_temp(
            *, prefix: str | None = None, dir: str | Path | None = None
        ) -> tempfile.TemporaryDirectory[str]:
            return original_temp(prefix=prefix, dir=self.root if dir is None else dir)

        def check_capture(
            capture: Path, _passfile: Path, **_kwargs: object
        ) -> dict[str, object]:
            self.assertEqual(stat.S_IMODE(capture.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(capture.stat().st_mode), 0o700)
            for name in ("database.dump", "manifest.json"):
                self.assertEqual(stat.S_IMODE((capture / name).stat().st_mode), 0o600)
            self.assertEqual(
                (capture / "database.dump").read_bytes(),
                b"PGDMP synthetic disposable bytes",
            )
            self.assertFalse(
                json.loads((capture / "manifest.json").read_text())[
                    "external_backup_valid"
                ]
            )
            return {"isolated_restore_completed": True, "external_backup_valid": False}

        with (
            patch("restore_encrypted.restore_local", side_effect=check_capture),
            patch(
                "restore_encrypted.tempfile.TemporaryDirectory", side_effect=make_temp
            ),
        ):
            result = self.restore()
        self.assertIs(result["external_backup_valid"], False)
        self.assertFalse(list(self.root.glob("infrapulse-e32-*")))

    def test_corrupt_ciphertext_rejected(self) -> None:
        with patch("restore_encrypted.restore_local") as restore:
            (self.object_dir / "capture.gpg").write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                self.restore()
        restore.assert_not_called()

    def test_forged_receipt_rejected(self) -> None:
        (self.object_dir / "receipt.json").write_text("{}")
        with (
            patch("restore_encrypted.restore_local") as restore,
            self.assertRaises(subprocess.CalledProcessError),
        ):
            self.restore()
        restore.assert_not_called()

    def test_wrong_recipient_fingerprint_rejected(self) -> None:
        with (
            patch("restore_encrypted.restore_local") as restore,
            self.assertRaises(ValueError),
        ):
            restore_encrypted(
                self.object_dir,
                self.wrong_home,
                self.wrong_recipient,
                self.trusted_home,
                self.signer,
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
        restore.assert_not_called()

    def test_untrusted_signer_fingerprint_rejected(self) -> None:
        with (
            patch("restore_encrypted.restore_local") as restore,
            self.assertRaises((ValueError, subprocess.CalledProcessError)),
        ):
            restore_encrypted(
                self.object_dir,
                self.recipient_home,
                self.recipient,
                self.trusted_home,
                "F" * 40,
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
        restore.assert_not_called()

    def test_simulation_cannot_report_external_validity(self) -> None:
        with (
            patch(
                "restore_encrypted.restore_local",
                return_value={"external_backup_valid": True},
            ),
            self.assertRaises(ValueError),
        ):
            self.restore()

    def test_plaintext_removed_after_extraction_failure(self) -> None:
        original_temp = tempfile.TemporaryDirectory

        def make_temp(
            *, prefix: str | None = None, dir: str | Path | None = None
        ) -> tempfile.TemporaryDirectory[str]:
            return original_temp(prefix=prefix, dir=self.root if dir is None else dir)

        with (
            patch(
                "restore_encrypted.tempfile.TemporaryDirectory", side_effect=make_temp
            ),
            patch(
                "restore_encrypted._extract_verified_bundle",
                side_effect=ValueError("synthetic extraction failure"),
            ),
            patch("restore_encrypted.restore_local") as restore,
            self.assertRaises(ValueError),
        ):
            self.restore()
        restore.assert_not_called()
        self.assertFalse(list(self.root.glob("infrapulse-e32-*")))

    def test_decryption_output_limit_rejects_large_bundle(self) -> None:
        with (
            patch("restore_encrypted.restore_local") as restore,
            self.assertRaises(ValueError),
        ):
            restore_encrypted(
                self.object_dir,
                self.recipient_home,
                self.recipient,
                self.trusted_home,
                self.signer,
                self.passfile,
                database="restore_test",
                host="127.0.0.1",
                port=5432,
                user="admin_test",
                restore_role="writer_test",
                expected_cluster_name="infrapulse-e31-aaaaaaaaaaaa",
                expected_revision="0002",
                max_plaintext_bytes=1024,
                disposable_test_data=True,
            )
        restore.assert_not_called()

    def test_plaintext_orphan_is_preserved_for_review(self) -> None:
        scratch = self.root / "scratch"
        scratch.mkdir(mode=0o700)
        orphan = scratch / "infrapulse-e32-orphan"
        orphan.mkdir(mode=0o700)
        (orphan / "capture.tar").write_bytes(b"synthetic plaintext")
        with (
            patch("restore_encrypted.restore_local") as restore,
            self.assertRaises(ValueError),
        ):
            restore_encrypted(
                self.object_dir,
                self.recipient_home,
                self.recipient,
                self.trusted_home,
                self.signer,
                self.passfile,
                database="restore_test",
                host="127.0.0.1",
                port=5432,
                user="admin_test",
                restore_role="writer_test",
                expected_cluster_name="infrapulse-e31-aaaaaaaaaaaa",
                expected_revision="0002",
                disposable_test_data=True,
                scratch_root=scratch,
            )
        restore.assert_not_called()
        self.assertEqual((orphan / "capture.tar").read_bytes(), b"synthetic plaintext")

    def test_unsafe_tar_entries_rejected(self) -> None:
        bundle = self.root / "unsafe.tar"
        with tarfile.open(bundle, "w") as output:
            member = tarfile.TarInfo("../database.dump")
            data = b"bad"
            member.size = len(data)
            output.addfile(member, io.BytesIO(data))
        destination = self.root / "plain"
        destination.mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            _extract_verified_bundle(bundle, destination, 1024)
        self.assertFalse(list(destination.iterdir()))

    def test_oversized_member_rejected(self) -> None:
        bundle = self.root / "large.tar"
        with tarfile.open(bundle, "w") as output:
            member = tarfile.TarInfo("database.dump")
            member.size = 1025
            output.addfile(member, io.BytesIO(b"x" * 1025))
        destination = self.root / "plain"
        destination.mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            _extract_verified_bundle(bundle, destination, 1024)
        self.assertFalse(list(destination.iterdir()))
