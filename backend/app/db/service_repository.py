from uuid import UUID

from sqlalchemy import func, select, true
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import LateralFromClause

from app.models.check_result import CheckResult, CheckStatus
from app.models.service import Service
from app.schemas.service import ServiceOverviewState


def get_service(session: Session, service_id: UUID, *, for_update: bool = False) -> Service | None:
    query = select(Service).where(Service.id == service_id)
    if for_update:
        query = query.with_for_update()
    return session.scalar(query)


def list_services(
    session: Session, limit: int, offset: int, is_active: bool | None
) -> tuple[list[Service], int]:
    query = select(Service)
    count = select(func.count()).select_from(Service)
    if is_active is not None:
        query = query.where(Service.is_active == is_active)
        count = count.where(Service.is_active == is_active)
    items = session.scalars(
        query.order_by(Service.created_at, Service.id).limit(limit).offset(offset)
    ).all()
    return list(items), session.scalar(count) or 0


def list_service_overview(
    session: Session,
    *,
    limit: int,
    offset: int,
    name: str | None,
    is_active: bool | None,
    state: ServiceOverviewState | None,
) -> list[RowMapping]:
    candidates = select(Service)
    if name is not None:
        candidates = candidates.where(Service.name.icontains(name, autoescape=True))
    if is_active is not None:
        candidates = candidates.where(Service.is_active == is_active)
    services = candidates.cte("candidates")

    if state is None:
        total = select(func.count()).select_from(services).scalar_subquery()
        page = (
            select(services)
            .order_by(services.c.created_at, services.c.id)
            .limit(limit)
            .offset(offset)
            .cte("page")
        )
        latest = _latest_check(page.c.id)
        items = select(page, latest).select_from(page.outerjoin(latest, true())).subquery()
    else:
        latest = _latest_check(services.c.id)
        status = latest.c.last_status
        matches = {
            "up": status == CheckStatus.UP,
            "failing": status != CheckStatus.UP,
            "unchecked": status.is_(None),
        }
        filtered = (
            select(services, latest)
            .select_from(services.outerjoin(latest, true()))
            .where(matches[state])
            .cte("filtered")
        )
        total = select(func.count()).select_from(filtered).scalar_subquery()
        items = (
            select(filtered)
            .order_by(filtered.c.created_at, filtered.c.id)
            .limit(limit)
            .offset(offset)
            .subquery()
        )

    inventory = (
        select(
            func.count().label("inventory_total"),
            func.count().filter(Service.is_active.is_(True)).label("inventory_active"),
            func.count().filter(Service.is_active.is_(False)).label("inventory_paused"),
            total.label("filtered_total"),
        )
        .select_from(Service)
        .subquery()
    )
    # Keep one aggregate row even when the requested page has no items.
    statement = (
        select(inventory, items)
        .select_from(inventory.outerjoin(items, true()))
        .order_by(items.c.created_at, items.c.id)
    )
    return list(session.execute(statement).mappings())


def _latest_check(service_id: ColumnElement[UUID]) -> LateralFromClause:
    return (
        select(
            CheckResult.status.label("last_status"),
            CheckResult.checked_at.label("last_checked_at"),
        )
        .where(CheckResult.service_id == service_id)
        .order_by(CheckResult.checked_at.desc(), CheckResult.id.desc())
        .limit(1)
        .lateral("latest")
    )
