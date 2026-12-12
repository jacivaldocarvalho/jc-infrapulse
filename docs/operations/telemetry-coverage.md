# Sprint 08 — Phase D telemetry coverage diagnosis

Phase D is partially closed. This review maps repository configuration and Sprint 07 evidence. Configured coverage describes available signals. Observed coverage describes signals seen in disposable runs. Verified coverage applies to specific assertions exercised in those runs. Representative continuity, cardinality and effective retention measurements remain pending.

## Signal inventory

| Component | Signals | Coverage gap |
| --- | --- | --- |
| API | Request counts and latency histograms by method, route template and status; process and loop gauges; sanitized JSON access logs; sampled request and database spans. | Health routes are excluded from request telemetry. Database spans cover application operations; PostgreSQL has no dedicated scrape target. |
| Worker | Started tasks, start delay, destination results and duration, capacity, cycle and stage errors, persistence, discards, cancellations and heartbeat; JSON lifecycle and checker logs; sampled scheduler, checker and database spans. | One worker. Process-local counters omit downtime and may miss commits completed after cancellation. |
| Optional functional probe | Attempt outcomes and last attempt/success timestamps. | Metrics only. Disabled profile, missed scrapes and missed attempts leave coverage gaps. |
| Optional backup observer | Scan health, evidence validity, stage timestamps and durations, and retention preview. | Evidence is local or simulated. External validity remains false. |
| Telemetry stack | Prometheus self-scrape and alert evaluation, Grafana queries, local Alertmanager, Collector and Tempo endpoints and runtime logs. | No independent monitoring of the stack or external paging. Collector and Tempo lack dedicated scrape targets in the current configuration. |
| Other surfaces | Frontend and PostgreSQL runtime diagnostics, with frontend requests visible at the API boundary where eligible. | No dedicated browser experience or PostgreSQL exporter in the configured scrape inventory. No centralized log store. |

The [metrics and trace catalog](observability.md) and [scrape configuration](../../observability/prometheus/prometheus.yaml) provide the detailed inventory.

## Signal quality

- **Cardinality.** Method normalization, route templates and bounded status, outcome, stage and error categories limit label growth. Histograms multiply series across buckets and label combinations. Measure active series and churn per job. Checker identifiers remain in logs. Trace and span IDs correlate JSON logs when context exists, including unsampled contexts.
- **Continuity.** Scrapes and rule evaluations run every 15 seconds. Resets, absent samples, disabled targets and exporter failures need distinct interpretations. A successful scrape confirms exporter reachability. Sampled traces and volatile queues leave gaps during outages, and queue recovery cannot recreate dropped spans.
- **Retention.** Prometheus is configured for 15 days and 2 GB, so size pressure can shorten the usable window. Tempo targets 72 hours of block retention with asynchronous compaction. Measure effective history and disk pressure for both. Runtime log retention and completeness remain unverified.
- **Indicator reliability.** API objectives remain provisional. Evaluation requires complete seven-day telemetry and at least 1,000 eligible requests. Probe traffic can bias low-volume windows. Worker observations describe executed attempts and confirmed persistence, with durable denominators still missing. Keep platform faults, destination failures and missing telemetry distinct.

## Evidence and priorities

The [Sprint 07 report](../history/sprints/sprint07-report.md) records observed disposable stack signals and verified Prometheus rule scenarios, Grafana queries, collector failure and recovery, probe gaps, and worker shutdown. Earlier [observability validation](observability.md) exercised trace queries and log correlation. This diagnosis reused those records and performed a static review. Effective retention, representative continuity, and SLO attainment remain unverified.

1. Measure target continuity, missing intervals, resets, effective retention and active series over a representative seven-day window. Record traffic mix and probe state before evaluating provisional API objectives.
2. Measure trace delivery and runtime log retention through restarts. Review ownership for telemetry outages, PostgreSQL visibility and browser coverage using the [operational response plan](ownership-and-response.md).
3. Preserve diagnostic-only status for timeliness and persistence until restart-safe denominators are available. Keep backup and recovery indicators provisional under the [external backup design](external-backup-design.md).
