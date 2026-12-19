# Sprint 10 roadmap

## Delivered

- Local Tempo/Grafana recovery validation using the same synthetic trace and
  separate provisioning mounts. [Observability guide](operations/observability.md#dashboards-and-queries)
- Consolidated service inventory, snapshot-consistent totals, and paginated
  history with filters applied in PostgreSQL. [API contracts](operations/monitoring.md#rest-contract)
- Derived incident history with predecessor handling, recovery, observed
  duration, gaps, and a bounded check window. [Incident contract](operations/monitoring.md#derived-incidents)
- Responsive navigation, persistent desktop sidebar, automatic URL-backed
  filters, accessible chart data, and DST-aware pt-BR date controls.
  [Frontend guide](operations/frontend.md#interface-semantics)
- Reproducible validation and synthetic portfolio recordings.
  [Demo gallery](gallery.md)

## Operational follow-up

| Pending | Acceptance evidence |
| --- | --- |
| Representative API SLOs and telemetry retention | Seven-day workload with adequate request volume, reconciled series, scrape continuity, and observed retention |
| Graceful Tempo shutdown | Recorded graceful exit and trace queries across a controlled restart; trace delivery remains best effort |
| Off-host recovery | Approved storage and key custody, independent restoration, and measured RPO/RTO |
| Retention policy | Representative PostgreSQL cost measurements and an approved change proposal; current retention tooling is read-only |

Sprint 10 targets local Compose operation. Cloud hosting, authentication,
high availability, and destructive retention are outside its scope.
