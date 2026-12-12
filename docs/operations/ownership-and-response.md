# Operational ownership and response

Sprint 08 Phase B is partially closed. This document records the proposed roles, escalation path, and response criteria. Assignments, approvals, coverage hours, contact routes, and tabletop evidence remain pending. Response targets are internal planning estimates measured from discovery during agreed coverage hours.

## Proposed roles

| Role | Responsibility |
| --- | --- |
| Incident coordinator | Confirm severity, assign response work, maintain the incident timeline, and coordinate handoff and closure. |
| Service and data operator | Diagnose API, worker, and PostgreSQL failures. Verify readiness, scheduler health, and data integrity using the runbooks. |
| Observability operator | Assess telemetry coverage, distinguish missing signals from service failures, and verify alert recovery. |
| Backup operator | Review backup diagnostics, preserve evidence, and conduct disposable recovery drills. |
| Recovery reviewer | Verify drill evidence, isolation, functional results, and cleanup. |
| Security triage owner | Review private reports and audit findings, assign remediation, and propose exceptions with expiry dates. |
| Repository maintainer | Review remediation through PR and record proposed risk decisions for approval by the designated authority. |

Each role needs a primary, a backup, and explicit acceptance. The coordinator routes incidents to the primary, escalates to the backup when the acknowledgment target is missed, and records uncovered incidents for maintainer review. Contact routes require approval. Alertmanager remains local.

## Proposed response criteria

| Priority | Criteria | Acknowledge and respond |
| --- | --- | --- |
| Critical | Suspected compromise, possible data loss, or confirmed platform outage. | Within one hour of discovery during coverage. Preserve evidence and assess containment immediately. |
| High | Sustained degradation, loss of critical telemetry, or confirmed exposure with material impact. | Within one business day. Assign an owner and set a mitigation or recovery checkpoint. |
| Routine | Bounded degradation or a finding with limited exposure and impact. | Within five business days. Record disposition and a follow-up date. |

Use the [operations runbooks](runbooks.md) to verify recovery. Record the impact, timeline, actions, verification, and remaining work before closure.

## Vulnerability triage

Use [private vulnerability reporting](../../SECURITY.md) for external reports and the informational CI audit for internal intake. Restrict sensitive evidence to authorized recipients. Record the affected component and versions, deployment exposure, impact, and evidence. Prioritize by applicability and impact, then assign a remediation owner, due date, and disposition. Review fixes through PR and verify them with applicable checks and scan evidence. Record the rationale, compensating controls, designated approver, and expiration for any exception. Reassess exceptions at expiry.

Approval requires accepted assignments, confirmed coverage and contact routes, and a tabletop exercise covering escalation and a synthetic finding through closure. These steps remain pending. [Sprint 07 operating boundaries](../history/sprints/sprint07-report.md) apply, including synthetic recovery, read-only retention, `external_backup_valid: false`, and **COVERAGE_PARTIAL**.
