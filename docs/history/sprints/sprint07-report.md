# Sprint 07 — reliability and recovery report

Recorded on 2026-11-28. Sprint range: `develop` at
`adf100f4c3c5b182916658b43e881196d81e2926` through Phase F at
`dd1089da60fc2dd32336f91bf8024ec566b15410`.

## Outcome

Sprint 07 defines a provisional operational reliability contract, adds
diagnostic metrics, alerts and dashboards, exercises synthetic PostgreSQL 17
backup and isolated restore paths, simulates check-result retention, and
consolidates essential runbooks. Local validation passed for the bounded
behaviors described below. This is not an operational compliance statement,
production-readiness claim, representative baseline, or SLO-attainment result.

Phase E is **partially closed**. Backup publication uses a simulated destination
and disposable keys; restore evidence is isolated and synthetic; retention does
not delete data. The provisional 24-hour RPO, 4-hour RTO, 35-day backup
retention, and 120-day check-result history remain planning parameters.
`external_backup_valid: false` and **COVERAGE_PARTIAL** remain mandatory.

## Delivered scope and commits

| Area | Commits and result |
| --- | --- |
| Reliability contract and Phase C | `883184b` contract; `dbce823` started-check metric; `80d4fe7` observed delay; `c5c1c87` durable scheduling deferral; `7483592` optional functional probe; `09ba162` Phase C closure and persistence-SLI deferral. API objectives remain provisional; functional availability, timeliness, and persistence remain unevaluable. |
| Phase D alerts and dashboards | `b211699` diagnostic alert classification; `e1c76d9` API SLI panels; `66ce1c0` functional-probe diagnosis; `35dbeba` worker diagnosis; `ad04e4b` joint closure evidence. Destination outcomes, platform faults, and missing telemetry remain distinct. |
| Phase E policy and backup | `43eb136` provisional policy; `a110dfd` local disposable capture; `c1a9830` encrypted simulated publication; `cfba0b4` read-only observer and retention preview; `df47bad` partial E2 closure. Local or simulated evidence never establishes external validity. |
| Phase E isolated recovery | `261b2d0` local restore; `93647a3` encrypted-object restore; `d8c9f91` functional validation and measurement; `8060fac` partial E3 closure. Recovery is synthetic and isolated, not full operational recovery. |
| Phase E retention and closure | `227236b` read-only 120-day classification simulation; `5ef526c` partial Phase E closure with E4.2 sizing evidence. A future B-tree `(checked_at, id)` is recommended, but no migration, purge, or VACUUM procedure exists. E4.3 is deferred; E4.4 and E5 are partial. |
| Phase F | `dd1089d` essential diagnosis, alert, scheduler, backup, isolated-restore, retention, recovery, and escalation runbooks. Ownership and external paging remain pending. |

Full commit identifiers remain available in Git; abbreviated identifiers above
are unique within this repository and map to the reviewed `develop..dd1089d`
range of 23 commits and 56 changed files.

## Closure validation

The final review inspected the complete diff, ADRs 0004–0007, operational
contracts, PromQL, dashboards, backup/restore boundaries, secrets and key
separation, permissions, checksums, signed receipt binding, cleanup, and
read-only retention behavior.

| Validation | Result |
| --- | --- |
| Backend regression | `209 passed, 17 skipped`; skipped cases retain their explicit integration markers. |
| Backend quality | Ruff passed for `app`, `tests`, and `alembic`; mypy passed 54 source files. |
| Disposable backup | 47 tests passed with synthetic data and PostgreSQL 17 where required. |
| Disposable restore | 18 tests passed. The final local drill observed 0.484 s capture age, 0.806 s synthetic loss, and 4.408 s to functional recovery. These values are fixture-specific and do not prove RPO or RTO. The known `TestClient` deprecation warning remains; no dependency change was justified. |
| Read-only retention | 4 tests passed with PostgreSQL 17; no deletion was performed. |
| Prometheus and Grafana | Prometheus configuration and 22 alerts passed; rule scenarios passed; API, Worker, Reliability, and Backup Diagnostics dashboard queries passed against disposable Grafana/Prometheus. Six integration cases covered normal operation, collector outage and recovery, missing probe telemetry, observed transport/HTTP failures, and worker shutdown. Cleanup completed without changing pre-existing containers. |
| Documentation and Git | Relative links, referenced commands, alert names, shell syntax, and `git diff --check` passed before closure. |

An intentionally broader Ruff invocation over every historical `scripts/` file
reported 34 existing style findings, including long lines and import ordering.
It is not the configured backend lint scope and was not silently counted as a
pass. Ten unrelated historical script-test modules also require `jsonschema`
outside the backend development environment; the Sprint 07 targeted operational
suites passed. No dependency was added to mask either limitation.

## Security and operational boundaries

- Synthetic and disposable resources only were used. No production data,
  credentials, keys, destination, backup, restore, purge, migration, or index
  was created by closure validation.
- Captures require restricted ownership and permissions; manifests and archives
  are checksum-bound. Simulated encrypted publication separates recipient and
  signer keys, pins full fingerprints, and binds a signed receipt to the object,
  capture manifest, and checksums. Plaintext cleanup and orphan blocking remain
  fail-closed. These controls do not make the simulated destination external.
- Alertmanager remains local-only. Owners, paging, approved off-host storage,
  operational key custody and rotation, backup scheduling, PITR, cutover,
  telemetry recovery, and production restoration are not implemented.
- The API objectives of 99.5% without 5xx and 95% at or below one second over
  seven days require at least 1,000 eligible requests and complete telemetry.
  There is no representative baseline or attainment claim. Missing or
  insufficient data cannot be reported as success.

## Future work

Before any operational claim, approve owners and escalation routes; deploy and
independently verify encrypted off-host backups; validate key custody, rotation,
and restore from that failure domain; measure representative RPO/RTO; decide on
PITR; design and test scheduler-safe batched retention and a reviewed B-tree
migration; measure effective telemetry retention; collect a representative SLO
baseline; and implement restart-safe denominators before reconsidering the
deferred SLIs. Integration through review, merge, push, deployment, and
post-merge CI is outside this closure.

**Sprint status:** closed locally with Phase E partial, provisional objectives,
`external_backup_valid: false`, and **COVERAGE_PARTIAL**.
