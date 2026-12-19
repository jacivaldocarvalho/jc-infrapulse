# Essential operations runbooks — Sprint 07 Phase F

Status: **local procedures with partial coverage**. These runbooks consolidate
existing diagnostics and disposable drills. They do not establish production
on-call coverage, external notification, an externally valid backup, or a
production recovery procedure. Read the [reliability contract](reliability-contract.md),
[observability guide](observability.md), [scheduler and monitoring guide](monitoring.md),
and [retention and recovery policy](retention-and-recovery.md) before changing
runtime or data.

## Common incident procedure

1. Record the UTC start time, affected component, alert name, and whether a
   planned local operation is in progress. Do not copy secrets, target URLs,
   response bodies, database credentials, or private backup paths into evidence.
2. Preserve current evidence before restarting anything:

   ```bash
   docker compose --env-file backend/.env config --quiet
   docker compose --env-file backend/.env ps
   docker compose --env-file backend/.env logs --since 30m api worker prometheus alertmanager otel-collector
   curl --fail --silent --show-error http://127.0.0.1:8000/health
   curl --fail --silent --show-error http://127.0.0.1:8000/ready
   ```

3. Use the [Reliability dashboard](../../observability/grafana/dashboards/reliability.json)
   for classification, the [API dashboard](../../observability/grafana/dashboards/api.json)
   for request behavior, the [Worker dashboard](../../observability/grafana/dashboards/worker.json)
   for scheduler diagnosis, and the [Backup Diagnostics dashboard](../../observability/grafana/dashboards/backup.json)
   for backup evidence. Validate configuration after a reviewed change:

   ```bash
   python3 scripts/validate-observability.py
   ```

4. Classify the incident before recovery action:

   - destination failure: completed checks report `DOWN`, timeout, DNS, TLS,
     connection, or HTTP outcomes while worker telemetry and persistence remain
     healthy;
   - platform failure: API readiness fails, the event loop or scheduler stalls,
     or internal scheduler error counters increase;
   - telemetry failure: scrape is failed or absent, leaving the component state
     unknown. An absent scrape is not evidence that the API, worker, or target
     failed.

Recovery requires the originating signal to be healthy again, the relevant
alert to be inactive, and the functional check for that component to pass.
Critical alerts require immediate handoff to the service operator when they
fire. Warnings require handoff when they persist, repeat, or coincide with user
impact. Owner assignments and an external paging route remain pending; the
Alertmanager receiver is local-only.

## Alerts and diagnostic triage

| Alert family | Procedure | Recovery criteria | Escalation and limits |
| --- | --- | --- | --- |
| `InfraPulseAPIDown`, `InfraPulseAPINoData`, `InfraPulseEventLoopStalled` | Check Compose state, API logs, exporter scrape, `/health`, then `/ready`. Inspect PostgreSQL readiness before restarting the API. | Exporter samples resume, event-loop timestamp advances, `/ready` returns `200`, and the alert clears. | Escalate critical alerts immediately. `up=1` alone does not prove readiness. |
| `InfraPulseAPIHighErrorRate`, `InfraPulseAPIHighLatency` | Confirm at least 100 requests in five minutes, route mix, 5xx ratio, p95, database readiness, and telemetry completeness. | The short-window warning clears with sufficient traffic and `/ready` remains healthy. | These are diagnostic thresholds, not the provisional seven-day SLO decision. Low or absent traffic is unknown. |
| `InfraPulseWorkerDown`, `InfraPulseWorkerNoData`, `InfraPulseSchedulerStalled`, `InfraPulseSchedulerErrors`, `InfraPulseWorkerSaturated` | Follow the scheduler runbook below. Keep internal errors, capacity pressure, scrape loss, and destination outcomes separate. | Scrape resumes, event-loop and healthy-cycle timestamps advance, error counters stop increasing, and capacity returns below sustained saturation. | Escalate critical alerts immediately. Do not add a second worker; only one instance is supported. |
| `InfraPulseNoRecentPersistedUP` | Confirm active-service count, recent completed outcomes, persistence errors, discards, and destination status distribution. | A confirmed persisted `UP` is observed or the cause is classified without fabricating success. | This warning does not assign fault to destination or platform. Zero active services is not a failure. |
| `InfraPulseBackup*` | Follow the backup runbook below and distinguish disabled monitoring, absent telemetry, failed scan, missing evidence, unavailable object, invalid evidence, and no valid external backup. | Observer scrape and scan recover and evidence classification is accurate. External recovery requires separate qualifying evidence. | Never clear `NoValidExternal` by treating local or simulated evidence as external. Preserve the last valid set pending review. |

## Scheduler and worker recovery

1. Confirm there is exactly one worker and collect its health and recent logs:

   ```bash
   docker compose --env-file backend/.env ps worker db
   docker compose --env-file backend/.env exec worker python -m app.worker healthcheck
   docker compose --env-file backend/.env logs --since 30m worker db
   ```

2. In the Worker dashboard, check scrape state, event-loop and scheduler-cycle
   ages, in-flight work, capacity, saturation, error stage, started checks,
   confirmed persistence, deletion discards, and observed start delay.
