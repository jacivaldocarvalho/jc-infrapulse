# Retention and recovery policy — Sprint 07 E1

Status: **provisional policy for review**. The periods and objectives below are planning parameters, not implemented retention jobs, completed backups, tested restores, or recovery guarantees. This document authorizes no deletion or change to existing volumes. It applies to the local Compose architecture in the [architecture overview](../architecture.md), alongside the [reliability contract](reliability-contract.md).

## Inventory and current boundaries

| Data or state | Location and current behavior | Recovery significance |
| --- | --- | --- |
| Service registry and check results | PostgreSQL 17 in the `postgres_data` named volume. `services` includes monitored URLs and configuration; `check_results` includes timestamps, status, durations, and bounded error text. There is no automatic history cleanup or repository backup/restore procedure. Deleting a service cascades to its check history. | Primary application record. The worker selects due targets from the latest persisted result, so pruning history can change scheduling. The API accepts requested check windows up to 90 days, which does not itself guarantee that samples exist throughout a window. |
| Metrics and alerts | Prometheus TSDB in `prometheus_data`; configured retention is 15 days **or** 2 GB, whichever limit is reached first. Alert rules are versioned. | A seven-day API SLO window requires complete telemetry; size pressure or gaps can make it unevaluable. No TSDB backup or replay procedure exists. |
| Traces | Tempo WAL and blocks in `tempo_data`; compactor block retention is 72 hours and asynchronous. Collector queues are volatile. | Lost spans cannot be reconstructed from a PostgreSQL restore. There is no trace backup or recovery procedure. |
| Grafana local state | `grafana_data` holds local users and other state; dashboards and data-source provisioning are versioned. | Reprovisioning files does not restore every local user or setting. No state backup is configured. |
| Alertmanager local state | `alertmanager_data` holds local state such as silences; routing configuration is versioned and the receiver is local-only. | Silences and other local state may be lost. There is no external notification or state backup. |
| Runtime logs and probe state | JSON process logs have no centralized store. The optional functional probe keeps its cadence and counters in memory. | Restart or loss of local logs cannot be repaired by a database restore; neither source defines an expected-probe ledger. |

Compose's normal `down` retains named volumes; volume removal is a separate destructive action. Disposable tests use distinct project names and isolated storage. Neither behavior is a backup.

## Provisional parameters

| Parameter | Planning value | Boundary and review gate |
| --- | --- | --- |
| PostgreSQL check-result history | **120 days** of hot history proposed. Registry rows remain until explicit service deletion. | No purge is enabled. Measure row growth, disk and index size, query latency, and the effect on the 90-day API window before implementing a cutoff. Define behavior for a service whose only/latest result is older than the cutoff. |
| PostgreSQL backup retention | **35 days** of successful backup sets proposed, with at least daily capture and an encrypted copy outside the Compose host. | No backup schedule, destination, or deletion is active. Age is measured from a recoverable backup's capture time; a failed run never replaces the last known good set. Backup disposal must cover copies and keys under the approved data lifecycle. |
| PostgreSQL RPO | **24 hours**, provisional. | Time from the latest recoverable database state to the incident point; a daily schedule alone does not prove it. Monitor age and completion of the last recoverable set, and validate the bound in isolated restore drills. No point-in-time recovery (PITR) is configured. |
| PostgreSQL RTO | **4 hours**, provisional. | Time from incident declaration through isolated restore, integrity checks, migration compatibility, and return of the database-backed API and single worker to verified operation. It has not been measured. It excludes reconstruction of Prometheus, Tempo, Grafana local state, and Alertmanager silences. |
| Prometheus and Tempo | Keep the current 15-day/2-GB Prometheus limits and 72-hour Tempo block setting for now. | Measure **effective** retained time and disk use. A Prometheus size eviction before seven complete days invalidates the provisional API SLO window; Tempo compaction is not a hard disk limit. No telemetry RPO/RTO is assigned. |

