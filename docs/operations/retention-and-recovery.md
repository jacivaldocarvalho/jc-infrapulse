# Retention and recovery policy — Sprint 07 E1

Status: **Phase E partially closed; provisional policy for review**. The periods and objectives below are planning parameters, not implemented retention jobs, externally valid backups, operational recovery tests, or recovery guarantees. E3 has only a disposable isolated restore drill, and E4 has only a read-only simulation and disposable sizing evidence. This document authorizes no deletion or change to existing volumes. It applies to the local Compose architecture in the [architecture overview](../architecture.md), alongside the [reliability contract](reliability-contract.md).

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

### E2.1 local capture boundary

`scripts/backup_postgres.py` implements a deliberately local capture primitive for
disposable environments. It requires an explicitly selected, operator-owned `0700`
directory and an owned `0600` libpq password file. It runs `pg_dump -Fc` with a
timeout and a nonblocking per-directory lock, then requires `pg_restore --list` to
succeed. A SHA-256 digest, archive size, UTC start/end times, database name,
PostgreSQL server version, `pg_dump`/`pg_restore`/`psql` versions, Alembic revision,
and `local_capture_only` status are written to a `0600` manifest. The revision and
server version are checked before and after the dump; a change fails the capture.
A complete set is published by renaming its private staging directory on the same
filesystem;
failed or interrupted captures leave earlier published sets intact. A failed
parent-directory `fsync` after rename removes the newly published set and reports
failure; a host crash at that instant can still leave an orphaned local set, which
must not be interpreted as a valid external backup. A later run does not delete
pre-existing orphan directories; an operator must verify ownership before any
cleanup. The CLI suppresses subprocess output to avoid leaking database details
or credentials.

The resulting archive and manifest are **unencrypted local sensitive data**.
The manifest explicitly sets `external_backup_valid` to `false`. E2.1 has no
external copy, approved key custody, schedule, retention deletion, recovery
monitoring, or restore validation. A successful `pg_restore --list` is an archive
format check, not a full corruption check or proof of recovery. Run this primitive
only with disposable data and storage until encryption, external verification,
ownership, and isolated restore gates are implemented. The provisional 24-hour
RPO, 4-hour RTO, and 35-day backup retention remain unvalidated; no PITR exists.

The CLI requires `--disposable-test-data` and a database named `test` or ending
in `_test`. This is a guard against accidental use on the normal application
database, not proof that the selected data is disposable. The operator must
verify isolation before invoking it.

Example for an isolated test database only: create a private capture directory
and libpq passfile outside the repository, then invoke the script with
`--directory`, `--passfile`, `--database`, `--host`, `--user`, and
`--disposable-test-data`. The tool never reads `backend/.env`, creates a schedule,
or mounts `postgres_data`.

The E1 database/tool version and migration-revision fields are now present, but
the local capture still lacks encryption, off-host verification, and a tested
restore. No `pg_restore --list` outcome establishes recoverability.

### E2.2 encrypted publication simulation

`scripts/backup_external.py` adds a **simulation only** for disposable E2.1
captures. The publisher validates the local manifest and archive SHA-256, bundles
both files, and encrypts the bundle with GPG to a pinned, full recipient
fingerprint. Its GPG home contains only the recipient public key. A private
key in that home is rejected. The recipient and signer private keys must be in
different GPG homes, and the receipt checker uses a public-only signer home.
A private `0700` destination directory stands in for an external store; it receives only
ciphertext and minimal object metadata, never the plaintext archive or manifest.
The published object remains pending until a separate verifier reads it back.

The verifier has the recipient private key in a separate GPG home. It checks the
remote ciphertext SHA-256, decrypts, verifies the manifest SHA-256 and archive
SHA-256/size, and signs a receipt with a separately pinned signing key. A third
GPG home containing only the trusted signer public key verifies the detached
signature and its binding to object ID, capture ID, key fingerprints, manifest
hash, and ciphertext hash. The receipt records
`simulated_destination_verified: true` and **`external_backup_valid: false`**.
The original E2.1 manifest remains unchanged with `external_backup_valid: false`.
Only a correctly signed, bound receipt counts as simulated verification evidence.

