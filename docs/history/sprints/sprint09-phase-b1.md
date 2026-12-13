# Sprint 09 B1 — Simulated backup recovery

`backup-recovery` runs the Sprint 07 recovery fixtures on a hosted runner and
feeds `ci-required`. The aggregate rejects failed, cancelled, and skipped
dependencies. Checkout does not persist credentials, and the workflow token
has read-only repository access.

The fixture uses separate disposable GnuPG homes, a private password file,
and PostgreSQL 17 containers with loopback ports and temporary data storage.
It checks the restored service registry and history through the API. The
negative cases reject altered ciphertext, an invalid receipt signature, and
an incorrect key before restoration. Fixture teardown handles ordinary
failures. Bounded setup and test steps leave time for an always-run cleanup
step that removes only containers labeled for the current run and attempt.

Local validation passed 55 tests and 33 subtests, including the aggregate
failure cases. No labeled container remained after the run. Ruff and
`git diff --check` passed. The existing TestClient deprecation warning
remains.

GitHub Actions execution and forced-timeout cleanup remain unverified.
Runner loss or cancellation can prevent cleanup from completing.
The exercise preserves `external_backup_valid: false` and the provisional
24-hour RPO and 4-hour RTO.
