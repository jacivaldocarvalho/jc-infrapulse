# HTTP Monitoring — Sprint 03

## Running and configuring

The API and monitoring worker are separate processes. The API does not start
periodic tasks during its lifespan. Run migrations once before starting both:

```bash
docker compose --env-file backend/.env build api worker
docker compose --env-file backend/.env up -d --wait db
docker compose --env-file backend/.env run --rm --no-deps api alembic upgrade head
docker compose --env-file backend/.env up -d --wait api worker
docker compose --env-file backend/.env logs -f worker
```

Locally, from `backend/`, use `.venv/bin/python -m app.worker`. To stop it,
send SIGTERM/SIGINT or run `docker compose --env-file backend/.env stop worker`.
Do not run more than one worker instance, including during deployments.

| Variable | Default | Effect |
| --- | --- | --- |
| `MONITORING_CONCURRENCY` | `10` | Maximum checks in progress; range 1–100 |
| `MONITORING_POLL_SECONDS` | `5` | Selection cycle; range 1–60 seconds |
| `MONITORING_CONNECT_TIMEOUT` | `3` | TCP connection and TLS handshake limit, per stage |
| `MONITORING_RESPONSE_MAX_BYTES` | `1048576` | Maximum response body bytes transferred |
| `MONITORING_SHUTDOWN_SECONDS` | `15` | Deadline for tasks to finish before cancellation |
| `MONITORING_ALLOWED_PORTS` | `[80,443]` | Allowed destination ports, JSON |
| `MONITORING_ALLOWED_HOSTS` | `[]` | Additional restriction to exact hosts; empty adds no restriction |
| `SERVICE_INTERNAL_HOSTS` | `[]` | Exact hosts eligible for the internal exception |
| `MONITORING_INTERNAL_NETWORKS` | `[]` | Private networks authorized for the internal exception |
| `MONITORING_HEARTBEAT_PATH` | `/tmp/infrapulse-worker-heartbeat` | Local health file |

Each service's `timeout_seconds` is the total deadline, including DNS, TCP, TLS,
headers, and body reading. The connection timeout is bounded by that deadline.
Closing sockets may add up to one second of cleanup. The body is streamed and
discarded, never persisted. A transport read may exceed the body limit by at
most one 64 KiB block before rejection; the process does not accumulate the
body. HTTP Core/h11's HTTP/1.1 parser limits headers. There is no automatic
decompression.

The worker runs as the backend image's unprivileged user, publishes no ports,
and joins both the internal database network and an HTTP egress bridge.
PostgreSQL remains on the internal network only, with no published port.

## Scheduling, backpressure, and restart

The interval is measured between starts, identified by `checked_at`. Only active
services are selected. Before running a task, the worker rereads its registry
entry, including activity, URL, timeout, and interval. Changes after that read
take effect on the next run; deactivating a service does not cancel a request
already in progress.

Selection happens once per cycle when capacity is available. It fetches only as
many services as fit the remaining capacity, prioritizing services without
history and then the oldest last check. An index supports finding the latest
result without aggregating the entire history. There is no unbounded queue.
Under saturation, checks are delayed; missed cycles are not all replayed.
Accuracy is limited by polling, check duration, and capacity.

The set of running tasks prevents overlap for each service. An in-memory
monotonic deadline prevents immediate repetition even if persistence fails.
The next selection can account for interval changes only after that deadline,
calculated with the previous attempt's configuration, expires. SQLAlchemy
sessions are created and closed in the threads responsible for each operation.
No session is shared and no transaction spans an HTTP connection.

After a restart, the latest persisted check restores the interval. Services
without history or past due become eligible immediately, subject to capacity.
Attempts interrupted before commit have no record and may be repeated. Database
failures are logged without sensitive details; there is no durable result queue
or exactly-once guarantee. A result for a service removed during the request is
discarded. Later deletion cascades to history.

