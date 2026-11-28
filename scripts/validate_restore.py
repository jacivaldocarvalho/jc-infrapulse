"""E3.3 functional checks for an already restored disposable PostgreSQL 17 DB."""

import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import math
import re
import time

from app.core.config import Settings
from app.main import create_app
from restore_postgres import _TEST_NAME


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("Recovery timestamps must include a timezone")
    return value.astimezone(UTC)


def validate_functional_restore(
    settings: Settings,
    restore_result: dict[str, object],
    *,
    expected_cluster_name: str,
    expected_revision: str,
    service_id: UUID,
    before_marker_id: UUID,
    after_marker_id: UUID,
    before_marker_at: datetime,
    after_marker_at: datetime,
    capture_completed_at: datetime,
    incident_at: datetime,
    incident_monotonic: float,
    expected_services: int,
    expected_checks: int,
    disposable_test_data: bool = False,
) -> dict[str, object]:
    """Fail closed unless DB, API, markers, and readiness agree in isolation."""
    before = _utc(before_marker_at)
    after = _utc(after_marker_at)
    captured = _utc(capture_completed_at)
    incident = _utc(incident_at)
    started = time.monotonic()
    if (
        not disposable_test_data
        or settings.postgres_host != "127.0.0.1"
        or settings.metrics_enabled
        or settings.telemetry_enabled
        or not _TEST_NAME.fullmatch(settings.postgres_db)
        or not _TEST_NAME.fullmatch(settings.postgres_user)
        or not re.fullmatch(r"infrapulse-e31-[0-9a-f]{12}", expected_cluster_name)
        or expected_revision != "0002"
        or restore_result.get("isolated_restore_completed") is not True
        or restore_result.get("external_backup_valid") is not False
        or restore_result.get("alembic_revision") != expected_revision
        or not 1 <= expected_services <= 100
        or not 1 <= expected_checks <= 100
        or before_marker_id == after_marker_id
        or not before <= captured < after <= incident
        or incident > datetime.now(UTC)
        or not math.isfinite(incident_monotonic)
        or not 0 < incident_monotonic <= started
    ):
        raise ValueError("Invalid disposable functional recovery evidence")
    application = create_app(settings)
    with TestClient(application) as client:
        engine = application.state.engine
        with engine.connect() as connection:
            cluster = connection.scalar(text("SHOW cluster_name"))
            version = connection.scalar(text("SHOW server_version"))
            revision = connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
            services = connection.scalar(text("SELECT count(*) FROM services"))
            checks = connection.scalar(text("SELECT count(*) FROM check_results"))
            dangling = connection.scalar(
                text(
                    "SELECT count(*) FROM check_results c LEFT JOIN services s "
                    "ON s.id=c.service_id WHERE s.id IS NULL"
                )
            )
            foreign_keys = connection.scalar(
                text(
                    "SELECT count(*) FROM pg_constraint "
                    "WHERE contype='f' AND conrelid='check_results'::regclass"
                )
            )
            markers = connection.execute(
                text(
                    "SELECT id, service_id, checked_at FROM check_results "
                    "WHERE id IN (:before_id, :after_id)"
                ),
                {"before_id": before_marker_id, "after_id": after_marker_id},
            ).all()
        if (
            cluster != expected_cluster_name
            or not str(version).startswith("17.")
            or revision != expected_revision
            or services != expected_services
            or checks != expected_checks
            or dangling != 0
            or foreign_keys != 1
            or len(markers) != 1
            or markers[0].id != before_marker_id
            or markers[0].service_id != service_id
            or _utc(markers[0].checked_at) != before
        ):
            raise ValueError("Restored database or synthetic marker mismatch")
        base = f"/api/v1/services/{service_id}"
        listing = client.get("/api/v1/services", params={"limit": 100})
        service = client.get(base)
        history = client.get(f"{base}/checks", params={"limit": 100})
        ready = client.get("/ready")
        if (
            listing.status_code != 200
            or listing.json().get("total") != expected_services
            or service.status_code != 200
            or service.json().get("id") != str(service_id)
            or history.status_code != 200
            or history.json().get("total") != expected_checks
            or not any(
                row.get("id") == str(before_marker_id)
                for row in history.json()["items"]
            )
            or any(
                row.get("id") == str(after_marker_id) for row in history.json()["items"]
            )
            or ready.status_code != 200
            or ready.json() != {"status": "ready"}
        ):
            raise ValueError("Restored API queries or readiness failed")
    recovery_seconds = time.monotonic() - incident_monotonic
    return {
        "functional_recovery_completed": True,
        "external_backup_valid": False,
        "alembic_revision": expected_revision,
        "services": services,
        "checks": checks,
        "capture_age_at_incident_seconds": (incident - captured).total_seconds(),
        "synthetic_loss_seconds": (incident - before).total_seconds(),
        "incident_to_functional_recovery_seconds": recovery_seconds,
        "rpo_rto_proven": False,
    }