Publication and verification use a nonblocking destination lock. A failure does
not delete a previously signed set. Staging created by a failed run is removed;
pre-existing pending directories or published objects without a receipt are left
for ownership review. They are not valid backups and are not automatically
purged. A crash between object rename and directory sync can leave such an
orphan. No scheduler, real network destination, external authentication, key
custody, rotation, retention deletion, or independent host failure domain is
implemented. GPG signing and decryption use disposable test keys only.
The simulation buffers ciphertext and decrypted bundle content in memory and is
not sized or approved for production backup volumes.

This simulation does not satisfy E1's off-host copy requirement and provides no
recoverability proof. In particular, a signed receipt is not an isolated
`pg_restore` drill. The provisional 35-day retention, 24-hour RPO, 4-hour RTO,
and lack of PITR remain unchanged. The reliability contract retains its
provisional API SLOs, unevaluable SLIs, missing baseline, and COVERAGE_PARTIAL.

### E2.3 read-only monitoring and retention preview

`scripts/backup_monitor.py` exposes an internal diagnostic `/metrics` endpoint.
The Compose observer runs **disabled by default**, with no evidence volume,
credentials, or external destination. `infrapulse_backup_monitor_enabled = 0`
means the operation is not configured; it never means that a backup succeeded.
When explicitly enabled with a private evidence root, the observer classifies
local E2.1 captures and signed E2.2 simulation receipts separately. External
backup validity and tested restore remain zero because neither has a qualifying
implementation. Simulated receipts cannot set external validity. The observer
does not decrypt, write to evidence, run a backup, restore, or delete data.

The metrics include the last qualifying timestamp and last duration by the
bounded stages `local`, `simulated`, `external`, and `restore`; a separate
`duration_known` gauge prevents an unknown duration from appearing as a measured
zero. Local duration is derived from the E2.1 manifest. Other stages currently
have no duration evidence. Evidence-missing, object-unavailable, invalid-evidence,
scan-failed, disabled, and scrape-absent states are distinct. Evidence failures
are observations of invalid artifacts, **not** a complete count of failed backup
attempts: E2.1/E2.2 do not maintain a durable attempt ledger. No object IDs,
fingerprints, paths, URLs, or unbounded error text are metric labels.
An available simulated receipt without a configured trusted signer is a scan
configuration failure, not proof that the receipt is invalid or verified.
The observer rejects non-finite or non-positive wall-clock time, exports a
finite zero scan timestamp and an invalid-clock diagnostic, and fails the scan
closed. Future artifact timestamps are rejected; no such artifact can establish
external validity.

Prometheus alerts on observer scrape failure or absence separately from evidence
problems. The no-valid-external alert requires enabled monitoring and a healthy
scan. Provisional external capture-age warnings begin after 18 hours and become
critical after 24 hours, but require an actual verified external set. A 35-day
alert marks an overdue last valid set for review; it does not authorize deletion.
The [Backup Diagnostics dashboard](../../observability/grafana/dashboards/backup.json)
shows the four states, monitoring status, evidence problems, external age, local
duration, and retention preview. No panel claims an RPO/RTO or successful restore.

The `retention_plan()` helper and the
`--hypothetical-retention-inventory` JSON preview calculate **hypothetical**
candidates older than 35 days and protect the newest valid set even when it is
overdue. The input must explicitly mark each synthetic entry
`hypothetical_external_valid: true`; IDs must be unique and timestamps cannot be
in the future. The output states `simulation_only: true` and
`deletion_performed: false`. No file is deleted or mutated. Until a verified
external inventory exists,
`infrapulse_backup_retention_plan_available = 0`; candidate count zero must not
be read as retention compliance. Actual 35-day disposal, orphan handling, key
custody, and the behavior of a last valid set beyond 35 days require owner review.
The separate 120-day PostgreSQL history proposal is unchanged.

### E2 partial closure: E2.1–E2.4

E2 is **partially closed for disposable, local and simulated evidence only**.
The versioned increments are E2.1 `a110dfd` ([local PostgreSQL capture](../../scripts/backup_postgres.py)),
E2.2 `c1a9830` ([encrypted simulated publication](../../scripts/backup_external.py)),
and E2.3 `cfba0b4` ([read-only diagnostics and retention preview](../../scripts/backup_monitor.py)).
E2.4 was a read-only joint validation and has no commit.

