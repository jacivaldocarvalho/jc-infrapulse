from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import Engine, delete, event, text
from sqlalchemy.orm import Session

from app.models.check_result import CheckResult, CheckStatus
from app.models.service import Service

pytestmark = [pytest.mark.integration, pytest.mark.anyio]
START = datetime(2026, 1, 1, tzinfo=UTC)
SERVICE_ID = UUID(int=1)
INCIDENTS = f"/api/v1/services/{SERVICE_ID}/incidents"


def window(end: int) -> dict[str, str]:
    return {"start": START.isoformat(), "end": (START + timedelta(seconds=end)).isoformat()}


def at(second: int) -> str:
    return (
        (START + timedelta(seconds=second))
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


@pytest.fixture
def service_data(registry_engine: Engine, postgres_engine: Engine) -> Engine:
    with Session(postgres_engine) as session, session.begin():
        session.add(
            Service(
                id=SERVICE_ID, name="Incident fixture", url="https://example.com", is_active=False
            )
        )
    return postgres_engine


def add_checks(engine: Engine, *observations: tuple[int, int, CheckStatus]) -> None:
    with Session(engine) as session, session.begin():
        session.add_all(
            CheckResult(
                id=UUID(int=identifier),
                service_id=SERVICE_ID,
                checked_at=START + timedelta(seconds=second),
                status=status,
            )
            for identifier, second, status in observations
        )


async def test_incident_boundaries_and_pagination(
    registry_client: AsyncClient, service_data: Engine
) -> None:
    add_checks(
        service_data,
        (1, -20, CheckStatus.UP),
        (2, -20, CheckStatus.TIMEOUT),
        (3, 0, CheckStatus.DOWN),
        (4, 10, CheckStatus.DNS_ERROR),
        (5, 12, CheckStatus.UP),
        (6, 12, CheckStatus.TIMEOUT),
        (7, 12, CheckStatus.UP),
        (8, 12, CheckStatus.HTTP_ERROR),
        (9, 28, CheckStatus.CONNECTION_ERROR),
        (10, 30, CheckStatus.UP),
    )
    response = await registry_client.get(INCIDENTS, params=window(30))
    assert response.status_code == 200
    payload = response.json()
    assert payload["start"] == at(0) and payload["end"] == at(30)
    assert payload["total"] == 3
    assert payload["items"] == [
        {
            "first_failure_id": str(UUID(int=8)),
            "first_failed_at": at(12),
            "last_failed_at": at(28),
            "recovered_at": None,
            "is_open": True,
            "failure_count": 2,
            "start_truncated": False,
            "observed_duration_seconds": 16,
            "max_gap_seconds": 16,
        },
        {
            "first_failure_id": str(UUID(int=6)),
            "first_failed_at": at(12),
            "last_failed_at": at(12),
            "recovered_at": at(12),
            "is_open": False,
            "failure_count": 1,
            "start_truncated": False,
            "observed_duration_seconds": 0,
            "max_gap_seconds": 0,
        },
        {
            "first_failure_id": str(UUID(int=3)),
            "first_failed_at": at(0),
            "last_failed_at": at(10),
            "recovered_at": at(12),
            "is_open": False,
            "failure_count": 2,
            "start_truncated": True,
            "observed_duration_seconds": 12,
            "max_gap_seconds": 10,
        },
    ]
    page = await registry_client.get(INCIDENTS, params=window(30) | {"limit": "1", "offset": "1"})
    assert page.json()["items"] == payload["items"][1:2]
    assert page.json()["total"] == 3
    empty = await registry_client.get(INCIDENTS, params=window(30) | {"offset": "10000"})
    assert empty.json()["items"] == []
    assert empty.json()["total"] == 3
    recovered = await registry_client.get(INCIDENTS, params=window(31) | {"limit": "1"})
    assert recovered.json()["items"][0]["recovered_at"] == at(30)
    assert recovered.json()["items"][0]["observed_duration_seconds"] == 18


async def test_incident_empty_and_unknown_predecessor(
    registry_client: AsyncClient, service_data: Engine
) -> None:
    empty = await registry_client.get(INCIDENTS, params=window(30))
    assert empty.status_code == 200
    assert empty.json()["items"] == [] and empty.json()["total"] == 0
    add_checks(service_data, (2, 5, CheckStatus.TLS_ERROR))
    unknown = await registry_client.get(INCIDENTS, params=window(30))
    (item,) = unknown.json()["items"]
    assert item["start_truncated"] is True
    assert item["is_open"] is True
    assert item["observed_duration_seconds"] == 0 and item["max_gap_seconds"] is None
    add_checks(service_data, (1, -1, CheckStatus.UP))
    known = await registry_client.get(INCIDENTS, params=window(30))
    assert known.json()["items"][0]["start_truncated"] is False


async def test_incident_delete_snapshot(registry_client: AsyncClient, service_data: Engine) -> None:
    add_checks(service_data, (1, 1, CheckStatus.DOWN), (2, 2, CheckStatus.UP))
    statements = []

    def delete_after_read(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        if statement.lstrip().upper().startswith(("WITH", "SELECT")):
            statements.append(statement)
            if len(statements) == 1:
                with service_data.begin() as writer:
                    writer.execute(delete(Service).where(Service.id == SERVICE_ID))

    event.listen(service_data, "after_cursor_execute", delete_after_read)
    try:
        response = await registry_client.get(INCIDENTS, params=window(30))
    finally:
        event.remove(service_data, "after_cursor_execute", delete_after_read)
    assert len(statements) == 1
    assert response.status_code == 200
    assert response.json()["items"][0]["recovered_at"] == at(2)
    assert (await registry_client.get(INCIDENTS, params=window(30))).status_code == 404


async def test_incident_limits(registry_client: AsyncClient, service_data: Engine) -> None:
    for params in (
        {"limit": "0"},
        {"limit": "101"},
        {"offset": "-1"},
        {"offset": "10001"},
        {"start": "2026-01-01T00:00:00"},
        {"end": START.isoformat()},
        {"end": (START + timedelta(days=91)).isoformat()},
    ):
        result = await registry_client.get(INCIDENTS, params=window(30) | params)
        assert result.status_code == 422

    with service_data.begin() as connection:
        connection.execute(
            text("""
                INSERT INTO check_results (id, service_id, checked_at, status)
                SELECT CAST(md5(n::text) AS uuid), :service_id,
                    :start + n * interval '1 second', 'TIMEOUT'
                FROM generate_series(0, 100000) n
            """),
            {"service_id": SERVICE_ID, "start": START},
        )
    accepted = await registry_client.get(INCIDENTS, params=window(100000))
    assert accepted.status_code == 200
    assert accepted.json()["items"][0]["failure_count"] == 100000
    assert accepted.json()["items"][0]["observed_duration_seconds"] == 99999
    rejected = await registry_client.get(INCIDENTS, params=window(100001) | {"offset": "10000"})
    assert rejected.status_code == 422
    assert rejected.json() == {
        "detail": "Period contains more than 100000 checks. Narrow the period."
    }
