import math
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import case, extract, func, literal, select, text, true
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session, aliased

from app.models.check_result import CheckResult, CheckStatus
from app.models.service import Service
from app.monitoring.checker import CheckOutcome, CheckTarget
from app.schemas.monitoring import CheckFilters, CheckWindow


def save_result(session: Session, outcome: CheckOutcome) -> bool:
    with session.begin():
        # Serialize against DELETE; cascade handles deletion after this transaction.
        if (
            session.scalar(
                select(Service.id).where(Service.id == outcome.service_id).with_for_update()
            )
            is None
        ):
            return False
        session.add(
            CheckResult(
                service_id=outcome.service_id,
                checked_at=outcome.checked_at,
                status=outcome.status,
                http_status_code=outcome.http_status_code,
                response_time_ms=outcome.response_time_ms,
                error_message=outcome.error_message,
            )
        )
    return True


def list_due_targets(session: Session, limit: int, excluded: set[UUID]) -> list[CheckTarget]:
    latest = (
        select(CheckResult.checked_at)
        .where(CheckResult.service_id == Service.id)
        .order_by(CheckResult.checked_at.desc(), CheckResult.id.desc())
        .limit(1)
        .correlate(Service)
        .scalar_subquery()
    )
    query = (
        select(Service)
        .where(
            Service.is_active.is_(True),
            Service.id.not_in(excluded),
            (latest.is_(None))
            | (
                extract("epoch", literal(datetime.now(UTC))) - extract("epoch", latest)
                >= Service.check_interval_seconds
            ),
        )
        .order_by(latest.asc().nulls_first(), Service.id)
        .limit(limit)
    )
    return [
        CheckTarget(s.id, s.url, s.timeout_seconds, s.check_interval_seconds)
        for s in session.scalars(query)
    ]


def active_target(session: Session, service_id: UUID) -> CheckTarget | None:
    latest = (
        select(CheckResult.checked_at)
        .where(CheckResult.service_id == Service.id)
        .order_by(CheckResult.checked_at.desc(), CheckResult.id.desc())
        .limit(1)
        .correlate(Service)
        .scalar_subquery()
    )
    row = session.execute(
        select(Service, latest).where(Service.id == service_id, Service.is_active.is_(True))
    ).one_or_none()
    if row is None:
        return None
    service, last_checked_at = row
    return CheckTarget(
        service.id,
        service.url,
        service.timeout_seconds,
        service.check_interval_seconds,
        last_checked_at,
    )


def latest_result(
    session: Session, service_id: UUID, window: CheckWindow | None = None
) -> CheckResult | None:
    query = select(CheckResult).where(CheckResult.service_id == service_id)
    if window is not None:
        query = query.where(
            CheckResult.checked_at >= window.start, CheckResult.checked_at < window.end
        )
    return session.scalar(
        query.order_by(CheckResult.checked_at.desc(), CheckResult.id.desc()).limit(1)
    )


def list_results(
    session: Session,
    service_id: UUID,
    window: CheckWindow,
    limit: int,
    offset: int,
    filters: CheckFilters,
) -> tuple[list[CheckResult], int] | None:
    conditions = [
        CheckResult.service_id == service_id,
        CheckResult.checked_at >= window.start,
        CheckResult.checked_at < window.end,
    ]
    if filters.status is not None:
        conditions.append(CheckResult.status == filters.status)
    if filters.http_status_code is not None:
        conditions.append(CheckResult.http_status_code == filters.http_status_code)
    if filters.min_latency_ms is not None:
        conditions.append(CheckResult.response_time_ms >= filters.min_latency_ms)
    if filters.max_latency_ms is not None:
        conditions.append(CheckResult.response_time_ms <= filters.max_latency_ms)

    total = select(func.count()).select_from(CheckResult).where(*conditions).scalar_subquery()
    page = (
        select(CheckResult)
        .where(*conditions)
        .order_by(CheckResult.checked_at.desc(), CheckResult.id.desc())
        .limit(limit)
        .offset(offset)
        .subquery()
    )
    check = aliased(CheckResult, page)
    rows = session.execute(
        select(check, total)
        .select_from(Service)
        .outerjoin(page, true())
        .where(Service.id == service_id)
        .order_by(check.checked_at.desc(), check.id.desc())
    ).all()
    if not rows:
        return None
    return [item for item, _ in rows if item is not None], rows[0][1]


MAX_INCIDENT_CHECKS = 100_000

