# Sprint 09 D — Read-only retention verification

The required `backup-recovery` CI job runs the Sprint 07 retention fixture
against disposable PostgreSQL 17. The fixture tests rows one microsecond
before, exactly at, and one microsecond after the provisional 120-day cutoff.
Only rows strictly before the cutoff can become candidates. The latest result
per service is preserved, and the greater UUID wins when timestamps tie.

The simulator opens a read-only, repeatable-read transaction. The fixture
verifies that the snapshot stays stable during a concurrent fixture insert.
It compares all columns and PostgreSQL row version identifiers in both tables
before and after simulation. Only the fixture writer's new row appears in
the subsequent snapshot.

Local validation passed 59 tests and 33 subtests across recovery, retention,
and CI policy. No test containers remained. Hosted CI execution is pending.
The exercise uses synthetic data and leaves retention in preview mode.
