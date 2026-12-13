# Operational reliability contract — Sprint 07, phases C–D

## Scope and status

This contract defines provisional objectives for the **InfraPulse platform** in the local Compose environment. It does not claim production readiness or change runtime behavior. Only the API request success and latency SLIs have provisional SLOs. The other platform SLIs are diagnostic proposals until their measurement and a baseline are reviewed. The [ADR](../adr/0004-operational-reliability-contract.md) records the decision; the [observability guide](observability.md) describes the current metrics and alerts.

InfraPulse platform reliability concerns API responses, scheduling, persistence, and the ability to observe those operations. A monitored destination's status is a separate, sampled observation. A persisted `DOWN`, `TIMEOUT`, `DNS_ERROR`, `TLS_ERROR`, `CONNECTION_ERROR`, or `HTTP_ERROR` is a completed check, not necessarily a platform failure. Conversely, a healthy exporter or worker heartbeat does not prove that checks were timely or persisted.

## Evaluation rules

- Evaluate rolling seven-day windows ending at the evaluation time. Use UTC and report numerator, denominator, missing-data intervals, and window endpoints with every result. Prometheus retention is at most 15 days or 2 GB; an incomplete window is **unknown**, not a passing SLO.
- The provisional minimum is **1,000 eligible API requests per seven-day window, for each API SLO independently**. Below that count, report the measured fraction and `insufficient sample`; do not label the SLO met or missed. This is an evaluation rule, not the existing alert threshold of 100 requests in five minutes. Revisit the minimum after observing traffic and the statistical usefulness of the result.
- For request SLIs, eligible traffic is all completed functional HTTP requests observed by `ObservabilityMiddleware`, across methods and resolved route templates, including `unmatched`. Exclude `/health`, `/ready`, and `/metrics`, which the middleware does not instrument. Do not exclude client errors: **all 4xx, including 429, count in the denominator and are good for the absence-of-5xx SLI**. 1xx–3xx are also good for that SLI. A response with status 5xx, including the middleware's 500 for failure before response start, is bad. A failure after response start is counted under the status already sent; this is a known measurement limit.
- Planned maintenance, database outages, worker downtime, and saturation are not silently removed from eligible periods. Any future exclusion needs an explicit policy change and recorded reason. Missing Prometheus data is not equivalent to zero failures. Counter resets are handled by `increase`; exporter `up` and heartbeat age are diagnostic signals, not substitutes for request outcomes.
- The budgets below are **per-request counts**, not minutes of downtime. For a denominator `N`, the allowable integer count is `floor((1 − objective) × N)`. These budgets are provisional review thresholds, not evidence of historical attainment.

## Platform SLIs

C1 evaluates the two provisional API objectives against the existing Compose
Prometheus without publishing its port. Run from the repository root:

```sh
docker compose exec -T api python - --url http://prometheus:9090 < scripts/evaluate_api_slos.py
```

The JSON report includes UTC window endpoints, observed scrape gaps, seven-day
series counts, observed request counter resets, and each SLO's numerator and
denominator. Exit codes are 0 when both objectives are met, 1 when at least one
is violated and both are evaluable, and 2 when either is inconclusive.

The evaluator expects one API target and 40,320 scrapes at the configured
15-second cadence. Spacing over 22.5 seconds, failed scrapes, and a scrape
count mismatch make the result inconclusive. Each observed request series
must align with scrapes from its first appearance through the end of the
window, with a baseline at the first scrape. A missing
metric family, inconsistent bucket changes, or disagreement between request
and histogram counts also makes the result inconclusive.

The 128-series limit bounds evaluator work for the single-target Compose
stack. At the configured cadence, 128 full-window series amount to 5,160,960
samples per family. The evaluator requests one extra series to detect
truncation at the limit and caps each HTTP response at 16 MiB before JSON
decoding to bound memory use in the API container. Dense families can reach
the byte limit below the series limit. These are
resource limits, independent of the SLO targets and any production
cardinality budget. Exceeding either limit makes the result inconclusive.