# Counting UPs backwards assigns each failure run to its first subsequent UP.
# Group zero has no recovery in the window. The predecessor only qualifies the
# start of a run, so it never contributes duration, gaps or failures.
_INCIDENTS = text("""
    WITH bounded_checks AS MATERIALIZED (
        SELECT id, checked_at, status
        FROM check_results
        WHERE service_id = :service_id AND checked_at >= :start AND checked_at < :end
        ORDER BY checked_at, id
        LIMIT :scan_limit
    ),
    scan AS (
        SELECT count(*) AS check_count FROM bounded_checks
    ),
    observations AS (
        SELECT *,
            count(*) FILTER (WHERE status = 'UP') OVER (
                ORDER BY checked_at DESC, id DESC ROWS UNBOUNDED PRECEDING
            ) AS run,
            lag(status) OVER chronological AS previous_status,
            lag(checked_at) OVER chronological AS previous_at
        FROM bounded_checks
        WHERE (SELECT check_count FROM scan) < :scan_limit
        WINDOW chronological AS (ORDER BY checked_at, id)
    ),
    runs AS MATERIALIZED (
        SELECT
            CAST(min(CAST(id AS text)) FILTER (
                WHERE status <> 'UP' AND (previous_status IS NULL OR previous_status = 'UP')
            ) AS uuid) AS first_failure_id,
            min(checked_at) FILTER (WHERE status <> 'UP') AS first_failed_at,
            max(checked_at) FILTER (WHERE status <> 'UP') AS last_failed_at,
            max(checked_at) FILTER (WHERE status = 'UP') AS recovered_at,
            count(*) FILTER (WHERE status <> 'UP') AS failure_count,
            bool_or(previous_status IS NULL) FILTER (WHERE status <> 'UP') AS starts_window,
            max(extract(epoch FROM checked_at - previous_at)) FILTER (
                WHERE previous_status <> 'UP'
            ) AS max_gap_seconds
        FROM observations
        GROUP BY run
        HAVING count(*) FILTER (WHERE status <> 'UP') > 0
    ),
    page AS (
        SELECT * FROM runs
        ORDER BY first_failed_at DESC, first_failure_id DESC
        LIMIT :limit OFFSET :offset
    )
    SELECT
        scan.check_count,
        (SELECT count(*) FROM runs) AS total,
        page.first_failure_id,
        page.first_failed_at,
        page.last_failed_at,
        page.recovered_at,
        page.recovered_at IS NULL AS is_open,
        page.failure_count,
        page.starts_window AND (
            SELECT status FROM check_results
            WHERE service_id = :service_id AND checked_at < :start
            ORDER BY checked_at DESC, id DESC
            LIMIT 1
        ) IS DISTINCT FROM 'UP' AS start_truncated,
        extract(epoch FROM coalesce(page.recovered_at, page.last_failed_at)
            - page.first_failed_at) AS observed_duration_seconds,
        page.max_gap_seconds
    FROM services
    CROSS JOIN scan
    LEFT JOIN page ON true
    WHERE services.id = :service_id
    ORDER BY page.first_failed_at DESC, page.first_failure_id DESC
""")


def list_incidents(
    session: Session, service_id: UUID, window: CheckWindow, limit: int, offset: int
) -> list[RowMapping]:
    return list(
        session.execute(
            _INCIDENTS,
            {
                "service_id": service_id,
                "start": window.start,
                "end": window.end,
                "scan_limit": MAX_INCIDENT_CHECKS + 1,
                "limit": limit,
                "offset": offset,
            },
        ).mappings()
    )


def aggregate_results(
    session: Session, service_id: UUID, window: CheckWindow
) -> tuple[int, int, float | None, float | None]:
    conditions = (
        CheckResult.service_id == service_id,
        CheckResult.checked_at >= window.start,
        CheckResult.checked_at < window.end,
    )
    row = session.execute(
        select(
            func.count(),
            func.sum(case((CheckResult.status == CheckStatus.UP, 1), else_=0)),
            func.avg(CheckResult.response_time_ms),
            func.count(CheckResult.response_time_ms),
        )
        .select_from(CheckResult)
        .where(*conditions)
    ).one()
    total, up, average, samples = int(row[0]), int(row[1] or 0), row[2], int(row[3])
    p95: float | None = None
    if samples:
        if session.get_bind().dialect.name == "postgresql":
            p95 = session.scalar(
                select(func.percentile_cont(0.95).within_group(CheckResult.response_time_ms)).where(
                    *conditions
                )
            )
        else:
            # Portable equivalent for SQLite fixtures: fetch at most two values.
            rank = (samples - 1) * 0.95
            values = list(
                session.scalars(
                    select(CheckResult.response_time_ms)
                    .where(*conditions, CheckResult.response_time_ms.is_not(None))
                    .order_by(CheckResult.response_time_ms)
                    .offset(math.floor(rank))
                    .limit(2)
                )
            )
            low = values[0]
            high = values[-1]
            assert low is not None and high is not None
            p95 = low + (high - low) * (rank - math.floor(rank))
    return total, up, average, p95
