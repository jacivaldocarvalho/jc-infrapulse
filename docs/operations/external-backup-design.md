# Sprint 08 — Phase C external backup plan

Phase C is partially closed at the design stage. Provider selection, ownership, cost approval, a disposable pilot, and independent restore evidence remain pending. Preserve `external_backup_valid: false` and **COVERAGE_PARTIAL**. The 24-hour RPO and 4-hour RTO are provisional.

## Evidence and proposed architecture

Reuse the [Sprint 07 recovery evidence](../history/sprints/sprint07-report.md) and [retention and recovery policy](retention-and-recovery.md). Disposable PostgreSQL 17 drills exercised custom-format dumps, checksum-bound manifests, encryption, signed receipts, and isolated functional restore. Fixture timings establish repeatability only.

Schedule logical captures at least daily, with retries and enough margin to keep the age of the last verified recoverable set below the provisional RPO. Use a PostgreSQL role limited to the data and metadata required for a complete capture. Encrypt before upload and publish versioned ciphertext and manifests to object storage outside the Compose host and its administrative failure domain. Record exact object versions. Use short-lived workload credentials from an approved identity provider, scoped to the backup prefix. Separate uploader, verifier, recovery, and retention identities. The uploader can create objects and cannot delete or overwrite retained versions. A failed attempt leaves the previous verified set available.

## Custody, retention, and verification

- Distribute only the approved encryption public key to the capture job. Keep decryption and receipt-signing keys under separate custodians with audited recovery access. Approve emergency access and test recovery of escrowed keys. Rotate on an approved cadence and after suspected exposure, pin new fingerprints, and test both old and new sets before retiring keys. Retain decryption capability and trusted signer history for as long as dependent sets must be recoverable.
- Propose 35 days from capture for verified sets, with object immutability and deletion through a separate approved lifecycle. Protect the newest verified set during backup gaps and escalate exceptions. Preview disposal of versions, receipts, and dependent key material before enabling deletion. The separate 120-day database history proposal remains read-only.
- An independent verifier reads back the exact version through a separate principal. Check size, ciphertext hash, pinned fingerprints, decrypted archive and manifest integrity in isolation, then sign a receipt binding object version, capture ID, manifest hash, and ciphertext hash. Verification failures or missing evidence raise a diagnostic and leave the last verified timestamp unchanged. Receipt verification and restore evidence are tracked separately.

## Restore acceptance

Recover a representative backup from the external destination into isolated, compatible PostgreSQL using independently obtained keys. Verify receipt, checksums, schema and Alembic revision, expected counts and integrity invariants, API readiness and functional reads, and single-worker recovery using controlled targets. Record the recovered data point relative to the simulated incident and elapsed time from declaration through functional recovery. Compare with provisional RPO/RTO and preserve results and cleanup evidence. Exercise unavailable objects, incorrect keys, and integrity failures. Keep PITR, production cutover, and telemetry reconstruction outside this phase.

## Costs, dependencies, and decisions

Estimate retained storage from measured encrypted set size, capture frequency, retention, and versioning overhead. Include object requests, verifier and drill downloads, network egress, key service and audit logging, disposable restore compute, and operator time. Rates and budgets depend on provider and region.

Decide provider, account boundary, region and data residency, identity federation, lock and lifecycle policy, custodians and rotation cadence, drill cadence, and budget. Confirm ownership through the [operational response plan](ownership-and-response.md), PostgreSQL compatibility, and access to an isolated restore environment. Begin with an approved design and cost estimate, then plan a separately authorized disposable pilot and independent review before any status change.
