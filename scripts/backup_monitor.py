"""Read-only E2.3 observer for disposable backup evidence.

The E2.2 destination is simulated. This exporter never asserts external validity
or performs deletion, backup, decryption, or restoration.
"""

import argparse
import json
import math
import os
import stat
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from backup_external import _capture, verify_receipt

STAGES = ("local", "simulated", "external", "restore")
RETENTION_SECONDS = 35 * 86400


@dataclass
class Snapshot:
    enabled: int
    scan_ok: int
    scan_timestamp: float
    last_timestamp: dict[str, float] = field(
        default_factory=lambda: dict.fromkeys(STAGES, 0.0)
    )
    last_duration: dict[str, float] = field(
        default_factory=lambda: dict.fromkeys(STAGES, 0.0)
    )
    duration_known: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(STAGES, 0)
    )
    evidence_failures: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(STAGES, 0)
    )
    evidence_missing: int = 0
    object_unavailable: int = 0
    evidence_invalid: int = 0
    clock_invalid: int = 0
    external_valid: int = 0
    retention_plan_available: int = 0
    retention_candidates: int = 0
    retention_last_valid_protected: int = 0


def retention_plan(captures: list[tuple[str, float]], now: float) -> list[str]:
    """List hypothetical 35-day candidates; always preserve the newest valid set."""
    if not captures:
        return []
    if (
        len({identifier for identifier, _ in captures}) != len(captures)
        or not math.isfinite(now)
        or any(
            not identifier
            or not math.isfinite(captured_at)
            or not 0 <= captured_at <= now
            for identifier, captured_at in captures
        )
    ):
        raise ValueError("Invalid hypothetical retention inventory")
    newest = max(enumerate(captures), key=lambda item: (item[1][1], item[0]))[1][0]
    return [
        identifier
        for identifier, captured_at in captures
        if identifier != newest and 0 <= captured_at <= now - RETENTION_SECONDS
    ]


def preview_inventory(path: Path, now: float) -> dict[str, object]:
    """Read a hypothetical JSON inventory and return a deletion-free preview."""
    entries = json.loads(path.read_text())
    if not isinstance(entries, list) or any(
        not isinstance(entry, dict)
        or not isinstance(entry.get("id"), str)
        or not isinstance(entry.get("captured_at"), (int, float))
        or isinstance(entry.get("captured_at"), bool)
        or entry.get("hypothetical_external_valid") is not True
        for entry in entries
    ):
        raise ValueError("Expected hypothetical verified-external inventory")
    captures = [(entry["id"], float(entry["captured_at"])) for entry in entries]
    candidates = retention_plan(captures, now)
    protected = (
        max(enumerate(captures), key=lambda item: (item[1][1], item[0]))[1][0]
        if captures
        else None
    )
    return {
        "simulation_only": True,
        "deletion_performed": False,
        "retention_days_provisional": 35,
        "candidate_ids": candidates,
        "protected_last_valid_id": protected,
    }


def _timestamp(value: object) -> float:
    if not isinstance(value, str):
        raise TypeError("Missing timestamp")
    return datetime.fromisoformat(value).timestamp()


def _private_directory(path: Path) -> None:
    details = path.lstat()
    if (
        not stat.S_ISDIR(details.st_mode)
        or details.st_uid != os.getuid()
        or stat.S_IMODE(details.st_mode) != 0o700
    ):
        raise ValueError("Evidence directory must be owned and mode 0700")