| Joint validation evidence from E2.4 | Observed result |
| --- | --- |
| Synthetic end-to-end flow | A disposable PostgreSQL 17.11 instance on Docker tmpfs with Alembic revision `0002` produced a `pg_dump -Fc` capture. SHA-256 matched the manifest; GPG encrypted publication to a private simulated directory was read back, decrypted, checked, and given a signed, object-bound receipt. The read-only observer reported local and simulated timestamps, while external and restore timestamps stayed zero. |
| Retention preview and isolation | A hypothetical inventory marked an older set as a candidate and protected the newest set even though both exceeded 35 days. The observer and preview left evidence files unchanged. Capture and object directories were `0700`; sensitive files were `0600`. The Compose observer had no published port and joined only the telemetry network, with no database volume, destination, or credentials mounted. |
| Negative cases and cardinality | The E2 regression suite covered concurrency, interruption, I/O and checksum failures, wrong keys, forged or mismatched receipts, unavailable objects, invalid clocks, and missing telemetry. The observer exported only the four enumerated stage labels; IDs, fingerprints, and paths were absent from metrics. Simulated verification never set external validity. |
| Repeatable checks | `INFRAPULSE_RUN_BACKUP_INTEGRATION=1 python3 -m unittest discover -s scripts -p 'test_backup_*.py' -q` passed 47 tests, including disposable PostgreSQL. Ruff, mypy, and Git diff checks passed. `python3 scripts/validate-observability.py` validated Prometheus configuration, 22 alert rules, promtool scenarios including the 18-hour, 24-hour, and 35-day boundaries, the backup scrape, Grafana provisioning and panel queries, and telemetry-outage regressions. Disposable Compose resources were removed without changing pre-existing containers. |

These results are reproducible test evidence, not retained backup artifacts or
recovery proof. The E2.1 manifest and E2.2 signed receipt both retain
`external_backup_valid: false`. No off-host failure domain, production key
custody or rotation, backup schedule, attempt ledger, actual 35-day deletion,
tested restore, or PITR exists. The observer is disabled by default and cannot
certify external validity. A `pg_restore --list` result checks archive structure;
it does not demonstrate a usable restored database. The 35-day backup and
120-day history periods, 24-hour RPO, and 4-hour RTO remain provisional. The
API SLO targets remain provisional without a representative baseline; functional
availability, check timeliness, and persistence SLIs remain unevaluable, and
CI image inventory remains **COVERAGE_PARTIAL**.

Future external validation requires an approved off-host destination and failure
domain, assigned data/backup/security owners, least-privilege destination access,
approved encryption key custody and rotation, and a documented schedule and
capacity plan. A candidate set must be copied and independently read back;
verification must bind the destination object, ciphertext checksum, manifest,
archive checksum, and trusted signer to an immutable receipt. Failed, missing,
expired, or orphaned objects must not replace the last verified set or claim
external validity. Monitoring must distinguish disabled operation, absent
telemetry, failed attempts, and a verified external set; retention handling must
preserve the last valid set and receive separate review before any deletion.
Only evidence from that real destination may support a future change to the
external-validity classification.

E3 may begin **only as an isolated restore drill** after its scope, owners,
disposable credentials, and evidence-handling plan are reviewed. It must use a
new Compose project and PostgreSQL volume with no route to the existing database
or application traffic; the original volumes and captured sets stay untouched.
The drill should verify checksums, restore into an empty database, check schema
and Alembic compatibility, row counts and referential integrity, exercise API
readiness and one worker, test corrupt/missing archives and failed restores, and
record measured recovery point and elapsed time. A successful isolated drill
would establish evidence only for its tested capture and environment; it would
not make the simulated destination externally valid or establish the provisional
RPO/RTO. Production cutover or cleanup remains a separate reviewed decision.

### E3.1 disposable local-capture restore

