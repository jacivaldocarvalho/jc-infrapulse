# Sprint 08 — Phase E check-result retention assessment

Phase E is partially closed. Sizing, index trade-offs, and approval criteria are documented. Representative cost and workload measurements, migration approval, and purge authorization remain pending. This assessment reuses the [Sprint 07 E4.2 benchmark](retention-and-recovery.md#e42-disposable-query-plan-and-index-comparison). It used PostgreSQL 17 on tmpfs, warm cache, and up to one million synthetic rows across 180 days.

## Sizing and index trade-offs

Estimate steady-state rows as active services × observed persisted results per service per day × 120 days, plus older rows protected by the scheduler policy. At a continuous ten-second cadence, one service can produce 8,640 rows per day and 1,036,800 in 120 days. Use observed service counts, cadence, row width, and growth for budget forecasts.

E4.2 estimated 43.8 MB of existing heap and index entries for 333,333 candidates, roughly 131 MB per million rows by proportional scaling. This is a fixture-based capacity reference. Budget primary storage for heap, indexes, build headroom, WAL and bloat. Include replicas where applicable, and price backup storage separately using measured encrypted dump sizes, the provisional 35-day policy, and provider rates. Actual currency costs remain pending those inputs.

| Index option | E4.2 observations at one million rows | Decision |
| --- | --- | --- |
| Existing `(service_id, checked_at, id)` | 186.9 ms for ordered selection of 1,000 candidates. Supports scheduler and API queries. | Retain. |
| Additional B-tree `(checked_at, id)` | 3.6 ms for the same selection. 31.52 MB index, 404 ms concurrent build, and 28.46 MB build WAL. Scheduler median moved from 14.9 to 16.8 ms during the build. | Candidate for future review. Measure insert overhead, tail latency, locks and disk use on representative storage. |
| BRIN `(checked_at)` | 24 KiB and 171.1 ms selection. Benefits varied by fixture size. | Defer for this ordered workload. |

The full preview remained a sequential scan with sorting and window aggregation. E4.2's roughly 66 MB WAL capacity reference was extrapolated from load WAL. Purge WAL, dead tuples, VACUUM duration, reusable space, and filesystem reclamation remain unmeasured.

## Retention and authorization gates

Keep the 120-day result window provisional. Preview against a fixed UTC cutoff, keeping rows at the cutoff and protecting each service's latest result for scheduler continuity. Check history and metrics across the supported 90-day API window. Keep registry records and the separate backup lifecycle outside this policy.

1. **Migration review.** Require a representative read-only baseline and a disposable concurrent-build rehearsal. Compare plans and scheduler/API tail latency under writes. Approve disk, WAL, lock and latency limits, and document recovery from a failed or interrupted build before authorizing any migration.
2. **Purge review.** Require accepted ownership, approved policy and exceptions, independently verified recoverability under the [external backup design](external-backup-design.md), and reconciliation of the read-only candidate counts. Rehearse separately under authorization with stable `(checked_at, id)` ordering, eligibility rechecks under concurrent writes, resumability and batches initially capped at 1,000 rows.
3. **Operational approval.** Require measured WAL, lag where relevant, dead tuples, VACUUM and scheduler/API behavior against agreed limits. Define stop conditions, escalation and recovery. Index rollback cannot recover removed rows. Require explicit approval before enabling expiry.

The current retention path remains read-only. Preserve `external_backup_valid: false`, **COVERAGE_PARTIAL**, and provisional 24-hour RPO and 4-hour RTO.
