from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import Engine, event, update
from sqlalchemy.orm import Session

from app.models.check_result import CheckResult, CheckStatus
from app.models.service import Service

pytestmark = [pytest.mark.integration, pytest.mark.anyio]
OVERVIEW = "/api/v1/services/overview"
NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def overview_data(registry_engine: Engine, postgres_engine: Engine) -> Engine:
    with Session(postgres_engine) as session, session.begin():
        for identifier, name, active in (
            (1, "Alpha %_/", False),
            (2, "alpha xyz", True),
            (3, "Alpha %_/", True),
            (4, "unrelated", False),
        ):
            session.add(
                Service(
                    id=UUID(int=identifier),
                    name=name,
                    is_active=active,
                    url="https://example.com",
                    created_at=NOW,
                )
            )
        session.flush()
        for check_id, service_id, checked_at, status in (
            (10, 1, NOW, CheckStatus.UP),
            (11, 1, NOW, CheckStatus.TIMEOUT),
            (12, 2, NOW, CheckStatus.UP),
            (13, 1, NOW - timedelta(seconds=1), CheckStatus.UP),
        ):
            session.add(
                CheckResult(
                    id=UUID(int=check_id),
                    service_id=UUID(int=service_id),
                    checked_at=checked_at,
                    status=status,
                )
            )
    return postgres_engine


async def test_overview_filters_and_legacy(
    registry_client: AsyncClient, overview_data: Engine
) -> None:
    response = await registry_client.get(
        OVERVIEW, params={"name": "aLpHa %_/", "is_active": False, "state": "failing"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["inventory"] == {"total": 4, "active": 2, "paused": 2}
    assert data["total"] == 1
    (item,) = data["items"]
    assert item["id"] == str(UUID(int=1))
    assert item["last_status"] == "TIMEOUT"
    assert item["last_checked_at"] == "2026-01-01T00:00:00.000000Z"
    assert item["is_active"] is False

    for name in ("%_/", "_", "/", "%"):
        result = await registry_client.get(OVERVIEW, params={"name": name})
        assert [item["id"] for item in result.json()["items"]] == [
            str(UUID(int=1)),
            str(UUID(int=3)),
        ]
    for state, ids in (("up", [2]), ("unchecked", [3, 4])):
        result = await registry_client.get(OVERVIEW, params={"state": state})
        assert [item["id"] for item in result.json()["items"]] == [str(UUID(int=i)) for i in ids]
        if state == "unchecked":
            assert all(
                item["last_status"] is None and item["last_checked_at"] is None
                for item in result.json()["items"]
            )

    result = await registry_client.get("/api/v1/services", params={"limit": 1, "offset": 1})
    assert result.status_code == 200
    assert result.json()["total"] == 4
    assert result.json()["items"][0]["id"] == str(UUID(int=2))
    assert "last_status" not in result.json()["items"][0]
    result = await registry_client.get(f"/api/v1/services/{UUID(int=1)}/status")
    assert result.json()["last_status"] == "TIMEOUT"


async def test_overview_empty_inventory(
    registry_client: AsyncClient, postgres_engine: Engine
) -> None:
    for params in ({}, {"state": "unchecked", "offset": "10000"}):
        result = await registry_client.get(OVERVIEW, params=params)
        assert result.status_code == 200
        assert result.json() == {
            "items": [],
            "total": 0,
            "limit": 20,
            "offset": int(params.get("offset", "0")),
            "inventory": {"total": 0, "active": 0, "paused": 0},
        }


async def test_overview_pagination_and_limits(
    registry_client: AsyncClient, overview_data: Engine
) -> None:
    result = await registry_client.get(OVERVIEW, params={"limit": 1, "offset": 1})
    assert result.json()["total"] == 4
    assert result.json()["items"][0]["id"] == str(UUID(int=2))
    for params, total in (
        ({"offset": "10000"}, 4),
        ({"state": "failing", "offset": "10000"}, 1),
        ({"name": "missing"}, 0),
    ):
        result = await registry_client.get(OVERVIEW, params=params)
        assert result.status_code == 200
        assert result.json()["items"] == []
        assert result.json()["total"] == total
        assert result.json()["inventory"]["total"] == 4
    for params in (
        {"limit": "0"},
        {"limit": "101"},
        {"offset": "-1"},
        {"offset": "10001"},
        {"state": "paused"},
        {"name": "x" * 121},
        {"name": "alpha\x00"},
    ):
        assert (await registry_client.get(OVERVIEW, params=params)).status_code == 422


async def test_overview_statement_consistency(
    registry_client: AsyncClient, overview_data: Engine
) -> None:
    statements: list[str] = []

    def after_execute(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        if not statement.lstrip().upper().startswith(("SELECT", "WITH")):
            return
        statements.append(statement)
        if len(statements) == 1:
            with Session(overview_data) as writer, writer.begin():
                service_id = UUID(int=1)
                writer.execute(
                    update(Service).where(Service.id == service_id).values(is_active=True)
                )
                writer.add(
                    CheckResult(
                        service_id=service_id,
                        checked_at=NOW + timedelta(seconds=1),
                        status=CheckStatus.UP,
                    )
                )

    event.listen(overview_data, "after_cursor_execute", after_execute)
    try:
        result = await registry_client.get(OVERVIEW, params={"state": "failing"})
    finally:
        event.remove(overview_data, "after_cursor_execute", after_execute)
    assert len(statements) == 1
    assert "LEFT OUTER JOIN LATERAL" in statements[0]
    assert result.json()["total"] == 1
    assert result.json()["items"][0]["last_status"] == "TIMEOUT"
    assert result.json()["inventory"]["paused"] == 2
    updated = await registry_client.get(OVERVIEW, params={"state": "failing"})
    assert updated.json()["total"] == 0
    assert updated.json()["inventory"]["paused"] == 1