`scripts/restore_postgres.py` restores only an E2.1 local capture into an empty
PostgreSQL 17 test database on loopback. The caller must explicitly confirm
disposable data, provide distinct `_test` database and role names, an owned `0600`
libpq passfile, and the random `infrapulse-e31-` cluster name configured on the
disposable destination. These checks reduce accidental use against existing
data; the operator must still verify Docker tmpfs, network and volume isolation.
The source capture remains read-only. No production credential, Compose volume,
or destination is configured by this increment.

Before writing, the executor checks capture ownership and permissions, manifest
scope and `external_backup_valid: false`, archive size and SHA-256, PostgreSQL 17
server and tool versions, expected Alembic revision `0002`, a distinct
non-superuser/non-login restore role, and an empty target database. The test
fixture creates that role explicitly. Restoration uses `pg_restore --no-owner
--no-acl --exit-on-error --single-transaction --role` against the new database.
The command reads only a private `0600` temporary copy whose byte count and
SHA-256 match the E2.1 manifest. The copy is checked again and removed after
the command, including on failure; the source archive and manifest are checked
for changes afterward. It rechecks the restored Alembic revision. A
successful result reports isolated completion and elapsed restore-command time,
while retaining `external_backup_valid: false`.

The disposable integration test builds the source schema with the repository's
Alembic migrations, inserts synthetic service and check-result rows, captures
with E2.1, and restores into a second PostgreSQL 17 container on tmpfs. It checks
service/result counts and their foreign key, confirms the source archive and
source row remain unchanged, rejects a nonempty target, and tests a missing
schema privilege. A synthetic event-trigger failure after DDL confirms the
single transaction rolls back created tables. Unit tests reject corrupted
archives, incompatible versions or revision, and destinations outside the test
boundary. Unit tests also confirm that `pg_restore` receives the verified copy
and rejects a source changed between initial validation and copying. Temporary
capture files and both containers are removed by the test
fixture. Run with `INFRAPULSE_RUN_BACKUP_INTEGRATION=1 python3 -m unittest
discover -s scripts -p 'test_restore_postgres*.py' -v`.

This is a structural, synthetic restore test, not a verified external backup or
production recovery procedure. It does not restore the E2.2 encrypted object,
validate API queries or `/ready`, measure incident-to-service recovery time or
synthetic data loss, or provision real global roles and ACLs. The local capture
still has `external_backup_valid: false`; the E1 24-hour RPO, 4-hour RTO, and
35-day retention remain provisional and unproven. E3.2 addresses only the
encrypted simulation path described below.

### E3.2 disposable encrypted-simulation restore

`scripts/restore_encrypted.py` accepts only a signed E2.2 simulation object and
calls the E3.1 isolated restore. It first copies the four restricted object
files into a private temporary snapshot and checks each copy against its source;
signature validation and decryption use that fixed snapshot. It pins a full
recipient fingerprint to a private key in a restricted GPG home, verifies the
receipt using a separate public-only trusted signer home, and checks the
receipt's object, capture, ciphertext, manifest, archive, and fingerprint
bindings before decryption. The
recipient and signer homes must be different. A forged or altered receipt,
wrong private key, or corrupted ciphertext cannot reach `pg_restore`.

The disposable integration drill places the temporary directory inside an
owned `0700` scratch directory on `/dev/shm` (tmpfs); E3.1's verified archive
copy uses the same scratch area. A pre-existing E3.1/E3.2 temporary directory
there blocks a new attempt and is preserved for operator review, never
automatically deleted. GPG decrypts into a private temporary directory. The
ciphertext has a size ceiling, the decrypted TAR is capped at 64 MiB, and the
GPG child has a 256 MiB
address-space limit. Python streams archive bytes and rejects a third TAR
member; it accepts exactly the two regular entries `database.dump` and
`manifest.json`, with no path-based extraction. The manifest is capped at 64 KiB.
Hashes and byte counts of the extracted files must match the signed receipt and
manifest. E3.1 then makes its own verified private snapshot for `pg_restore`.
Plaintext temporary files are removed on normal success and error paths, while
the signed object and E2.1 source remain unchanged. The size limits restrict
this to disposable test data; E2.2 publication and verification still buffer
content in memory and are not approved for production-sized captures. An abrupt
process or host failure can leave a plaintext temporary orphan. Keep the scratch
directory private, quarantine or remove such files only after ownership review,
and do not resume the drill until it is clear. The default temporary location
outside the explicit tmpfs drill is not guaranteed to be memory-backed.