Prometheus `increase` adjusts visible counter resets and can extrapolate
fractional counts. The 1,000-request minimum also applies to observed
counter increments, so extrapolation alone cannot satisfy it. Requests
and resets that occur entirely between scrapes
can escape observation, as can a series that never reaches Prometheus.
Scrape jitter at the window boundaries can make an otherwise healthy
window inconclusive. Probe GETs remain eligible when the probe is enabled.

| SLI and status | Formula and source | Eligibility and interpretation |
| --- | --- | --- |
| API absence of 5xx — **measurable now; provisional SLO 99.5%** | `1 − sum(increase(http_server_requests_total{job="infrapulse-api",status_code=~"5.."}[7d])) / sum(increase(http_server_requests_total{job="infrapulse-api"}[7d]))`. Seven-day error budget: `floor(0.005 × N)` bad requests. | `N` is all eligible functional requests, including 4xx. Requires complete telemetry and `N ≥ 1,000`; at exactly 1,000 requests the budget is five 5xx responses. |
| API latency at most 1 s — **measurable now; provisional SLO 95%** | `sum(increase(http_server_request_duration_seconds_bucket{job="infrapulse-api",le="1.0"}[7d])) / sum(increase(http_server_request_duration_seconds_count{job="infrapulse-api"}[7d]))`. Seven-day error budget: `floor(0.05 × N)` requests above 1 s. | All eligible functional requests, including 4xx and 5xx; duration runs to ASGI completion or error. The 1 s histogram bucket is exact for this threshold; p95 from histogram interpolation is not the SLI. Requires complete telemetry and `N ≥ 1,000`. |
| Scheduler cycle health — **measurable now; no SLO** | `sum(increase(infrapulse_scheduler_cycles_total{job="infrapulse-worker",outcome=~"success|saturated"}[7d])) / sum(increase(infrapulse_scheduler_cycles_total{job="infrapulse-worker"}[7d]))`. | Counts observed cycles. `saturated` is not an internal error, but can still mean late checks. A stopped worker produces no cycles, so this ratio alone cannot measure availability. |
| Functional API availability — **requires durable expected-probe accounting; no SLO** | Successful functional probes / **expected** scheduled probes in seven days. The independent C4 probe observes executed attempts, not a durable expected schedule. | A known unsuccessful or missed probe is bad; an expected probe with lost telemetry remains in the denominator but has an unknown outcome, making the SLI unevaluable until reconciled. Separately report probe failure, probe-runner failure, and telemetry gaps. `/ready` checks database connectivity and may assist diagnosis, but is not a functional probe. `up` only tests the metrics listener. See [ADR 0006](../adr/0006-diagnostic-functional-api-probe.md). |
| Check timeliness — **requires implementation; no SLO** | Eligible check opportunities completed and persisted within an agreed grace period / **all eligible due opportunities** in seven days. | A proposed due opportunity is a slot for an active service anchored to registration/activation and its configured interval. Configuration changes start a new schedule at the recorded change time; deactivation ends future slots. Persist schedule history or an independent due ledger so slots during worker downtime and saturation remain in the denominator. This is a future accounting contract: the current scheduler measures intervals between starts and does not replay missed cycles. Do not reconstruct the denominator solely from completed checks. Define grace after a measured baseline; report lateness distribution and missing opportunities separately. The durable schedule is deferred by [ADR 0005](../adr/0005-defer-durable-check-schedule.md). |
| Result persistence — **deferred; no evaluable SLI or SLO** | Proposed: confirmed committed eligible results / completed eligible checker outcomes in seven days, with restart-safe reconciliation. | A service deleted before commit is a separate discard, not a persistence failure. Controlled shutdown cancellation and unknown commit outcome need separate states. Current pre-commit `checks_total` and post-commit `check_results_persisted_total` can diverge on process loss or a commit completing after cancellation; their ratio is diagnostic only. [ADR 0007](../adr/0007-defer-result-persistence-sli.md) records the deferral. |

