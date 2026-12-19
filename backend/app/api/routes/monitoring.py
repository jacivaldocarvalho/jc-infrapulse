from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, FiniteFloat, ValidationError
from sqlalchemy.orm import Session

from app.db.check_repository import MAX_INCIDENT_CHECKS, list_incidents, list_results
from app.db.session import get_session
from app.models.check_result import CheckStatus
from app.schemas.errors import QUERY_VALIDATION_ERROR
from app.schemas.monitoring import (
    CheckFilters,
    CheckPage,
    CheckResponse,
    CheckWindow,
    IncidentPage,
    IncidentResponse,
    ServiceMetrics,
    ServiceStatus,
)
from app.services.metrics import service_metrics, service_status
from app.services.service_registry import ServiceNotFoundError

router = APIRouter(prefix="/api/v1/services", tags=["monitoring"])
DatabaseSession = Annotated[Session, Depends(get_session)]


def get_window(start: AwareDatetime | None = None, end: AwareDatetime | None = None) -> CheckWindow:
    values = {}
    if start is not None:
        values["start"] = start
    if end is not None:
        values["end"] = end
    try:
        return CheckWindow(**values)
    except ValidationError as exc:
        raise HTTPException(422, "Period must be positive and no greater than 90 days") from exc


def get_check_filters(
    status: CheckStatus | None = None,
    http_status_code: Annotated[int | None, Query(ge=100, le=599)] = None,
    min_latency_ms: Annotated[FiniteFloat | None, Query(ge=0)] = None,
    max_latency_ms: Annotated[FiniteFloat | None, Query(ge=0)] = None,
) -> CheckFilters:
    try:
        return CheckFilters(
            status=status,
            http_status_code=http_status_code,
            min_latency_ms=min_latency_ms,
            max_latency_ms=max_latency_ms,
        )
    except ValidationError as exc:
        raise HTTPException(422, "Minimum latency must be no greater than maximum latency") from exc


@router.get(
    "/{service_id}/checks", response_model=CheckPage, responses={422: QUERY_VALIDATION_ERROR}
)
def get_checks(
    service_id: UUID,
    session: DatabaseSession,
    window: Annotated[CheckWindow, Depends(get_window)],
    filters: Annotated[CheckFilters, Depends(get_check_filters)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> CheckPage:
    result = list_results(session, service_id, window, limit, offset, filters)
    if result is None:
        raise ServiceNotFoundError
    items, total = result
    return CheckPage(
        items=[CheckResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{service_id}/incidents", response_model=IncidentPage, responses={422: QUERY_VALIDATION_ERROR}
)
def get_incidents(
    service_id: UUID,
    session: DatabaseSession,
    window: Annotated[CheckWindow, Depends(get_window)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> IncidentPage:
    rows = list_incidents(session, service_id, window, limit, offset)
    if not rows:
        raise ServiceNotFoundError
    first = rows[0]
    if first["check_count"] > MAX_INCIDENT_CHECKS:
        raise HTTPException(422, "Period contains more than 100000 checks. Narrow the period.")
    return IncidentPage(
        items=[
            IncidentResponse.model_validate(row)
            for row in rows
            if row["first_failure_id"] is not None
        ],
        total=first["total"],
        limit=limit,
        offset=offset,
        start=window.start,
        end=window.end,
    )


@router.get("/{service_id}/metrics", response_model=ServiceMetrics)
def get_metrics(
    service_id: UUID, session: DatabaseSession, window: Annotated[CheckWindow, Depends(get_window)]
) -> ServiceMetrics:
    return service_metrics(session, service_id, window)


@router.get("/{service_id}/status", response_model=ServiceStatus)
def get_status(service_id: UUID, session: DatabaseSession) -> ServiceStatus:
    return service_status(session, service_id)