SIGTERM/SIGINT stop new scheduling, wait for tasks within the grace deadline,
and cancel the remainder. Already started database/resolver threads cannot be
stopped by asyncio cancellation. PostgreSQL operations have timeouts; the system
resolver depends on its operational configuration. Compose allows 75 seconds
before forcibly stopping the container.

The scheduler cycle updates the heartbeat even when all capacity is occupied.
The health check validates the PID and file age; consecutive database selection
failures make the heartbeat stale. This measures process health, not destination
availability or successful persistence of every result. Compose reports
unhealthy status; that status alone does not automatically restart the process.

**Only one monitoring instance is supported.** Replicas require leases,
distributed locks, or a coordinated queue with idempotency; a local semaphore
does not coordinate separate processes.

## Results and metrics

| `status` | Meaning |
| --- | --- |
| `UP` | HTTP 2xx, response completed within limits |
| `DOWN` | Non-2xx HTTP response, including 3xx without following Location |
| `TIMEOUT` | Total or connection deadline exceeded |
| `DNS_ERROR` | Resolution failed or returned no addresses |
| `TLS_ERROR` | Handshake, certificate, or hostname failure |
| `CONNECTION_ERROR` | TCP failure, reset, or transport read/write error |
| `HTTP_ERROR` | Invalid protocol, excessive response, or policy-rejected destination |

Status gives the technical cause. For availability, only `UP` succeeds;
`down_checks` counts every result other than `UP`, not just the `DOWN` enum.
A policy-blocked service receives no request and has an `HTTP_ERROR` result
with a generic message. Unexpected execution or persistence failures produce
logs without fabricating monitoring results.

`checked_at` is the UTC start of the attempt; `created_at` is assigned by the
database. `response_time_ms` measures elapsed execution to the result with a
monotonic clock, including DNS and failures; it is not just time to first byte.
Mean and p95 use all non-null durations in the period, including failed checks.
p95 uses continuous interpolation (`percentile_cont(0.95)` in PostgreSQL).

```text
uptime_percentage = up_checks / total_checks * 100
```

This measure is the share of successful checks, not time-weighted availability.
With no checks: zero counters and `null` availability, latencies, and latest
status for the period.

## REST contract

| GET endpoint | Response |
| --- | --- |
| `/api/v1/services/overview` | Service rows, filtered total, global inventory, pagination |
| `/api/v1/services/{id}/incidents` | Derived runs, total, pagination, and effective UTC window |
| `/api/v1/services/{id}/checks` | `items`, `total`, `limit`, `offset` |
| `/api/v1/services/{id}/metrics` | Counters, availability, mean, p95, latest result in the period |
| `/api/v1/services/{id}/status` | `service_id`, `last_status`, `last_checked_at`, without a time window |

`GET /api/v1/services/overview` returns service records with `last_status`
and `last_checked_at`. It accepts a case-insensitive literal `name` substring
(1–120 characters, excluding NUL), optional `is_active`, and optional `state`.
Use `up` for a latest `UP`, `failing` for any other recorded status, or
`unchecked` when both last-check fields are null. Paused services keep their
last observed status. All supplied filters intersect.

`total` counts matching services before pagination. `inventory` reports
global `total`, `active`, and `paused` regardless of filters or page.
The default limit is 20 (range 1–100) and the default offset is 0
(range 0–10,000). Pages sort by `created_at`, then `id`. The latest
check sorts by descending `checked_at`, then descending `id`.
One PostgreSQL statement supplies a consistent snapshot per response,
including empty pages. Separate page requests can observe concurrent changes.
Status filtering requires inspecting the latest check for each matching
candidate. Without a status filter, latest-check lookups run only for the page.

The overview, check-history, and incident endpoints document both HTTP 422 response bodies
in OpenAPI. Parameter validation returns a `detail` array. Query rules such
as a NUL in the overview name or an incident window with too many checks
return a `detail` string. Existing callers can continue using the original history parameters. The
legacy service list, status, and metrics response shapes are unchanged.