The C4 probe is off by default under the `sre-probe` Compose profile. An absent
probe is therefore not evidence of API failure. Its Prometheus target remains
configured, and `up{job="infrapulse-functional-probe"}=0` does not reveal whether
it was intentionally disabled or failed. Keep that state separate from API
request SLIs, which select `job="infrapulse-api"`. When enabled, synthetic
functional requests remain eligible under the unchanged API SLO rules.

The existing cycle, heartbeat, in-flight, capacity, error, and persisted-result metrics remain useful for incident diagnosis. No target URL, IP, service UUID, or free-form error should become a Prometheus label. Any future due-opportunity accounting must preserve the single-worker architecture and the current URL and network controls.

C1/C2 measure observed work and start delay, including eligible attempts whose
checker raises. They cannot reveal every due opportunity during worker downtime
or reconstruct deleted configuration. [ADR 0005](../adr/0005-defer-durable-check-schedule.md)
records the decision to defer durable scheduling and keep check timeliness
unevaluated until a trustworthy denominator exists.

### Phase C evidence and classification (C1–C5)

| SLI | Phase C evidence | Classification |
| --- | --- | --- |
| API absence of 5xx and latency | Existing request counter and duration histogram provide the specified numerator and denominator. C4 synthetic GETs enter both denominators when the optional probe runs. | Measurable; **provisional** 99.5% and 95% SLOs, subject to complete telemetry and 1,000 eligible requests per seven-day window. No representative baseline or attainment claim. |
| Scheduler cycle health | Observed cycle outcomes, heartbeat, and capacity help diagnose worker operation. | Measurable over observed cycles; no SLO and no worker-availability claim. |
| Functional API availability | C4 executes fixed read-only probes and records attempts and outcomes. The profile is off by default; no durable expected-attempt schedule or reconciliation of missed attempts exists. | Diagnostic only; expected-probe SLI unevaluable and no SLO. See [ADR 0006](../adr/0006-diagnostic-functional-api-probe.md). |
| Check timeliness | C1 counts started checks; C2 observes start delay where prior persisted history exists. C3 found that current configuration and counters cannot reconstruct all due opportunities through downtime, saturation, changes, and deletion. | Diagnostic only; due-opportunity SLI unevaluable and no SLO. See [ADR 0005](../adr/0005-defer-durable-check-schedule.md). |
| Result persistence | C5 review finds pre-commit checker outcomes, confirmed post-commit results, and deleted-service discards observable, but counters reset and a commit can finish after task cancellation without a matching increment. Process loss and scrape gaps also leave outcomes unresolved. | Diagnostic only; persistence SLI deferred and no SLO. See [ADR 0007](../adr/0007-defer-result-persistence-sli.md). |

Phase C establishes definitions and diagnostic evidence, not a seven-day baseline. No new target follows from these observations. The CI inventory still covers `backend-image` and `nginx-image` only; other Compose images are outside it, so image coverage remains **COVERAGE_PARTIAL**. The shared backend image used by API, worker, and optional probe does not expand that inventory.

## Phase D closure — alerts and dashboards (D1–D5)

Status: locally validated and documented for review; no production SLO attainment or deployment claim. Phase D adds diagnostic views and tests without changing this contract's eligibility, objectives, or deferred SLIs.