3. If PostgreSQL is ready and evidence has been captured, restart only the
   single worker when its process or scheduler is stalled:

   ```bash
   docker compose --env-file backend/.env restart worker
   ```

4. Confirm one worker is running, healthcheck succeeds, cycle timestamps
   advance, internal errors stop, and new completed outcomes are persisted.

A destination `DOWN` is not worker failure. Saturation can delay checks without
an internal error. Process counters reset on restart; missed opportunities are
not replayed, and current telemetry cannot evaluate the timeliness or
persistence SLIs. Escalate repeated selection or persistence failures to the
service/data owner; escalate capacity pressure only after confirming sustained
demand and destination latency.

## Backup evidence

The repository has a disposable local capture, encrypted simulated publication,
and read-only observer. It has no schedule, off-host destination, approved key
custody, or externally valid set. Run the existing synthetic validation only in
an isolated environment:

```bash
INFRAPULSE_RUN_BACKUP_INTEGRATION=1 python3 -m unittest discover -s scripts -p 'test_backup_*.py' -q
```

For diagnosis, confirm observer enablement, scrape state, scan state, clock,
local and simulated timestamps, object availability, and receipt validity. A
local capture is complete only when its atomic directory, manifest, SHA-256,
tool versions, Alembic revision, and `pg_restore --list` check agree. A simulated
publication additionally requires trusted fingerprints and an object-bound
signed receipt. Neither criterion changes `external_backup_valid: false`.

Escalate missing or invalid evidence to the backup operator, signature or key
issues to the security owner, and an unavailable source database to the
service/data owner. Do not replace the previous valid evidence, remove an
orphan, or classify a simulation as an external backup during incident triage.

## Isolated restoration

Restoration is approved only for PostgreSQL 17 disposable databases with
synthetic roles and data. Preserve the capture and source, use a new empty
database, and run the existing joint drill:

```bash
INFRAPULSE_RUN_BACKUP_INTEGRATION=1 backend/.venv/bin/python -m unittest discover -s scripts -p 'test_restore_*.py' -v
```

Isolated functional recovery requires verified input bytes, PostgreSQL/tool
compatibility, Alembic revision `0002`, transactional `pg_restore`, expected
row counts, referential integrity, the pre-capture marker, absence of the
post-capture marker, representative API queries, and `/ready`. Any failed check
means recovery was not established. Plaintext scratch data belongs in private
tmpfs; a detected orphan blocks another attempt pending ownership review.

Escalate checksum, receipt, fingerprint, decryption, privilege, rollback, or
cleanup failures to the recovery reviewer and security owner. This procedure
does not rebuild infrastructure, start and validate the worker, perform cutover,
or prove the provisional 24-hour RPO or 4-hour RTO. It keeps
`external_backup_valid: false`.

## Check-result retention

The 120-day history policy is provisional. E4.1 only simulates classification
in a `REPEATABLE READ, READ ONLY` snapshot and protects the latest result per
service. Validate it with disposable PostgreSQL 17 data:

```bash
INFRAPULSE_RUN_BACKUP_INTEGRATION=1 backend/.venv/bin/python -m unittest discover -s scripts -p 'test_check_result_retention.py' -v
```

Success means counts reconcile, the UTC cutoff is stable, anchors are protected,
fingerprints are unchanged, and output retains `simulation_only: true`,
`deletion_performed: false`, and `retention_compliance_evaluated: false`.
Logical-byte estimates are not recoverable disk estimates. E4.2 recommends a
future B-tree `(checked_at, id)` only for reviewed purge experiments; no migration
exists. E4.3 is deferred, so no history removal, VACUUM recovery criterion, or
operational retention compliance exists. Escalate growth, query latency, clock
anomalies, or reconciliation failures to the service/data owner before any
design change.

## Phase F acceptance and remaining limits

The runbooks are accepted when their links and command syntax validate and each
procedure preserves the diagnostic boundaries above. They do not close the
remaining operational gaps: owners and paging are unassigned, notification is
local-only, the API objectives lack a representative baseline, several SLIs
remain unevaluable, backup and recovery are not operationally valid, retention
does not remove data, and image evidence remains **COVERAGE_PARTIAL**.

## Dashboard and telemetry triage

1. Run `make status` and `make smoke` from the repository root. Use
   `make logs SERVICES="api worker frontend"` to correlate proxy, API, and
   worker symptoms. Preserve the environment file and named volumes.
2. For a stale inventory, confirm the overview response in the browser network
   panel and retry. The dashboard retains the last successful snapshot. A
   filtered total and the global inventory count different sets of services.
3. For incident HTTP 422, inspect the response detail. If the window exceeds
   100,000 checks, narrow the period. Missing samples can indicate a pause or
   a platform issue. Check worker and persistence logs before attributing the
   gap to a target outage.
4. Run `make observability` for local telemetry diagnostics. For restart and
   trace recovery evidence, use the disposable validator described in the
   [observability guide](observability.md#reproducible-validation).