Tests cover actual disposable GPG keys, wrong keys, forged receipts, corrupted
ciphertext, unsafe or oversized TAR members, plaintext cleanup after failure,
and a PostgreSQL 17 tmpfs restore with an induced transactional rollback.
Successful checks compare service/result counts and referential integrity in a
new test database. The receipt, manifest, and E3.2 result all retain
`external_backup_valid: false`; a signed simulation receipt is not an off-host
backup or recovery guarantee. API readiness and query checks, synthetic data-loss
and incident-to-service timing, real key custody, and external validation remain
outside E3.2. The E1 parameters and **COVERAGE_PARTIAL** are unchanged.

### E3.3 disposable functional validation

`scripts/validate_restore.py` runs only after an E3.1/E3.2 isolated restore has
reported success. It rejects non-disposable database names, non-loopback hosts,
an incompatible Alembic revision, and any result that claims external validity.
It checks the PostgreSQL 17 cluster and Alembic revision again, exact service and
check counts, referential integrity, the check-result foreign key, and a
synthetic result marker. It then starts the real FastAPI application against the
disposable restored database and checks service listing, service detail, check
history, and `/ready`. Failure of any check prevents a functional recovery
success result.

The drill inserts one result marker before capture and a different marker after
capture in the synthetic source. The restored target must contain the first
marker and exclude the second. The incident timestamp is recorded after the
second marker. The validator reports capture age at that incident, the time
between the recoverable marker and incident as *synthetic observed loss*, and
incident-to-functional-validation elapsed time on a monotonic clock. The age
and loss timestamps use UTC clocks across the synthetic host and database;
clock skew would invalidate their interpretation. These measurements describe
this small, local, already provisioned drill. They do not prove the provisional
24-hour RPO or 4-hour RTO: there is no off-host backup, PITR, infrastructure
rebuild, operator response, worker startup, or production cutover. The result
retains `external_backup_valid: false` and `rpo_rto_proven: false`.

The PostgreSQL 17 disposable integration test verifies a passing API and
database state, then rejects a wrong expected count and an unexpectedly present
post-capture marker. The test does not claim externally recoverable data or
full service recovery. The installed FastAPI test client emits a deprecation
warning about its httpx adapter, but the local test completes; this drill does
not require a dependency change. **COVERAGE_PARTIAL** remains in force.

### E3 partial closure: E3.1–E3.4 isolated validation complete

E3 is **partially closed for disposable, isolated functional recovery evidence**.
The versioned increments are E3.1 `261b2d0` ([local restore](../../scripts/restore_postgres.py)),
E3.2 `93647a3` ([encrypted simulation restore](../../scripts/restore_encrypted.py)),
and E3.3 `d8c9f91` ([functional validation](../../scripts/validate_restore.py)).
E3.4 was the read-only joint validation of E3.1–E3.3. It introduced no versioned
change and therefore has no implementation commit; its evidence is the
repeatable test record below. This classification supersedes the earlier text
that incorrectly described E3.4 as pending.

| Joint validation evidence | Observed result |
| --- | --- |
| Local and encrypted paths | A synthetic E2.1 `pg_dump -Fc` capture restored into a fresh PostgreSQL 17 database. A signed E2.2 object was independently checked, decrypted, and restored into a second fresh database through E3.1. The capture and signed object hashes stayed unchanged; both results retained `external_backup_valid: false`. |
| Database and functional checks | Alembic revision `0002`, one service, one captured check, the check-result foreign key, and zero dangling results were confirmed. The real FastAPI app queried service listing, service detail, check history, and `/ready` against the isolated target. The pre-capture marker was present and the post-capture marker absent. |
| Negative cases and cleanup | E3 tests rejected corrupt captures and ciphertext, incompatible versions, wrong keys, forged receipts, unsafe TAR entries, nonempty targets, wrong counts, a post-capture marker in the target, and a failed `/ready`. Induced restore failures rolled back transactionally. The source remained intact, and disposable containers and `/dev/shm` scratch directories were removed. |
| Repeatable checks | `INFRAPULSE_RUN_BACKUP_INTEGRATION=1 backend/.venv/bin/python -m unittest discover -s scripts -p 'test_restore_*.py' -v` passed 18 tests, including PostgreSQL 17. The E2 suite passed 47 tests; targeted API regressions passed 59. Ruff, mypy, and Git diff checks passed. |

