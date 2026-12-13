# Sprint 08 — Phase A partial closure and Phase B plan

## Phase A — Main branch protection

[Ruleset 29338214](https://github.com/jacivaldocarvalho/jc-infrapulse/rules/29338214) is active exclusively on `refs/heads/main`. It requires a pull request and the `ci-required` check from GitHub Actions (App ID `15368`). The pull request rule restricts direct pushes. Separate rules prohibit force pushes and deletion. The bypass list is empty, including for administrators. The [CI workflow](../../../.github/workflows/ci.yml) keeps the vulnerability audit informational.

The pre-change API export showed no rulesets or classic protection on `main`. After activation, the ruleset detail and effective branch rules confirmed the scope, empty bypass list, and all four rules, including the check's App ID. The `main` commit and effective rules on `develop` were unchanged. The [GitHub API reference](https://docs.github.com/en/rest/repos/rules) describes the ruleset detail and effective branch rules endpoints.

The local evidence export is in `/tmp/infrapulse-main-rules.cLOk5w`. The baseline is in `before-*.json`, the applied payload in `request.json`, and the verification responses in `after-*.json`. This temporary export is outside version control.

**Phase A is partially closed.** The API confirmed the active configuration. In [PR #33](https://github.com/jacivaldocarvalho/jc-infrapulse/pull/33), GitHub reported `BLOCKED` while `ci-required` had no result and `CLEAN` after the check succeeded from GitHub Actions App `15368`. The PR then merged through the standard path without bypass. Direct pushes, force pushes, deletion, bypass attempts, and rejection after a failed check remain untested.

The [post-merge CI run](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/runs/48918835954) succeeded on `main` at `171e664`.

### Administrative rollback

With authorization, a repository administrator can open **Settings → Rules → Rulesets → Protect main** and set enforcement to **Disabled**. Record the reason, operator, and timestamp. Compare the effective rules for `main` with `before-main.json`. After resolving the issue, reactivate the ruleset and recheck the scope, bypass list, and effective rules by API.

## Phase B — Plan pending approval

| Increment | Proposed work | Acceptance criteria |
| --- | --- | --- |
| Operational ownership | Identify candidates for API, worker, telemetry, backup and recovery, and security triage. Define primary and backup coverage for each area. | Each assignment, handoff, and coverage gap is recorded. Named owners and backups explicitly accept their roles. |
| Escalation | Use the [runbooks](../../operations/runbooks.md) to map severity, response expectations, contact routes, and fallback when the primary is unavailable. | The route, response targets, and fallback are approved and exercised in a tabletop scenario. Alertmanager stays local. |
| Vulnerability triage | Define intake using the informational CI audit and the [private reporting policy](../../../SECURITY.md). Record affected versions, exposure, severity, disposition, and follow-up dates. Define who approves exceptions and when they expire. | A synthetic finding exercises intake through closure. Evidence records the assignment, rationale, due date, and exception expiry where applicable. CI audit remains informational. |

Phase B is planned. Owner selection, approvals, and implementation are pending. The [Sprint 07 operating boundaries](sprint07-report.md) continue to apply, including synthetic recovery, read-only retention, `external_backup_valid: false`, and **COVERAGE_PARTIAL**.
