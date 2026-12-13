"""E4.1 retention simulation tests with disposable PostgreSQL 17 data."""

import os
import secrets
import subprocess
import tempfile
import time
import unittest
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from check_result_retention import (
    _CLASSIFICATION,
    _validate_summary,
    classify_snapshot,
    simulate_retention,
)


class RetentionValidationTests(unittest.TestCase):
    def test_reconciliation_rejects_inconsistent_counts(self) -> None:
        summary = {
            "total_rows": 2,
            "old_rows": 1,
            "retained_rows": 2,
            "recent_retained_rows": 1,
            "candidate_rows": 1,
            "protected_old_anchor_rows": 0,
            "future_rows": 0,
            "services_total": 1,
            "services_with_results": 1,
            "estimated_retained_logical_bytes": 1,
            "estimated_candidate_logical_bytes": 1,
            "estimated_total_logical_bytes": 2,
        }
        with self.assertRaises(ValueError):
            _validate_summary(summary)

    def test_non_disposable_destination_is_rejected_before_connection(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            passfile = Path(temporary) / "pgpass"
            passfile.write_text("127.0.0.1:5432:production:admin_test:synthetic\n")
            passfile.chmod(0o600)
            with self.assertRaises(ValueError):
                simulate_retention(
                    passfile,
                    database="production",
                    host="127.0.0.1",
                    port=5432,
                    user="admin_test",
                    disposable_test_data=True,
                )

    def test_insecure_passfile_is_rejected_before_connection(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            passfile = Path(temporary) / "pgpass"
            passfile.write_text("127.0.0.1:5432:retention_test:admin_test:synthetic\n")
            passfile.chmod(0o644)
            with self.assertRaises(ValueError):
                simulate_retention(
                    passfile,
                    database="retention_test",
                    host="127.0.0.1",
                    port=5432,
                    user="admin_test",
                    disposable_test_data=True,
                )


@unittest.skipUnless(
    os.environ.get("INFRAPULSE_RUN_BACKUP_INTEGRATION") == "1",
    "Set INFRAPULSE_RUN_BACKUP_INTEGRATION=1 for disposable Docker test",
)
class DisposableRetentionTests(unittest.TestCase):
    def test_boundaries_ties_snapshot_concurrency_and_no_mutation(self) -> None:
        name = f"infrapulse-e41-{secrets.token_hex(6)}"
        password = secrets.token_hex(24)
        run_id = os.environ.get("INFRAPULSE_RECOVERY_TEST_RUN")
        labels = ["--label", f"infrapulse.recovery-test={run_id}"] if run_id else []
        environment = os.environ | {
            "POSTGRES_PASSWORD": password,
            "POSTGRES_USER": "retention_test",
            "POSTGRES_DB": "retention_test",
        }
        subprocess.run(
            [
                "docker",
                "run",
                "--detach",
                "--rm",
                *labels,
                "--name",
                name,
                "--tmpfs",
                "/var/lib/postgresql/data",
                "--publish",
                "127.0.0.1::5432",
                "--env",
                "POSTGRES_PASSWORD",
                "--env",
                "POSTGRES_USER",
                "--env",
                "POSTGRES_DB",
                "postgres:17-bookworm",
            ],
            env=environment,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
        try:
            deadline = time.monotonic() + 60
            while True:
                ready = subprocess.run(
                    ["docker", "exec", name, "pg_isready", "-U", "retention_test"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=5,
                )
                if ready.returncode == 0:
                    break
                if time.monotonic() >= deadline:
                    self.fail("Disposable PostgreSQL did not become ready")
                time.sleep(1)
            port = int(
                subprocess.run(
                    ["docker", "port", name, "5432/tcp"],
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=5,
                ).stdout.rsplit(":", 1)[1]
            )
            with tempfile.TemporaryDirectory() as temporary:
                passfile = Path(temporary) / "pgpass"
                passfile.write_text(
                    f"127.0.0.1:{port}:retention_test:retention_test:{password}\n"
                )
                passfile.chmod(0o600)

                def connect() -> psycopg.Connection[Any]:
                    return psycopg.connect(
                        host="127.0.0.1",
                        port=port,
                        dbname="retention_test",
                        user="retention_test",
                        passfile=str(passfile),
                    )

                evaluation = datetime.now(UTC) - timedelta(seconds=2)
                cutoff = evaluation - timedelta(days=120)
                service_ids = [UUID(int=value) for value in range(1, 7)]
                result_ids = [UUID(int=value) for value in range(101, 109)]
                with connect() as setup:
                    setup.execute(
                        "CREATE TABLE services (id uuid PRIMARY KEY, name text NOT NULL); "
                        "CREATE TABLE check_results ("
                        "id uuid PRIMARY KEY, service_id uuid NOT NULL REFERENCES services(id), "
                        "checked_at timestamptz NOT NULL, status text NOT NULL, "
                        "error_message varchar(200))"
                    )
                empty = simulate_retention(
                    passfile,
                    database="retention_test",
                    host="127.0.0.1",
                    port=port,
                    user="retention_test",
                    evaluation_at=evaluation,
                    disposable_test_data=True,
                )
                for field in (
                    "total_rows",
                    "old_rows",
                    "retained_rows",
                    "candidate_rows",
                    "protected_old_anchor_rows",
                    "estimated_total_logical_bytes",
                ):
                    self.assertEqual(empty[field], 0)

                with connect() as setup, setup.cursor() as cursor:
                    cursor.executemany(
                        "INSERT INTO services (id, name) VALUES (%s, %s)",
                        [
                            (identifier, f"Synthetic {index}")
                            for index, identifier in enumerate(service_ids)
                        ],
                    )
                    setup.execute(
                        "INSERT INTO check_results "
                        "(id, service_id, checked_at, status, error_message) "
                        "VALUES (%s, %s, %s, 'UP', 'boundary')",
                        (result_ids[1], service_ids[0], cutoff),
                    )
                no_candidates = simulate_retention(
                    passfile,
                    database="retention_test",
                    host="127.0.0.1",
                    port=port,
                    user="retention_test",
                    evaluation_at=evaluation,
                    disposable_test_data=True,
                )
                self.assertEqual(no_candidates["total_rows"], 1)
                self.assertEqual(no_candidates["candidate_rows"], 0)
                self.assertEqual(no_candidates["protected_old_anchor_rows"], 0)
                self.assertEqual(no_candidates["retained_rows"], 1)
                self.assertEqual(no_candidates["estimated_candidate_logical_bytes"], 0)

                with connect() as setup, setup.cursor() as cursor:
                    cursor.executemany(
                        "INSERT INTO check_results "
                        "(id, service_id, checked_at, status, error_message) "
                        "VALUES (%s, %s, %s, 'UP', %s)",
                        [
                            (
                                result_ids[0],
                                service_ids[0],
                                cutoff - timedelta(microseconds=1),
                                "old",
                            ),
                            (
                                result_ids[7],
                                service_ids[0],
                                cutoff + timedelta(microseconds=1),
                                "after-boundary",
                            ),
                            (
                                result_ids[2],
                                service_ids[1],
                                cutoff - timedelta(seconds=2),
                                "tie-low",
                            ),
                            (
                                result_ids[3],
                                service_ids[1],
                                cutoff - timedelta(seconds=2),
                                "tie-high",
                            ),
                            (
                                result_ids[4],
                                service_ids[2],
                                cutoff - timedelta(days=1),
                                "only-old",
                            ),
                            (
                                result_ids[5],
                                service_ids[4],
                                evaluation + timedelta(seconds=1),
                                "future",
                            ),
                        ],
                    )
                before = self._snapshot(connect)
                result = simulate_retention(
                    passfile,
                    database="retention_test",
                    host="127.0.0.1",
                    port=port,
                    user="retention_test",
                    evaluation_at=evaluation,
                    disposable_test_data=True,
                )
                self.assertTrue(result["simulation_only"])
                self.assertFalse(result["deletion_performed"])
                self.assertFalse(result["retention_compliance_evaluated"])
                self.assertTrue(result["transaction_read_only"])
                self.assertEqual(result["transaction_isolation"], "repeatable read")
                self.assertEqual(
                    result["cutoff_at_utc"], cutoff.isoformat().replace("+00:00", "Z")
                )
                self.assertEqual(result["total_rows"], 7)
                self.assertEqual(result["old_rows"], 4)
                self.assertEqual(result["candidate_rows"], 2)
                self.assertEqual(result["protected_old_anchor_rows"], 2)
                self.assertEqual(result["recent_retained_rows"], 3)
                self.assertEqual(result["retained_rows"], 5)
                self.assertEqual(result["future_rows"], 1)
                self.assertEqual(result["services_total"], 6)
                self.assertEqual(result["services_with_results"], 4)
                estimate = result["estimated_candidate_logical_bytes"]
                assert isinstance(estimate, int)
                self.assertGreater(estimate, 0)
                self.assertEqual(self._snapshot(connect), before)

                with connect() as unprotected, self.assertRaises(ValueError):
                    classify_snapshot(unprotected, evaluation)
                self.assertEqual(self._snapshot(connect), before)

                with (
                    connect() as invalid_clock,
                    invalid_clock.transaction(),
                    self.assertRaises(ValueError),
                ):
                    invalid_clock.execute(
                        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                    )
                    classify_snapshot(
                        invalid_clock, datetime.now(UTC) + timedelta(days=1)
                    )
                self.assertEqual(self._snapshot(connect), before)

                with (
                    connect() as preview,
                    preview.transaction(),
                ):
                    preview.execute(
                        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                    )
                    preview.execute("SET LOCAL TIME ZONE 'UTC'")
                    first = classify_snapshot(preview, evaluation)
                    with connect() as writer:
                        writer.execute(
                            "INSERT INTO check_results "
                            "(id, service_id, checked_at, status) VALUES (%s, %s, %s, 'UP')",
                            (result_ids[6], service_ids[5], evaluation),
                        )
                    second = classify_snapshot(preview, evaluation)
                    for field in (
                        "snapshot",
                        "total_rows",
                        "retained_rows",
                        "candidate_rows",
                        "protected_old_anchor_rows",
                    ):
                        self.assertEqual(first[field], second[field])
                    with preview.cursor() as cursor:
                        cursor.execute(
                            _CLASSIFICATION
                            + "SELECT id FROM ranked WHERE checked_at < %(cutoff)s "
                            "AND latest_rank > 1 ORDER BY id",
                            {"cutoff": cutoff},
                        )
                        candidates = [row[0] for row in cursor.fetchall()]
                        cursor.execute(
                            _CLASSIFICATION
                            + "SELECT id FROM ranked WHERE latest_rank = 1 ORDER BY id",
                            {"cutoff": cutoff},
                        )
                        anchors = [row[0] for row in cursor.fetchall()]
                    self.assertEqual(candidates, [result_ids[0], result_ids[2]])
                    self.assertEqual(
                        anchors, [result_ids[index] for index in (3, 4, 5, 7)]
                    )
                after_writer = self._snapshot(connect)
                self.assertEqual(after_writer[0], before[0])
                self.assertEqual(
                    [row for row in after_writer[1] if row[0] != result_ids[6]],
                    before[1],
                )
                after_concurrency = simulate_retention(
                    passfile,
                    database="retention_test",
                    host="127.0.0.1",
                    port=port,
                    user="retention_test",
                    evaluation_at=evaluation,
                    disposable_test_data=True,
                )
                self.assertEqual(after_concurrency["total_rows"], 8)
                self.assertEqual(after_concurrency["services_with_results"], 5)
                self.assertEqual(self._snapshot(connect), after_writer)
        finally:
            subprocess.run(
                ["docker", "stop", name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=30,
            )

    @staticmethod
    def _snapshot(
        connect: Callable[[], psycopg.Connection[Any]],
    ) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
        with connect() as connection:
            return (
                connection.execute(
                    "SELECT *, xmin::text FROM services ORDER BY id"
                ).fetchall(),
                connection.execute(
                    "SELECT *, xmin::text FROM check_results ORDER BY id"
                ).fetchall(),
            )


if __name__ == "__main__":
    unittest.main()