In the final joint drill, capture age at the synthetic incident was **0.498 s**,
the interval from the latest captured marker to the incident was **0.789 s**,
and incident-to-functional-validation time was **4.538 s**. The first two use
UTC timestamps from the synthetic database and host; clock skew would invalidate
their interpretation. The elapsed recovery measurement uses a monotonic host
clock. The drill had already provisioned the environment before its synthetic
incident and used tiny local data, so these values are observations for this
run, not an operational RPO/RTO demonstration or a representative baseline.

**Isolated functional recovery** means the captured database was restored into
new disposable databases and passed the stated data and API checks. **Complete
operational recovery** would also require an independently verified off-host
backup, approved key custody and roles, infrastructure reconstruction, a single
worker startup and behavior check, incident response and cutover, and a measured
end-to-end service return. None of those operational gates was completed by
E3.1–E3.4. Production cutover, restoration of deleted records, or cleanup of
existing volumes is not authorized by this drill.

The E1 24-hour RPO, 4-hour RTO, 35-day backup retention, and 120-day history
period remain provisional. No PITR, externally valid backup, or production
recovery claim follows from these tests. The E2.1 manifest and E2.2 receipt
remain `external_backup_valid: false`; E3.3 also reports
`rpo_rto_proven: false`. The API objectives remain provisional without a
representative baseline, the deferred SLIs remain unevaluable, and
**COVERAGE_PARTIAL** remains in force.

### E4.1 disposable check-result retention simulation

`scripts/check_result_retention.py` provides a deletion-free preview of the
provisional 120-day PostgreSQL check-result policy. It is restricted to a
loopback disposable test database and an owned `0600` libpq passfile. The tool
opens a PostgreSQL `REPEATABLE READ, READ ONLY` transaction, fixes its UTC
evaluation instant and snapshot, and treats only `checked_at < cutoff` as old;
a row exactly at the cutoff remains recent. It never runs a purge or migration.

Within the snapshot, results are ranked per service by `(checked_at DESC, id
DESC)`. The latest result is retained even when it is older than 120 days so a
worker restart does not reinterpret that service as having no history. The
preview reconciles total rows as retained plus candidates, old rows as
candidates plus protected old anchors, and retained rows as recent retained
plus protected old anchors. It also reports future-clock rows, service counts,
and logical byte estimates for visible retained and candidate rows. These are
snapshot-bound planning estimates, not physical disk-reclamation forecasts; the
output always states `simulation_only: true`,
`deletion_performed: false`, and `retention_compliance_evaluated: false`.

The PostgreSQL 17 disposable test covers an empty database, a database with no
candidates, the strict temporal boundary, equal timestamps resolved by UUID, a
service with only an old result, a future-clock row, repeated classification in
one snapshot, and a concurrent committed insert that remains invisible until a
later snapshot. It rejects an unprotected transaction, a future evaluation
clock, an insecure passfile, and a non-disposable destination. Content
fingerprints before and after successful and rejected simulations confirm that
the original rows remain unchanged. E4.1 does not add an index, schedule a job,
authorize deletion, or establish that 120-day retention is met. Query-plan and
scale analysis remain E4.2 work requiring separate review.

### E4.2 disposable query-plan and index comparison

E4.2 used PostgreSQL 17 on tmpfs with 10,000, 100,000, and 1,000,000
synthetic results spread uniformly over 180 days and up to 1,000 services. Each
query was warmed once and then measured three times with `EXPLAIN (ANALYZE,
BUFFERS, FORMAT JSON)`, parallel query disabled, `shared_buffers=256 MB`, and
`work_mem=64 MB`. These are warm-cache local measurements, not a production
baseline.