The 120-day history target is a candidate, not a promise of continuous destination availability or a change to the provisional API SLOs. At the minimum ten-second check interval, one continuously checked service could generate about 8,640 results per day and 1,036,800 over 120 days before capacity, failures, or downtime are considered. Service count, actual cadence, row/index size, and backup size must be measured before sizing storage or scheduling deletion.

## Proposed backup and isolated restore workflow

1. A designated backup operator uses a least-privilege, separately managed credential to take a transactionally consistent PostgreSQL logical archive (proposed `pg_dump` custom format) from the intended database. Record the database and tool versions, capture time, migration revision, archive size, checksum, and completion outcome in a restricted manifest. A logical database dump does not include cluster-global roles; document and provision required roles separately. Check that the archive can be listed before publishing it as complete.
2. Encrypt and copy the archive and manifest to a restricted destination outside the Compose host. Keep credentials, encryption keys, backup bytes, and restore logs with sensitive data out of Git, CI artifacts, and public logs. Restrict access, rotate credentials and keys under an approved procedure, and monitor failed or overdue captures. Do not delete a previous valid set until a replacement is verified and retention rules allow it.
3. For a drill, create a unique Compose project with a **new** PostgreSQL volume and credentials, no shared production database network or application traffic. Restore with `pg_restore` into the empty isolated database. Verify archive checksum first, schema/migration compatibility, service and result counts, referential integrity, representative 90-day API queries, `/ready`, and single-worker startup. Measure the actual recoverable point and end-to-end elapsed time against the provisional RPO/RTO. Test a missing or corrupted archive and a failed restore as negative cases; neither may be reported as recovered.
4. Keep the original volume untouched. Production cutover, overwrite, cleanup, or restoration of deleted records requires a separate reviewed runbook and explicit authorization. A restore can reintroduce service URLs or check results deleted after the backup; reconcile such records before any live cutover. Recheck SSRF and access boundaries before allowing the worker to resume.

This proposed logical-dump path restores a captured state only. It does **not** support PITR or guarantee the 24-hour RPO. A tighter recovery point would require a separately reviewed physical base-backup and continuous WAL-archive design, including retention and a tested replay chain. [PostgreSQL 17 describes logical dumps](https://www.postgresql.org/docs/17/app-pgdump.html) and [continuous archiving/PITR](https://www.postgresql.org/docs/17/continuous-archiving.html) as distinct recovery mechanisms.

## Owners, dependencies, and acceptance gates

Owner assignments are pending; roles below name responsibilities, not current people or an operational rotation.

| Role to assign | Responsibility |
| --- | --- |
| Service/data owner | Approve history and backup retention, deletion behavior, acceptable data loss, and the meaning of the 90-day API query window. |
| Backup operator | Own schedule, archive verification, restricted off-host storage, age monitoring, and runbook execution. |
| Recovery reviewer | Witness isolated restores, verify data and service behavior, record RPO/RTO measurements and failures. |
| Security owner | Approve access, encryption, key custody, secret handling, backup disposal, and treatment of deleted records in retained archives. |

Dependencies before enabling a backup or retention job: an approved off-host destination and key custody; version-compatible PostgreSQL client/server tooling; isolated test credentials and network; disk/row-growth estimates; clear ownership and failure escalation; and restore evidence. The only authorized E1 outcome is this policy for review. Subsequent increments must demonstrate a complete, restorable backup and an isolated drill before claiming any RPO/RTO. History pruning also needs a reviewed scheduler-state design and tests for restarts, interval changes, saturation, concurrent service deletion, and rollback. A partial or failed restore is a failure, not evidence of recovery.

The [operational reliability contract](reliability-contract.md) still has provisional API targets, no representative baseline, and unevaluable functional availability, check timeliness, and persistence SLIs. CI image inventory remains **COVERAGE_PARTIAL**; backup planning does not expand it. This policy creates no production availability guarantee.
