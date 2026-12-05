# ADR 0005 — Defer a durable check schedule

Status: accepted for Sprint 07 C3 as an architectural decision; no scheduler or schema change.

## Context

The current single worker selects only active services that fit free capacity. A service is due when it has no result or its latest **persisted** `checked_at` plus the current interval has elapsed. An in-memory monotonic deadline prevents immediate repetition after an attempt, including one that fails to persist. On restart, that deadline is lost and the last persisted result restores eligibility. Saturated cycles defer checks; missed cycles are not replayed. Deletion cascades to check history. See [ADR 0001](0001-http-monitoring.md) and the [monitoring guide](../operations/monitoring.md).

An independent slot schedule would instead define expected times from activation and interval changes. Its slots would exist during worker downtime even when no check starts or commits. This is a different denominator and potentially a different execution model. The [operational contract](../operations/reliability-contract.md) describes this as a future check-timeliness SLI, with no target today.

## Alternatives considered

| Alternative | Denominator and worker downtime | Configuration, storage, and complexity |
| --- | --- | --- |
| Keep C1/C2 observations | No complete due-opportunity denominator. Started, completed, persisted, saturation, and observed start delay describe work seen by the worker; downtime has no per-service record. | No new schema or execution semantics. Process counters reset on restart; delay samples require a prior persisted result. |
| Reconstruct from configuration history | Could derive theoretical independent slots through downtime only if activation, interval changes, deactivation, and deletion are recorded completely. It cannot reconstruct actual in-memory deadlines or uncommitted attempts under current semantics. | Requires transactional configuration history, boundary rules, retention beyond the evaluation window, and reconciliation with results. Current service rows contain only the latest configuration. |
| Durable opportunity ledger or rule | Can preserve independently defined slots through downtime and make a proposed denominator auditable. It does not guarantee that a slot was executed or a result committed. | Requires schema, transactional links to configuration changes, slot-to-attempt states, indexes, retention and storage limits. Count grows with active services and frequency. |
| Persistent scheduler state | A durable next-due value can help recovery, but advancing one value after downtime can still hide missed slots. It needs a ledger or reproducible rule for a complete denominator. | Changes selection and recovery behavior, increases transaction and failure-state complexity, and still does not provide exactly-once delivery. |

## Decision

Keep C1/C2 as diagnostic instrumentation and **defer** a durable schedule, configuration history, and global check-timeliness SLO. Do not infer due opportunities from completed checks, the observed-delay histogram, current registry rows, or a simple active-time/interval calculation. The current system cannot calculate a trustworthy global timeliness denominator across downtime, interval changes, deletions, and attempts without a persisted result. An unknown or missing opportunity must not be reported as timely.

## Accepted risks and reconsideration

During worker downtime or saturation, checks may be late or absent without a per-service opportunity record. Restart can repeat an attempt that did not commit. Process metrics reset; results deleted with a service cannot reconstruct its former schedule. The platform remains single-worker, without a durable queue or exactly-once guarantee. C1/C2 continue to support diagnosis, not an SLO claim.

Reconsider this decision only when all of the following are available:

1. An agreed need to evaluate timeliness over a specified window and a bounded set of services, with an owner for the metric and a retention requirement.
2. A written slot definition covering activation, first check, interval changes, deactivation, deletion, grace, clock changes, and unknown outcomes, including slots during worker downtime.
3. A reviewed transactional design for recording configuration and slot/attempt state, plus storage-growth and retention estimates for the chosen window.
4. PostgreSQL tests showing reproducible denominators across restart, downtime, saturation, concurrent configuration changes, rollback, deletion, and a failure between attempt start and result commit.
5. A measured baseline and explicit review of the [operational contract](../operations/reliability-contract.md) before any timeliness target is set.

Any future design must retain the single-worker boundary, controlled HTTP transport, SSRF protections, bounded metric labels, and existing DevSecOps evidence limits. A ledger alone must not be described as delivery assurance or exactly-once execution.
