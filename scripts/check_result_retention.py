"""E4.1 read-only simulation of provisional check-result retention.

The simulation is restricted to disposable PostgreSQL databases. It never
deletes data and never reports retention compliance.
"""

import argparse
import json
import os
import re
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
from psycopg import Connection

RETENTION_DAYS = 120
_TEST_NAME = re.compile(r"[a-z][a-z0-9_]*_test\Z")

_CLASSIFICATION = """
WITH ranked AS (
    SELECT
        result.*,
        pg_column_size(result) AS logical_bytes,
        row_number() OVER (
            PARTITION BY service_id
            ORDER BY checked_at DESC, id DESC
        ) AS latest_rank
    FROM check_results AS result
), classified AS (
    SELECT
        checked_at < %(cutoff)s AS is_old,
        latest_rank = 1 AS is_anchor,
        logical_bytes
    FROM ranked
)
"""


def _private_passfile(path: Path) -> None:
    details = path.lstat()
    if (
        not stat.S_ISREG(details.st_mode)
        or details.st_uid != os.getuid()
        or details.st_nlink != 1
        or stat.S_IMODE(details.st_mode) != 0o600
    ):
        raise ValueError("Expected owned private libpq passfile")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("Evaluation time must include a timezone")
    return value.astimezone(UTC)


def _validate_summary(summary: dict[str, Any]) -> None:
    integer_fields = (
        "total_rows",
        "old_rows",
        "retained_rows",
        "recent_retained_rows",
        "candidate_rows",
        "protected_old_anchor_rows",
        "future_rows",
        "services_total",
        "services_with_results",
        "estimated_retained_logical_bytes",
        "estimated_candidate_logical_bytes",
        "estimated_total_logical_bytes",
    )
    if any(
        not isinstance(summary.get(field), int) or summary[field] < 0
        for field in integer_fields
    ):
        raise ValueError("Invalid retention simulation counts")
    if (
        summary["total_rows"] != summary["retained_rows"] + summary["candidate_rows"]
        or summary["old_rows"]
        != summary["candidate_rows"] + summary["protected_old_anchor_rows"]
        or summary["retained_rows"]
        != summary["recent_retained_rows"] + summary["protected_old_anchor_rows"]
        or summary["estimated_total_logical_bytes"]
        != summary["estimated_retained_logical_bytes"]
        + summary["estimated_candidate_logical_bytes"]
        or summary["services_with_results"] > summary["services_total"]
    ):
        raise ValueError("Retention simulation reconciliation failed")


def classify_snapshot(
    connection: Connection[Any], evaluation_at: datetime | None = None
) -> dict[str, object]:
    """Classify one established read-only, repeatable-read PostgreSQL snapshot."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_setting('transaction_read_only'), "
            "current_setting('transaction_isolation'), "
            "transaction_timestamp(), pg_current_snapshot()::text"
        )
        metadata = cursor.fetchone()
        if metadata is None:
            raise ValueError("Missing PostgreSQL transaction metadata")
        read_only, isolation, transaction_time, snapshot = metadata
        if read_only != "on" or isolation != "repeatable read":
            raise ValueError(
                "Simulation requires a repeatable-read read-only transaction"
            )
        evaluated = _as_utc(evaluation_at or transaction_time)
        transaction_utc = _as_utc(transaction_time)
        if evaluated > transaction_utc:
            raise ValueError(
                "Evaluation time cannot be later than the transaction time"
            )
        cutoff = evaluated - timedelta(days=RETENTION_DAYS)
        cursor.execute(
            _CLASSIFICATION
            + """
SELECT
    count(*)::bigint AS total_rows,
    count(*) FILTER (WHERE is_old)::bigint AS old_rows,
    count(*) FILTER (WHERE NOT (is_old AND NOT is_anchor))::bigint AS retained_rows,
    count(*) FILTER (WHERE NOT is_old)::bigint AS recent_retained_rows,
    count(*) FILTER (WHERE is_old AND NOT is_anchor)::bigint AS candidate_rows,
    count(*) FILTER (WHERE is_old AND is_anchor)::bigint AS protected_old_anchor_rows,
    count(*) FILTER (WHERE NOT is_old)::bigint AS non_old_rows,
    coalesce(sum(logical_bytes) FILTER (
        WHERE NOT (is_old AND NOT is_anchor)
    ), 0)::bigint AS retained_logical_bytes,
    coalesce(sum(logical_bytes) FILTER (
        WHERE is_old AND NOT is_anchor
    ), 0)::bigint AS candidate_logical_bytes
