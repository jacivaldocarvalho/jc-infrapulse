# Sprint 09 closeout

## Integration and CI

| PR | Merge | PR CI | Post-merge CI |
| --- | --- | --- | --- |
| [#34 main into develop](https://github.com/jacivaldocarvalho/jc-infrapulse/pull/34) | `292a62e`, previous develop tree preserved | [Passed](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/runs/49032508582) | [Passed on develop](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/runs/49033057547) |
| [#35 feature into develop](https://github.com/jacivaldocarvalho/jc-infrapulse/pull/35) | `073b145`, feature tree preserved | [Passed](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/runs/49044959852) | [Passed on develop](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/runs/49045944526) |
| [#36 develop into main](https://github.com/jacivaldocarvalho/jc-infrapulse/pull/36) | `59336c8`, develop tree preserved | [Passed](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/runs/49046544223) | [Passed on main](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/runs/49047002944) |

PR #36 passed the `ci-required` check from GitHub App `15368` under main
ruleset `29338214`. The merges preserved both parents.

## Acceptance evidence

- **B1, `6eb9d4e`.** Disposable encrypted recovery restored the service
  registry and history through the API. Tests rejected tampering, invalid
  signatures, and incorrect keys. [Recovery evidence](sprint09-phase-b1.md)
- **C1, `c99f781`.** Synthetic tests exercised the two seven-day provisional
  SLOs, insufficient samples, gaps, resets, and cardinality. The local
  backend selection passed 212 tests. [Evaluator contract](../../operations/reliability-contract.md#platform-slis)
- **D, `c0b0ff8`.** PostgreSQL fixtures verified the 120-day boundary,
  deterministic ties, and unchanged rows. The local recovery, retention,
  and policy selection passed 59 tests and 33 subtests. [Retention evidence](sprint09-phase-d.md)

Both `backend-unit` and `backup-recovery` feed `ci-required`.
[The initial feature CI](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/runs/49044093334)
failed because the client package was unavailable and the audit's job-count
test interrupted scanner preparation. Commit `d6a7c19` added the official
signed PostgreSQL package source and updated the job inventory. Commit
`29a1fb1` fixed the restore fixture's Alembic invocation to use the active
Python interpreter. The subsequent PR and post-merge runs passed.

## Operational limits

Representative SLO attainment, effective telemetry retention, independent
off-host recovery, and cleanup after forced timeout remain unverified.
`external_backup_valid: false`, provisional 24-hour RPO and four-hour RTO,
read-only retention, single-worker execution, local Alertmanager routing,
and `COVERAGE_PARTIAL` remain in effect.
