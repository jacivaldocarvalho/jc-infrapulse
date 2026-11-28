"""E2.3 observer tests with disposable evidence and no deletion."""

import hashlib
import json
import math
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from backup_monitor import (
    RETENTION_SECONDS,
    observe,
    preview_inventory,
    render_metrics,
    retention_plan,
)


class MonitorTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "evidence"
        self.root.mkdir(mode=0o700)
        (self.root / "local").mkdir(mode=0o700)
        (self.root / "simulated").mkdir(mode=0o700)
        self.now = datetime(2026, 1, 1, tzinfo=UTC).timestamp()

    def local_capture(self, completed: float, *, corrupt: bool = False) -> Path:
        capture = self.root / "local" / "capture-synthetic"
        capture.mkdir(mode=0o700)
        archive = b"synthetic archive"
        (capture / "database.dump").write_bytes(archive)
        (capture / "database.dump").chmod(0o600)
        manifest = {
            "database": "backup_test",
            "scope": "local_capture_only",
            "external_backup_valid": False,
            "archive_bytes": len(archive),
            "archive_sha256": "0" * 64
            if corrupt
            else hashlib.sha256(archive).hexdigest(),
            "started_at_utc": datetime.fromtimestamp(completed - 30, UTC).isoformat(),
            "completed_at_utc": datetime.fromtimestamp(completed, UTC).isoformat(),
        }
        (capture / "manifest.json").write_text(json.dumps(manifest))
        (capture / "manifest.json").chmod(0o600)
        return capture

    def test_disabled_is_explicit_and_does_not_read_missing_root(self) -> None:
        snapshot = observe(self.root / "missing", enabled=False, now=self.now)
        self.assertEqual(snapshot.enabled, 0)
        self.assertEqual(snapshot.scan_ok, 1)
        self.assertEqual(snapshot.evidence_missing, 0)
        self.assertEqual(snapshot.external_valid, 0)

    def test_enabled_without_evidence_is_missing(self) -> None:
        snapshot = observe(self.root, enabled=True, now=self.now)
        self.assertEqual(snapshot.evidence_missing, 1)
        self.assertEqual(snapshot.scan_ok, 1)
        self.assertEqual(snapshot.last_timestamp["external"], 0)
        self.assertEqual(snapshot.last_timestamp["restore"], 0)

    def test_missing_root_is_telemetry_failure(self) -> None:
        snapshot = observe(self.root / "missing", enabled=True, now=self.now)
        self.assertEqual(snapshot.scan_ok, 0)
        self.assertEqual(snapshot.evidence_missing, 0)

    def test_local_does_not_become_external(self) -> None:
        self.local_capture(self.now - 3600)
        snapshot = observe(self.root, enabled=True, now=self.now)
        self.assertEqual(snapshot.last_timestamp["local"], self.now - 3600)
        self.assertEqual(snapshot.last_duration["local"], 30)
        self.assertEqual(snapshot.duration_known["local"], 1)
        self.assertEqual(snapshot.external_valid, 0)
        self.assertEqual(snapshot.last_timestamp["external"], 0)
        self.assertEqual(snapshot.last_timestamp["restore"], 0)

    def test_corrupt_local_is_invalid_not_success(self) -> None:
        self.local_capture(self.now - 3600, corrupt=True)
        snapshot = observe(self.root, enabled=True, now=self.now)
        self.assertEqual(snapshot.evidence_invalid, 1)
        self.assertEqual(snapshot.evidence_failures["local"], 1)
        self.assertEqual(snapshot.last_timestamp["local"], 0)

    def test_future_local_capture_is_not_accepted(self) -> None:
        self.local_capture(self.now + 1)
        snapshot = observe(self.root, enabled=True, now=self.now)
        self.assertEqual(snapshot.evidence_invalid, 1)
        self.assertEqual(snapshot.last_timestamp["local"], 0)

    def test_object_unavailable_distinct_from_missing_evidence(self) -> None:
        object_dir = self.root / "simulated" / "object-synthetic"
        object_dir.mkdir(mode=0o700)
        (object_dir / "receipt.json").write_text("{}")
        snapshot = observe(self.root, enabled=True, now=self.now)
        self.assertEqual(snapshot.object_unavailable, 1)
        self.assertEqual(snapshot.evidence_missing, 0)
        self.assertEqual(snapshot.external_valid, 0)

    def test_simulated_receipt_stays_separate(self) -> None:
        object_dir = self.root / "simulated" / "object-synthetic"
        object_dir.mkdir(mode=0o700)
        for name in ("receipt.json", "capture.gpg"):
            (object_dir / name).write_text("synthetic")
        with patch(
            "backup_monitor.verify_receipt",
            return_value={
                "verified_at_utc": datetime.fromtimestamp(
                    self.now - 120, UTC
                ).isoformat(),
                "external_backup_valid": False,
            },
        ):
            snapshot = observe(
                self.root,
                enabled=True,
                trusted_signer_home=self.root,
                signer_fingerprint="A" * 40,
                now=self.now,
            )
        self.assertEqual(snapshot.last_timestamp["simulated"], self.now - 120)
        self.assertEqual(snapshot.last_timestamp["external"], 0)
        self.assertEqual(snapshot.external_valid, 0)

    def test_missing_signer_configuration_is_scan_failure(self) -> None:
        object_dir = self.root / "simulated" / "object-synthetic"
        object_dir.mkdir(mode=0o700)
        (object_dir / "receipt.json").write_text("synthetic")
        (object_dir / "capture.gpg").write_text("synthetic")
        snapshot = observe(self.root, enabled=True, now=self.now)
        self.assertEqual(snapshot.scan_ok, 0)
        self.assertEqual(snapshot.evidence_invalid, 0)
        self.assertEqual(snapshot.evidence_missing, 0)

    def test_invalid_clock_fails_closed_with_finite_metrics(self) -> None:
        for invalid in (math.nan, math.inf, -math.inf, -1.0, 0.0):
            with self.subTest(invalid=invalid):
                snapshot = observe(self.root, enabled=True, now=invalid)
                self.assertEqual(snapshot.scan_ok, 0)
                self.assertEqual(snapshot.clock_invalid, 1)
                self.assertEqual(snapshot.external_valid, 0)
                self.assertEqual(snapshot.evidence_missing, 0)
                self.assertIn(
                    "infrapulse_backup_monitor_last_scan_timestamp_seconds 0\n",
                    render_metrics(snapshot),
                )

    def test_only_enumerated_stage_labels_are_exported(self) -> None:
        metrics = render_metrics(observe(self.root, enabled=True, now=self.now))
        for stage in ("local", "simulated", "external", "restore"):
            self.assertIn(f'{{stage="{stage}"}}', metrics)
        self.assertNotIn("capture-synthetic", metrics)
        self.assertIn("infrapulse_backup_external_valid 0\n", metrics)

    def test_retention_plan_preserves_last_valid_set(self) -> None:
        records = [
            ("old", self.now - RETENTION_SECONDS - 1),
            ("latest", self.now - RETENTION_SECONDS - 1),
        ]
        self.assertEqual(retention_plan(records, self.now), ["old"])
        self.assertEqual(
            records,
            [
                ("old", self.now - RETENTION_SECONDS - 1),
                ("latest", self.now - RETENTION_SECONDS - 1),
            ],
        )

    def test_retention_plan_never_deletes_anything(self) -> None:
        marker = self.root / "important"
        marker.write_text("keep")
        self.assertEqual(
            retention_plan([("latest", self.now - RETENTION_SECONDS - 1)], self.now), []
        )
        self.assertEqual(marker.read_text(), "keep")

    def test_hypothetical_inventory_preview_never_deletes(self) -> None:
        inventory = self.root / "hypothetical.json"
        inventory.write_text(
            json.dumps(
                [
                    {
                        "id": "old",
                        "captured_at": self.now - RETENTION_SECONDS - 100,
                        "hypothetical_external_valid": True,
                    },
                    {
                        "id": "new",
                        "captured_at": self.now - 60,
                        "hypothetical_external_valid": True,
                    },
                ]
            )
        )
        result = preview_inventory(inventory, self.now)
        self.assertEqual(result["candidate_ids"], ["old"])
        self.assertEqual(result["protected_last_valid_id"], "new")
        self.assertFalse(result["deletion_performed"])
        self.assertTrue(inventory.exists())

    def test_retention_rejects_future_or_duplicate_inventory(self) -> None:
        with self.assertRaises(ValueError):
            retention_plan([("future", self.now + 1)], self.now)
        with self.assertRaises(ValueError):
            retention_plan([("same", self.now - 1), ("same", self.now - 2)], self.now)


if __name__ == "__main__":
    unittest.main()
