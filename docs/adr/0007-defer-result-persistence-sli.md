# ADR 0007 — Defer the result persistence SLI

Status: accepted for Sprint 07 C5 as a documentation decision; no persistence SLO or runtime change.

## Context

The [operational reliability contract](../operations/reliability-contract.md) proposes confirmed committed eligible results divided by completed eligible checker outcomes over seven days. Today `infrapulse_checks_total` counts a checker result before persistence, while `infrapulse_check_results_persisted_total` counts a confirmed commit. A deleted service is counted separately by `infrapulse_check_results_discarded_total`. These counters are process-local and reset on restart. The worker executes persistence in a thread; asyncio cancellation does not stop a running database commit. A commit can therefore finish after cancellation without incrementing the persistence counter. Process loss, scrape gaps, and an unknown commit outcome also prevent reconciliation of the two counters. See the [observability guide](../operations/observability.md).

## Decision

Defer evaluation of the result persistence SLI and any persistence target. Keep the current counters as diagnostic signals only. Do not divide their seven-day increases and present the ratio as an SLI, infer that a missing counter increment is a failed commit, or treat a confirmed destination `DOWN` result as a platform persistence failure. Keep deletion before commit, controlled shutdown cancellation, known persistence failure, and unknown commit outcome distinct. An unreconciled outcome makes the window unevaluable rather than successful.

This decision leaves the two API request SLOs provisional and unchanged. There is no measured baseline for setting a persistence objective. It does not change metrics, storage, scheduler behavior, alerts, or the CI image inventory; image coverage remains **COVERAGE_PARTIAL**.

## Reconsideration criteria

Reconsider only when all of the following are available:

1. A written eligibility and outcome model defining the checker-result boundary, confirmed commit, deleted-service discard, known failure, cancellation, unknown commit, retry, and duplicate handling.
2. A durable identity and accounting record for each eligible checker outcome, linked to the committed result or a documented discard or failure. Reconcile records after restart and uncertain commits without relying on process counters; retain them for the full evaluation window. Keep unresolved outcomes and telemetry gaps visible, and leave affected windows unevaluable until their outcomes can be established.
3. PostgreSQL-backed tests for commit, rollback, deletion races, cancellation while the commit thread runs, process restart, retry and duplicate handling, and recovery after an uncertain commit. Validate that a commit after cancellation is counted exactly once in the durable accounting and that a scrape gap cannot be mistaken for zero failures.
4. A representative baseline across normal operation, low volume, restarts, and failures. Review the eligibility rules, seven-day window, minimum sample, telemetry completeness, and any proposed objective in the [contract](../operations/reliability-contract.md) before adopting an SLO.

The design must preserve bounded metric labels and avoid claiming exactly-once delivery from metrics alone.
