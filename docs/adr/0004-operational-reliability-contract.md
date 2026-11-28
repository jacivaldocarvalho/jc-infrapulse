# ADR 0004 — Provisional operational reliability contract

Status: accepted for Sprint 07 phase B as a documentation contract; measurement and targets beyond API request SLIs remain proposed.

## Context

The API, worker, PostgreSQL history, Prometheus metrics, and local alerts expose different views of reliability. An exporter scrape or heartbeat does not prove functional availability or timely persisted checks. Destination failures must not be counted as platform failures. The existing Compose stack is local, has one worker, and has no production readiness commitment or external alert receiver. See [ADR 0001](0001-http-monitoring.md), [ADR 0002](0002-observability-architecture.md), and the [observability guide](../operations/observability.md).

## Decision

Adopt the [operational reliability contract](../operations/reliability-contract.md) as the source for SLI definitions, eligibility, missing-data states, budgets, and review criteria. Evaluate provisional API SLOs over rolling seven-day windows: 99.5% of eligible functional requests without a 5xx response and 95% completing within one second. Include 4xx in both denominators; 4xx are successful for the absence-of-5xx objective. Exclude only the routes that current middleware excludes: `/health`, `/ready`, and `/metrics`. Require at least 1,000 eligible requests and complete telemetry for each evaluation. The budgets are 0.5% and 5% of eligible requests, respectively.

Keep functional availability, check timeliness, result persistence, and scheduler cycle health without SLOs. Functional availability will use successful **expected** probes, with telemetry gaps reported separately. Timeliness will count due opportunities independently of completed checks, including worker downtime and saturation. Persistence needs restart-safe outcome accounting. Set targets for timeliness and persistence only after instrumentation and baseline review. Keep destination sample availability separate from platform objectives.

## Consequences

The two API SLOs can be calculated from existing counters and histogram buckets, but the thresholds are provisional and do not assert observed attainment. Low volume or missing data yields an unevaluated result, not a pass. Short-window alert thresholds remain distinct from SLO evaluation. Other SLIs require additional instrumentation before they can support objectives. This decision changes documentation only: no metric, alert, scheduler, deployment, security control, or dependency is changed. The single-worker limit, SSRF controls, bounded metric labels, and supply-chain coverage limits remain in force.