| Increment | Delivered evidence | Local acceptance criterion and result |
| --- | --- | --- |
| D1 — alert and Reliability classification | [Alert rules](../../observability/prometheus/alerts.yaml), [Reliability dashboard](../../observability/grafana/dashboards/reliability.json), and [alert scenarios](../../observability/tests/rules.test.yaml). `NoRecentPersistedUP` identifies active services with observed checks but no recent confirmed `UP`; it does not assign the cause to the worker or destination. | **PASS:** destination outcomes, internal scheduler errors, and failed or absent scrapes remain distinct in scenarios with `DOWN`, zero active services, and missing worker telemetry. |
| D2 — provisional API request views | [API dashboard](../../observability/grafana/dashboards/api.json) and [seven-day PromQL scenarios](../../observability/tests/api-slo.test.yaml). The displayed volume and fractions use existing middleware eligibility, including 4xx and probe GETs when enabled. | **PASS:** each observed fraction requires its own denominator of at least 1,000 requests and no observed failed API scrape. Zero/low volume and absent scrape produce no fraction; counter-reset and eligibility scenarios pass. No panel labels a target met or missed. |
| D3 — functional probe diagnosis | Probe panels in the [Reliability dashboard](../../observability/grafana/dashboards/reliability.json) and [probe scenarios](../../observability/tests/probe-panels.test.yaml). They show exporter reachability, executed attempts by fixed outcome, and last attempt/success timestamps. | **PASS:** exporter `up=0`, absent series, no attempt, observed failure, and success are tested separately. `up=0` can mean the optional profile is off; no functional availability SLI or SLO is asserted. |
| D4 — worker diagnosis | [Worker dashboard](../../observability/grafana/dashboards/worker.json) and [worker scenarios](../../observability/tests/worker-panels.test.yaml). Started checks, observed delay, capacity, saturation, internal errors, confirmed commits, and deletion discards remain separate. | **PASS:** no scrape is unknown, zero active services is distinct, `DOWN` is a destination result, and a persistence-stage error is internal. No due-opportunity or restart-safe persistence denominator is inferred. |
| D5 — joint validation | The [observability guide](observability.md#phase-d-joint-validation) records commands and local results. | **PASS locally:** Prometheus rules and 28 scenarios, three Grafana dashboards, six disposable integration cases, and 57 pertinent backend regressions. |

Acceptance is limited to local behavior and query validation. The two API targets remain **provisional** (99.5% without 5xx and 95% at or below 1 s over seven days), with no representative baseline or claim of attainment. `up` and observed scrape counts cannot prove a complete seven-day telemetry history after an absent series or retention loss; an incomplete window is unknown. The optional probe has no durable expected-attempt schedule; worker start-delay samples omit opportunities during downtime; process counters cannot reconcile uncertain commits. Functional availability, check timeliness, and result persistence therefore remain **unevaluable** as SLIs and have no SLOs. Short-window alerts are diagnostic warnings, not seven-day SLO decisions. CI image coverage remains **COVERAGE_PARTIAL**.

## Monitored destinations

For a selected service and requested window, the PostgreSQL-backed API reports sample availability as `UP results / all persisted check results`. Only HTTP 2xx is `UP`; every other stored status is unsuccessful from the probe's perspective. Mean and p95 response time use stored non-null durations and include DNS and failures, not only successful requests. Zero results mean `no samples`, not 0% or 100% availability. This is a sampled view subject to polling, capacity, network location, policy rejection, and missing attempts; it is **not** a platform SLO or a continuous claim about the destination. No common destination SLO is set here.

## Missing data, review, and limits

Classify `zero eligible requests`, `insufficient sample`, `telemetry gap`, `zero active services`, and `no completed checks despite active services` separately. A zero active-service count makes destination and check-timeliness evaluation not applicable; `infrapulse_active_services = -1` means the worker has not sampled the count yet. A positive active count with no checks requires investigation and cannot be reported as success. Existing API error and latency alerts require 100 requests in five minutes; they are short-window warnings, not seven-day SLO evaluations. Alertmanager's default receiver is local-only and does not notify people.

Review the two provisional objectives, the 1,000-request minimum, and proposed check grace after collecting a representative baseline across normal traffic, low traffic, restarts, and failures. Review again before any deployment or access-model change. Publish the sample count, budget consumption, telemetry completeness, and observed distributions with that review. Check timeliness and persistence may receive targets **only after** their instrumentation is validated and a baseline exists. PostgreSQL check history has no automatic retention; Prometheus and Tempo have separate finite retention. The [E1 retention and recovery policy](retention-and-recovery.md) proposes parameters without implementing or validating recovery. This contract does not define backup, recovery, multi-worker coordination, external notification, authentication, or production availability guarantees.