A disposable PostgreSQL 17 `EXPLAIN (ANALYZE, BUFFERS)` run with 5,000
synthetic services and 100,000 checks used backward scans of
`ix_check_results_service_checked_id` in both plans. At limit 20 and offset 0,
execution took 1.89 ms without a state filter (20 index probes) and 8.88 ms
with `state=failing` (5,000 probes). These are local, cache-hit SQL
measurements. Production latency depends on data distribution, cache, load,
and offset, and includes additional API and network overhead.

History and metrics accept `start` and `end` in ISO 8601 with a time zone. Defaults
are now minus 24 hours and now. Supply both bounds for a historical period. The
window must be positive and no longer than 90 days, using
`start <= checked_at < end`. Responses are normalized to UTC.

History: `limit` from 1 to 100, default 20; `offset` from 0 to 10000, default
zero. Ordering is `checked_at DESC, id DESC`, and `total` counts matching checks before pagination.
Checks can be filtered by `status` (the exact check enum), `http_status_code`
(100–599), and inclusive `min_latency_ms` and `max_latency_ms` bounds. Bounds
must be finite and non-negative, with minimum no greater than maximum.
A latency bound excludes checks with null latency. The filters intersect
before counting or paginating. One PostgreSQL statement reads service existence,
matching rows, and the filtered total, including when the page is empty.
Concurrent changes can shift rows between requests. Metrics and incidents do
not apply these check-history filters. Metrics aggregates and their latest
result still use separate statements under READ COMMITTED.

A disposable PostgreSQL 17 plan with 100,000 synthetic checks and offset
10,000 took 14.06 ms without filters, using the existing index for the page.
A combined status, HTTP code, and latency filter matched 4,619 rows and
returned an empty page at the same offset in 32.53 ms. PostgreSQL chose
parallel sequential scans for that count and page. These are synthetic SQL
measurements and exclude API and network overhead.

### Derived incidents

`GET /api/v1/services/{id}/incidents` accepts the same UTC window and pagination
as history. It returns `items`, `total`, `limit`, `offset`, `start`, and `end`.
The total counts incidents represented by at least one failure in the window.
It remains available when a page is empty.

The endpoint walks persisted checks in ascending `(checked_at, id)` order.
A run of non-UP checks closes at its first subsequent UP inside the window.
An UP exactly at `end` is outside the window. A run without a recovery in
the window has `is_open: true` and a null `recovered_at`. Each item carries
`first_failure_id`, `first_failed_at`, `last_failed_at`, and `failure_count`.
Items sort by descending first-failure time and ID. The ID identifies the
first visible failure and can change with the selected window.

`observed_duration_seconds` runs from the first visible failure to the
recovery or, while open, to the last visible failure. `max_gap_seconds` is the
largest interval between adjacent observations in that span and is null for
a lone failure without recovery. Equal timestamps may produce zero intervals.
The first run is marked `start_truncated` if the window starts with a failure
and the last check before it was a failure or is unavailable. The predecessor
only qualifies the boundary. It contributes no observations or duration.

A pause can leave an open run or create gaps. Absent checks produce no
incidents, and unavailable older history can obscure the start. Non-UP results
reflect the probe's perspective, including transport and policy failures.
Worker or persistence failures can leave gaps. Observed duration measures
elapsed time between samples. It does not establish continuous downtime.

One PostgreSQL statement reads service existence, the bounded check window,
and the incident page. A concurrent deletion is reflected according to the
statement snapshot. A window with over 100,000 checks returns 422 without
partial results. Narrow the window before retrying.

A disposable PostgreSQL 17 `EXPLAIN (ANALYZE, BUFFERS)` run with one service
and 100,001 synthetic failures used the existing service/check-time/ID index
for the window and a backward index scan for the predecessor. SQL execution
took 141.86 ms at 100,000 checks and 89.26 ms on the rejected window. The
accepted query used temporary sort space. The rejected query skipped
processing the observations into runs. These local timings are synthetic and
exclude API and network overhead.

