# InfraPulse

[![CI on develop](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](backend/pyproject.toml)
[![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17-4169E1?logo=postgresql&logoColor=white)](compose.yaml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

InfraPulse is a local API reliability and observability platform. A FastAPI
control plane manages HTTP targets, a dedicated worker records check outcomes
in PostgreSQL, and a React dashboard presents current status and historical
reliability. Prometheus and OpenTelemetry expose how the platform itself behaves.

![Light desktop dashboard showing global inventory and synthetic service status](docs/images/dashboard-desktop.webp)

*Running InfraPulse in Chromium against an isolated PostgreSQL fixture.*

| Filtered dashboard in dark mode | Mobile dashboard |
| --- | --- |
| ![Dark dashboard filtered by name, activity, and failure state](docs/images/dashboard-filtered-dark.webp) | ![Mobile dashboard with stacked inventory cards and service status](docs/images/dashboard-mobile.webp) |

## What you can verify

- **Service management.** Register, edit, pause and delete HTTP targets. Filter
  by name, activity, and last check status. The URL preserves filters and pagination.
- **Dashboard data flow.** One overview request supplies the visible rows,
  filtered total, and global inventory from a single PostgreSQL statement.
  Failed refreshes retain the last successful snapshot and flag it as stale.
  [Stale-data screenshot](docs/images/dashboard-stale.webp)
- **Monitoring.** The worker schedules checks, limits response size and duration,
  and persists outcomes in PostgreSQL. The URL policy checks the destination
  and resolved address before connecting.
- **Reliability views.** Compare status, check history, availability, mean
  latency and p95. Historical filters use fixed time windows, and the dashboard
  can show charts or the underlying data table.
- **Observed incidents.** Review consecutive unsuccessful checks, recovery,
  observed duration, and gaps in the selected window. A run can remain open
  at the window boundary, and a missing predecessor can obscure its onset.
  The elapsed time between samples does not establish continuous downtime.
- **API contract.** FastAPI exposes Swagger UI, liveness and database readiness.
  CI verifies the OpenAPI contract used to generate frontend types.

| Successful synthetic target | Failing synthetic target |
| --- | --- |
| ![The worker recorded UP for a synthetic target](docs/images/monitoring-up.webp) | ![The worker recorded DOWN for a synthetic target](docs/images/monitoring-down.webp) |
| The worker received HTTP 200 and persisted UP. | The worker received HTTP 503 and persisted DOWN. |

| Persisted history | Historical charts |
| --- | --- |
| ![Check history table for a synthetic service](docs/images/history.webp) | ![Availability and latency charts for a synthetic period](docs/images/charts.webp) |
| Seeded history exercises timestamps, ordering and pagination. | The same fixture supplies availability and response-time samples. |

| Observed incidents | Truncated start in dark mode |
| --- | --- |
| ![Open and resolved incidents with check counts and observation gaps](docs/images/incidents-desktop.webp) | ![Paginated incident history with a truncated start](docs/images/incidents-truncated-dark.webp) |

[Mobile incident history](docs/images/incidents-mobile.webp) ·
[Window limit feedback](docs/images/incidents-limit.webp) ·
[Incident contract and synthetic SQL measurements](docs/operations/monitoring.md#derived-incidents)

## Architecture

```mermaid
flowchart LR
    Browser --> UI[React / Nginx]
    UI --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    Worker[HTTP check worker] --> DB
    Worker --> Target[Monitored targets]
    Prometheus --> API
    Prometheus --> Worker
    Prometheus --> Alertmanager
    API --> Collector[OpenTelemetry Collector]
    Worker --> Collector
    Collector --> Tempo
    Grafana --> Prometheus
    Grafana --> Tempo
```

| Layer | Stack |
| --- | --- |
| API and worker | Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic |
| Data | PostgreSQL 17 |
| Web | React, TypeScript, Vite, Nginx |
| Telemetry | Prometheus, Alertmanager, OpenTelemetry Collector, Tempo, Grafana |
| Quality and delivery | Docker Compose, GitHub Actions, pytest, HTTPX, Ruff, mypy, Vitest, Playwright |

See [architecture and trust boundaries](docs/architecture.md) and the
[monitoring policy](docs/operations/monitoring.md).

![Swagger UI showing the InfraPulse OpenAPI contract](docs/images/swagger.webp)

*Swagger UI from the running FastAPI application.*

## Observability and DevSecOps

| API dashboard | Worker metrics |
| --- | --- |
| ![Grafana API dashboard with live request metrics](docs/images/grafana.webp) | ![Grafana worker dashboard with live Prometheus metrics](docs/images/metrics.webp) |
| API request rate, errors and latency. | Worker telemetry from Prometheus. |

![Grafana Explore showing a Tempo trace for a synthetic API request](docs/images/traces.webp)

*An OpenTelemetry trace for a synthetic API request, queried from Tempo in Grafana.*

- `ci-required` combines quality, API contract, backend and frontend tests,
  PostgreSQL, browser, observability, image and supply-chain checks. The
  `main` ruleset requires this aggregate.
- `backup-recovery` tests encrypted capture, independent verification and
  restoration against disposable PostgreSQL 17. It checks restored API
  behavior, rejection of tampering and invalid keys, and the read-only
  120-day retention boundary.
- The vulnerability audit is informational. Eligible successful branch pushes
  produce SBOM and unsigned provenance evidence outside the required gate.
  Image coverage remains `COVERAGE_PARTIAL`.
- The provisional SLO evaluator uses existing Prometheus metrics over seven
  days. It treats gaps, insufficient volume and unreconciled series as
  inconclusive. The diagnostic API probe is off by default.

![Successful GitHub Actions run for the Sprint 09 integration into main](docs/images/ci.webp)

*Public Sprint 09 post-merge run on main. The [run details](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/runs/49047002944)
and [Sprint 09 closeout](docs/history/sprints/sprint09-report.md) record the checks and scope.*

## Run locally

Requirements are GNU Make, Docker with Compose supporting `up --wait`,
Python 3 for first-time configuration, and curl for HTTP checks. Run from
the repository root:

```bash
make setup
make up
make smoke
make observability
```

`setup` creates a private, Git-ignored `backend/.env` with separate local
passwords when the file is absent. If Compose reports missing values in
an existing file, fill them in locally. `up` builds the images, waits
for PostgreSQL, applies Alembic migrations, and waits for Compose,
Collector and Tempo readiness. `smoke` checks the API, frontend and proxy.
`observability` checks Grafana and the internal telemetry endpoints.

Open the [dashboard](http://127.0.0.1:8080), [Swagger UI](http://127.0.0.1:8000/docs)
or [Grafana](http://127.0.0.1:3000). Use `make help`, `make status` and
`make logs SERVICES="api worker"` for inspection. Use `make build` to rebuild,
`make restart` to restart the initialized stack and wait for readiness,
and `make down` to stop the stack while retaining named volumes.

### Tests and local evidence

```bash
python3.12 -m venv backend/.venv
PATH="$PWD/backend/.venv/bin:$PATH" bash backend/install-locked.sh dev --editable
make test
make lint
```

- **Dashboard verification.** The disposable Compose suite exercised CRUD,
  history, Nginx routing, deletion races, mobile layout, keyboard navigation,
  and accessibility in both themes. A separate Chromium request audit observed
  one overview request on initial load and one on manual refresh. It also
  exercised combined filters, pagination, and stale data after an injected 503.
  [Frontend guide](docs/operations/frontend.md)
- **Telemetry.** Four provisioned Grafana dashboards loaded. Queries through
  Grafana returned Prometheus metrics and Tempo traces. Prometheus evaluated
  22 rules, and an injected test alert reached Alertmanager's local receiver
  and expired. Rule fixtures passed in `promtool`.
- **Lifecycle.** One measured Compose 5.8.0 run reached API readiness in
  **10.2 s**, Tempo readiness in **26.0 s**, completed `make up` in **26.2 s**
  and completed `make restart` in **36.5 s**. These are local measurements.
  Five named volumes, the environment file and 21 preexisting PostgreSQL rows
  were verified across the cycle.
- **Code checks.** The local Make targets reported 228 tests passed,
  five skipped and 12 deselected, with Ruff and mypy passing. Hosted CI
  provides the disposable integration checks.

## Operational limits and follow-up

- Compose is local and publishes only the API, frontend and Grafana on loopback.
  The application has no authentication or authorization. Production hosting,
  continuous deployment and production readiness approval remain pending.
- The worker is single-replica, Alertmanager routes locally and traces are best
  effort. The Tempo ingester returned 503 during startup and discarded an
  incomplete WAL block during replay. One synthetic trace remained queryable
  through Grafana after a forced Tempo stop and restart. Graceful shutdown
  remains unresolved. Grafana 12.1.0 logged duplicate `table` registration.
  [Observability notes](docs/operations/observability.md)
- Retention remains a read-only preview. Recovery evidence is synthetic,
  `external_backup_valid: false`, and RPO/RTO remain provisional at 24 hours
  and four hours. Representative API SLO attainment and effective telemetry
  retention remain unverified. The diagnostic probe, check timeliness and
  result persistence have no evaluable SLO.

## Roadmap

- Measure the API objectives, scrape continuity, cardinality and effective
  retention across a representative seven-day workload.
- Agree operational ownership, off-host storage and key custody. Verify recovery
  independently and measure RPO/RTO.
- Measure retention cost with representative PostgreSQL workloads and review
  a migration and purge proposal before permitting data changes.
- Define access control, hosting, deployment verification, rollback and
  notification requirements before production deployment.

[Documentation index](docs/README.md) · [Reliability contract](docs/operations/reliability-contract.md) ·
[Frontend guide](docs/operations/frontend.md) · [Security policy](SECURITY.md) ·
[Contributing](CONTRIBUTING.md) · [MIT License](LICENSE)

## Author

**Jacivaldo Carvalho**

Telecommunications Engineer | DevOps Engineer | SRE | Networking

[GitHub](https://github.com/jacivaldocarvalho) | [LinkedIn](https://www.linkedin.com/in/jacivaldocarvalho) | [Website](https://www.jacivaldocarvalho.com/)
