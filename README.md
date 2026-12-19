# InfraPulse

[![CI on main](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jacivaldocarvalho/jc-infrapulse/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](backend/pyproject.toml)
[![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17-4169E1?logo=postgresql&logoColor=white)](compose.yaml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

InfraPulse is a local API reliability and observability platform. A FastAPI
control plane manages HTTP targets, a dedicated worker records check outcomes
in PostgreSQL, and a React dashboard presents current status and historical
reliability. Prometheus and OpenTelemetry expose how the platform itself behaves.

Built as a hands-on portfolio for DevOps, SRE, and NOC teams, InfraPulse
connects service triage in the browser with persisted probe evidence, operational
telemetry, and reproducible checks.

## Live interface recordings

![Desktop service inventory and collapsible sidebar](docs/images/demo-dashboard-sidebar.gif)

![Observed incidents and on-demand charts](docs/images/demo-incidents-and-charts.gif)

Recorded in Chromium with synthetic fixtures. The [demo gallery](docs/gallery.md)
includes automatic filters, the Portuguese calendar, mobile navigation, and
static WebP screenshots.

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
  loads charts and their accessible data table on demand. Check filters apply
  automatically, and date controls use pt-BR and the browser time zone.
- **Observed incidents.** Review consecutive unsuccessful checks, recovery,
  observed duration, and gaps in the selected window. A run can remain open
  at the window boundary, and a missing predecessor can obscure its onset.
  The elapsed time between samples does not establish continuous downtime.
- **API contract.** FastAPI exposes Swagger UI, liveness and database readiness.
  CI verifies the OpenAPI contract used to generate frontend types.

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

- **Browser evidence.** Disposable Compose checks covered CRUD, exact proxy
  routes, deletion races, automatic filters, keyboard navigation, and axe in
  both themes. Targeted Chromium runs also covered Belém and New York, including
  repeated and skipped local hours. [Frontend validation](docs/operations/frontend.md#isolated-e2e)
- **Telemetry evidence.** The integration validator queries all four
  provisioned Grafana dashboards and checks the same synthetic trace through
  Grafana before and after a Tempo restart. [Observability guide](docs/operations/observability.md#dashboards-and-queries)
- **SQL evidence.** Disposable PostgreSQL 17 plans cover the service overview,
  filtered check history, and dense incident windows. Timings measure SQL
  execution in those fixtures. [API contracts and measurements](docs/operations/monitoring.md#rest-contract)

## Operational limits and follow-up

- Compose is local and publishes only the API, frontend and Grafana on loopback.
  The application has no authentication or authorization. Production hosting,
  continuous deployment and production readiness approval remain pending.
- The worker is single-replica, Alertmanager routes locally, and tracing is best
  effort. One synthetic trace survived a forced Tempo restart. The recorded
  exit 137 leaves graceful shutdown unresolved. Grafana 12.1.0 logs duplicate
  registration of its built-in `table` plugin.
  [Observability notes](docs/operations/observability.md#dashboards-and-queries)
- Retention remains a read-only preview. Recovery evidence is synthetic,
  `external_backup_valid: false`, and RPO/RTO remain provisional at 24 hours
  and four hours. Representative API SLO attainment and effective telemetry
  retention remain unverified. The diagnostic probe, check timeliness and
  result persistence have no evaluable SLO.

## Roadmap

Sprint 10 delivered the consolidated inventory, filtered check history, observed
incidents, and a localized, responsive workspace. The [roadmap](docs/roadmap.md)
tracks remaining operational work and its acceptance evidence.

[Documentation index](docs/README.md) · [Reliability contract](docs/operations/reliability-contract.md) ·
[Frontend guide](docs/operations/frontend.md) · [Security policy](SECURITY.md) ·
[Contributing with GitHub Flow](CONTRIBUTING.md) · [MIT License](LICENSE)

## Author

**Jacivaldo Carvalho**

Telecommunications Engineer | DevOps Engineer | SRE | Networking

[GitHub](https://github.com/jacivaldocarvalho) | [LinkedIn](https://www.linkedin.com/in/jacivaldocarvalho) | [Website](https://www.jacivaldocarvalho.com/)