FROM classified
""",
            {"cutoff": cutoff},
        )
        counts = cursor.fetchone()
        if counts is None:
            raise ValueError("Missing retention classification")
        cursor.execute(
            "SELECT count(*)::bigint, "
            "(SELECT count(DISTINCT service_id)::bigint FROM check_results), "
            "(SELECT count(*)::bigint FROM check_results WHERE checked_at > %(evaluated)s) "
            "FROM services",
            {"evaluated": evaluated},
        )
        relations = cursor.fetchone()
        if relations is None:
            raise ValueError("Missing retention relation estimates")
    (
        total_rows,
        old_rows,
        retained_rows,
        recent_retained_rows,
        candidate_rows,
        protected_old_anchor_rows,
        non_old_rows,
        retained_logical_bytes,
        candidate_logical_bytes,
    ) = counts
    services_total, services_with_results, future_rows = relations
    if non_old_rows != recent_retained_rows:
        raise ValueError("Retention temporal classification mismatch")
    result: dict[str, object] = {
        "simulation_only": True,
        "deletion_performed": False,
        "retention_compliance_evaluated": False,
        "retention_days_provisional": RETENTION_DAYS,
        "evaluation_at_utc": evaluated.isoformat().replace("+00:00", "Z"),
        "cutoff_at_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "snapshot": str(snapshot),
        "transaction_read_only": True,
        "transaction_isolation": "repeatable read",
        "ordering": ["checked_at DESC", "id DESC"],
        "total_rows": int(total_rows),
        "old_rows": int(old_rows),
        "retained_rows": int(retained_rows),
        "recent_retained_rows": int(recent_retained_rows),
        "candidate_rows": int(candidate_rows),
        "protected_old_anchor_rows": int(protected_old_anchor_rows),
        "future_rows": int(future_rows),
        "services_total": int(services_total),
        "services_with_results": int(services_with_results),
        "estimated_retained_logical_bytes": int(retained_logical_bytes),
        "estimated_candidate_logical_bytes": int(candidate_logical_bytes),
        "estimated_total_logical_bytes": int(retained_logical_bytes)
        + int(candidate_logical_bytes),
    }
    _validate_summary(result)
    return result


def simulate_retention(
    passfile: Path,
    *,
    database: str,
    host: str,
    port: int,
    user: str,
    timeout: int = 30,
    evaluation_at: datetime | None = None,
    disposable_test_data: bool = False,
) -> dict[str, object]:
    """Open a protected snapshot and return a deletion-free retention preview."""
    if (
        not disposable_test_data
        or host != "127.0.0.1"
        or not _TEST_NAME.fullmatch(database)
        or not _TEST_NAME.fullmatch(user)
        or not 1 <= port <= 65535
        or not 1 <= timeout <= 300
    ):
        raise ValueError("E4.1 requires a disposable loopback PostgreSQL test database")
    _private_passfile(passfile)
    with (
        psycopg.connect(
            host=host,
            port=port,
            dbname=database,
            user=user,
            passfile=str(passfile.resolve()),
            connect_timeout=timeout,
        ) as connection,
        connection.transaction(),
    ):
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cursor.execute("SET LOCAL TIME ZONE 'UTC'")
        return classify_snapshot(connection, evaluation_at)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--passfile", type=Path, required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=5432)
    parser.add_argument("--user", required=True)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--disposable-test-data", action="store_true")
    arguments = parser.parse_args()
    try:
        result = simulate_retention(
            arguments.passfile,
            database=arguments.database,
            host=arguments.host,
            port=arguments.port,
            user=arguments.user,
            timeout=arguments.timeout,
            disposable_test_data=arguments.disposable_test_data,
        )
    except (OSError, ValueError, psycopg.Error) as error:
        parser.exit(1, f"Retention simulation failed: {type(error).__name__}\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