The browser validation used fixed UTC timestamps in a disposable Compose
database. It compared the ordered PostgreSQL checks with all 21 derived API
items and the two browser pages. A failure and recovery sharing a timestamp
produced a zero-second duration and gap. A higher check ID opened a separate
incident at that same timestamp. The open run had a 25-second observation gap,
and a failure before the window marked the oldest run's start as truncated.
The 100,001-check fixture returned HTTP 422 with no partial incident page.

A missing service returns 404; invalid UUIDs or parameters return 422. An
existing service without history returns empty data with HTTP 200. Inactive
services retain queryable data.

```bash
curl 'http://localhost:8000/api/v1/services/UUID/checks?limit=20&offset=0'
curl 'http://localhost:8000/api/v1/services/UUID/metrics?start=2026-10-01T00:00:00Z&end=2026-10-02T00:00:00Z'
curl 'http://localhost:8000/api/v1/services/UUID/status'
```

## SSRF threat model

Untrusted inputs include registered URLs and DNS/HTTP responses. An attacker
could register a public domain resolving to an internal network, change DNS
responses, offer redirects to metadata, or send slow or large responses.

Defenses:

1. Revalidate the URL from the database: HTTP/HTTPS only, without credentials,
   and within operator-configured ports and hosts.
2. Resolve once per attempt and validate every returned IPv4/IPv6 address.
   A mixed response containing any forbidden IP rejects the entire destination.
3. Block private addresses without an explicit exception; always block loopback,
   link-local, multicast, reserved, unspecified, known metadata, and known
   mapped IPv6/6to4/Teredo/NAT64 addresses.
4. Connect a nonblocking socket to the approved numeric IP using a custom
   backend. The transport does not call DNS. Host and SNI use the original
   hostname; certificates and hostname are verified normally.
5. Create one connection per attempt, without retries, redirects, environment
   proxies, credentials, cookies, or reuse across services/checks.
6. Limit time, concurrency, and bytes; discard the body. Logs contain IDs,
   status, and durations. Persisted messages are fixed; monitoring does not
   log exceptions, URLs, queries, headers, or bodies. Internal HTTP Core debug
   logs are suppressed to avoid leaking targets.

Both authorizations are required to allow an internal destination:

```dotenv
SERVICE_INTERNAL_HOSTS=["api.internal"]
MONITORING_INTERNAL_NETWORKS=["10.20.30.0/24"]
```

The hostname must match exactly, and every resolved private IP must belong to
the authorized network. Loopback and metadata remain forbidden even with
exceptions. Do not use broad networks to bypass the policy. Local socket tests
inject a controlled backend; this substitution is not available through
environment variables or the API contract.

Model limits: the application and operator/environment are trusted. Public IPs
may act as proxies or be specially routed by infrastructure. Custom IPv6
translation prefixes and provider-specific metadata services require additional
network restrictions. The application does not control routes, NAT, system DNS,
or host network configuration. Use egress policies to reinforce restrictions
in real environments. URLs remain stored in the registry; avoid putting secrets
in URLs. Authentication/authorization remain outside the MVP.

## Validation

Tests do not call public services. Mocks cover classification, DNS policy, and
rebinding; controlled local servers verify the actual socket, Host, SNI,
certificates, absence of a second resolution, and absence of proxies. OpenSSL
generates temporary certificates that are not versioned; the Docker `test` target
explicitly declares this dependency, while the runtime target is unchanged.

```bash
cd backend
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/python -m pip check
```

For PostgreSQL, use the README sequence with `compose.test.yaml`. The database
has an exclusive internal network, an ephemeral password, tmpfs, and no published
port. The suite checks full and incremental upgrade/downgrade
`0001 → 0002 → 0001 → 0002`, registry preservation, constraints, cascade,
PostgreSQL p95, and a worker in a real process. This sprint has no automatic
retention: monitor history growth.

Sprint 04 adds operational telemetry without changing these monitoring
guarantees. See [observability.md](observability.md).