def observe(
    root: Path,
    *,
    enabled: bool,
    trusted_signer_home: Path | None = None,
    signer_fingerprint: str | None = None,
    now: float | None = None,
) -> Snapshot:
    """Classify evidence without mutating any capture or receipt."""
    current = time.time() if now is None else now
    if not math.isfinite(current) or current <= 0:
        return Snapshot(
            enabled=int(enabled), scan_ok=0, scan_timestamp=0, clock_invalid=1
        )
    snapshot = Snapshot(enabled=int(enabled), scan_ok=1, scan_timestamp=current)
    if not enabled:
        return snapshot
    try:
        _private_directory(root)
        local = root / "local"
        simulated = root / "simulated"
        for directory in (local, simulated):
            if directory.exists():
                _private_directory(directory)
        for candidate in local.glob("capture-*") if local.exists() else ():
            try:
                _, _, manifest = _capture(candidate)
                completed = _timestamp(manifest["completed_at_utc"])
                started = _timestamp(manifest["started_at_utc"])
                if not 0 <= started <= completed <= current:
                    raise ValueError("Invalid capture time")
                if completed > snapshot.last_timestamp["local"]:
                    snapshot.last_timestamp["local"] = completed
                    snapshot.last_duration["local"] = completed - started
                    snapshot.duration_known["local"] = 1
            except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
                snapshot.evidence_invalid += 1
                snapshot.evidence_failures["local"] += 1
        for candidate in simulated.glob("object-*") if simulated.exists() else ():
            if (candidate / "receipt.json").exists() and not (
                candidate / "capture.gpg"
            ).exists():
                snapshot.object_unavailable += 1
                continue
            if not (candidate / "receipt.json").exists():
                continue
            if trusted_signer_home is None or signer_fingerprint is None:
                snapshot.scan_ok = 0
                continue
            try:
                receipt = verify_receipt(
                    candidate, trusted_signer_home, signer_fingerprint
                )
                verified = _timestamp(receipt["verified_at_utc"])
                if not 0 < verified <= current:
                    raise ValueError("Invalid receipt time")
                snapshot.last_timestamp["simulated"] = max(
                    snapshot.last_timestamp["simulated"], verified
                )
            except FileNotFoundError as error:
                if error.filename == "gpg":
                    snapshot.scan_ok = 0
                else:
                    snapshot.evidence_invalid += 1
                    snapshot.evidence_failures["simulated"] += 1
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                json.JSONDecodeError,
                subprocess.SubprocessError,
            ):
                snapshot.evidence_invalid += 1
                snapshot.evidence_failures["simulated"] += 1
        snapshot.evidence_missing = int(
            not snapshot.last_timestamp["local"]
            and not snapshot.last_timestamp["simulated"]
            and not snapshot.object_unavailable
            and not snapshot.evidence_invalid
            and snapshot.scan_ok == 1
        )
    except (OSError, ValueError):
        snapshot.scan_ok = 0
    return snapshot


def render_metrics(snapshot: Snapshot) -> str:
    """Expose only fixed names and enumerated stage labels."""
    lines = [
        f"infrapulse_backup_monitor_enabled {snapshot.enabled}",
        f"infrapulse_backup_monitor_scan_ok {snapshot.scan_ok}",
        f"infrapulse_backup_monitor_last_scan_timestamp_seconds {snapshot.scan_timestamp}",
        f"infrapulse_backup_evidence_missing {snapshot.evidence_missing}",
        f"infrapulse_backup_object_unavailable {snapshot.object_unavailable}",
        f"infrapulse_backup_evidence_invalid {snapshot.evidence_invalid}",
        f"infrapulse_backup_monitor_clock_invalid {snapshot.clock_invalid}",
        f"infrapulse_backup_external_valid {snapshot.external_valid}",
        f"infrapulse_backup_retention_plan_available {snapshot.retention_plan_available}",
        f"infrapulse_backup_retention_candidates {snapshot.retention_candidates}",
        f"infrapulse_backup_retention_last_valid_protected {snapshot.retention_last_valid_protected}",
    ]
    lines.extend(
        f'infrapulse_backup_stage_last_timestamp_seconds{{stage="{stage}"}} '
        f"{snapshot.last_timestamp[stage]}"
        for stage in STAGES
    )
    for stage in STAGES:
        labels = f'{{stage="{stage}"}}'
        lines.extend(
            (
                f"infrapulse_backup_stage_last_duration_seconds{labels} {snapshot.last_duration[stage]}",
                f"infrapulse_backup_stage_duration_known{labels} {snapshot.duration_known[stage]}",
                f"infrapulse_backup_stage_evidence_failures{labels} {snapshot.evidence_failures[stage]}",
            )
        )
    return "\n".join(lines) + "\n"


def serve(
    root: Path,
    port: int,
    enabled: bool,
    trusted_signer_home: Path | None,
    signer_fingerprint: str | None,
) -> None:
    """Serve a current, read-only snapshot on an internal metrics interface."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/metrics":
                self.send_error(404)
                return
            body = render_metrics(
                observe(
                    root,
                    enabled=enabled,
                    trusted_signer_home=trusted_signer_home,
                    signer_fingerprint=signer_fingerprint,
                )
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format_string: str, *args: object) -> None:
            return

    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path)
    parser.add_argument("--port", type=int, default=9003)
    parser.add_argument("--enabled", action="store_true")
    parser.add_argument("--trusted-signer-home", type=Path)
    parser.add_argument("--signer-fingerprint")
    parser.add_argument("--hypothetical-retention-inventory", type=Path)
    args = parser.parse_args()
    if args.hypothetical_retention_inventory is not None:
        print(
            json.dumps(
                preview_inventory(args.hypothetical_retention_inventory, time.time())
            )
        )
        return
    if args.root is None:
        parser.error("--root is required when serving metrics")
    serve(
        args.root,
        args.port,
        args.enabled,
        args.trusted_signer_home,
        args.signer_fingerprint,
    )


if __name__ == "__main__":
    main()