| Results | Current index: full preview / 1,000-row selection | Plus temporary B-tree `(checked_at, id)` | Plus temporary BRIN `(checked_at)` |
| ---: | ---: | ---: | ---: |
| 10,000 | 10.5 ms / 7.8 ms | 9.7 ms / 7.6 ms | 9.4 ms / 5.8 ms |
| 100,000 | 38.6 ms / 19.6 ms | 38.0 ms / 3.0 ms | 80.1 ms / 51.5 ms |
| 1,000,000 | 413.0 ms / 186.9 ms | 406.4 ms / 3.6 ms | 410.7 ms / 171.1 ms |

The full E4.1 preview retained its sequential scan, sort, and window aggregate
under all configurations. The current `(service_id, checked_at, id)` index
continued to serve scheduler and API queries; at one million rows their observed
medians were 5.9 ms for scheduler selection, 0.034 ms for history, 0.191 ms for
count, and 0.222 ms for metrics. The additional B-tree was 31.52 MB and reduced
the proposed 1,000-row retention selection by about 52 times. BRIN was 24 KiB
but provided little or inconsistent benefit for that ordered, per-service
selection. No measured median plan used temporary disk blocks.

Concurrent construction at one million rows took 404 ms and generated 28.46 MB
of WAL for B-tree; scheduler median latency changed from 14.9 to 16.8 ms and the
largest observation was 27.6 ms. BRIN took 330 ms and generated 16 KiB of WAL.
These short local samples show compatibility with concurrent reads, not an
operational latency guarantee. The source load generated 199.3 MB of WAL. Its
333,333 simulated candidates represented about 21.3 MB of logical row content;
proportional existing heap and index entries were about 43.8 MB. Projecting the
observed load-WAL ratio gives a roughly 66 MB capacity reference, but removal
WAL, dead space, VACUUM duration, and reusable disk were not measured.

Keep the current index. A future E4.3 may propose a B-tree on `(checked_at, id)`
only with a reviewed migration and measured purge workload. Do not adopt BRIN
for the measured selection. Begin any future experiment with 1,000-row batches,
explicit statement, lock, WAL, and dead-tuple limits, and separate VACUUM
observation. E4.2 creates no migration or index recommendation for immediate
application.

### E4.3 deferral, E4.4/E5 partial evidence, and Phase E closure

E4.3 is deferred. No purge executor, deletion schedule, migration, production
index, or VACUUM test exists. E4.4 is therefore partial: it can consolidate the
E4.1 read-only PostgreSQL 17 tests and the E4.2 disposable plan measurements,
but it cannot validate deletion, rollback, scheduler behavior during purge,
dead-tuple cleanup, or physical space recovery.

E5 and Phase E are **partially closed** using only existing evidence: E1 defines
the provisional policy; E2 validates local capture, simulated encrypted
publication, diagnostics, and retention preview; E3 validates isolated local
and encrypted restore plus API readiness; E4 validates a mutation-free history
preview and disposable query plans. No real off-host destination, approved key
custody, backup schedule, operational recovery, history purge, production
capacity baseline, or assigned owner is established. The 24-hour RPO, 4-hour
RTO, 35-day backup retention, and 120-day history period remain provisional.
All local and simulated evidence retains `external_backup_valid: false`, and
**COVERAGE_PARTIAL** remains in force. Phase F requires separate approval.

### Full proposed workflow for later increments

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

Dependencies before enabling a backup or retention job: an approved off-host destination and key custody; version-compatible PostgreSQL client/server tooling; isolated test credentials and network; disk/row-growth estimates; clear ownership and failure escalation; and restore evidence. E1 established this provisional policy; E2 added only the disposable local and simulated capabilities described above. Later increments must demonstrate a complete, restorable external backup and an isolated drill before claiming any RPO/RTO. History pruning also needs a reviewed scheduler-state design and tests for restarts, interval changes, saturation, concurrent service deletion, and rollback. A partial or failed restore is a failure, not evidence of recovery.

The [operational reliability contract](reliability-contract.md) still has provisional API targets, no representative baseline, and unevaluable functional availability, check timeliness, and persistence SLIs. CI image inventory remains **COVERAGE_PARTIAL**; backup planning does not expand it. This policy creates no production availability guarantee.
