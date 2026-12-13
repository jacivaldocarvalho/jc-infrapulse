.DEFAULT_GOAL := help

COMPOSE := docker compose --env-file backend/.env
WAIT := --wait --wait-timeout 120
CURL := curl --fail --silent --show-error --max-time 10 --output /dev/null
PYTHON ?= python3
OBSERVABILITY_SERVICES := prometheus grafana tempo otel-collector alertmanager backup-monitor

define wait-observability-readiness
printf '%s\n' \
	'from time import monotonic, sleep' \
	'from urllib.error import URLError' \
	'from urllib.request import urlopen' \
	'deadline = monotonic() + 45' \
	'for url in ("http://otel-collector:13133/", "http://tempo:3200/ready"):' \
	'    while True:' \
	'        try:' \
	'            with urlopen(url, timeout=3) as response:' \
	'                print(f"{url} {response.status}")' \
	'            break' \
	'        except (URLError, TimeoutError) as error:' \
	'            if monotonic() >= deadline:' \
	'                raise SystemExit(f"{url} is not ready: {error}") from None' \
	'            sleep(1)' | $(COMPOSE) exec -T api python -
endef

.PHONY: help setup up down build restart logs status test lint observability smoke
.PHONY: check-docker check-compose check-dev check-curl check-wait

help:
	@printf '%s\n' \
		'make setup          Create private local configuration if absent and validate Compose' \
		'make up             Build, migrate and start the stack with readiness checks' \
		'make down           Stop the stack and retain named volumes' \
		'make build          Build the API/worker and frontend images' \
		'make restart        Restart services and wait for readiness' \
		'make logs           Follow recent logs (optional: SERVICES="api worker")' \
		'make status         Show Compose service status' \
		'make test           Run local backend and API SLO evaluator tests' \
		'make lint           Run Ruff and mypy using the backend virtual environment' \
		'make observability  Verify local observability endpoints' \
		'make smoke          Check API readiness, frontend and its API proxy'

check-docker:
	@command -v docker >/dev/null || { printf '%s\n' 'Docker is required.' >&2; exit 1; }
	@docker compose version >/dev/null
	@docker info >/dev/null

check-compose: check-docker
	@test -r backend/.env || { printf '%s\n' 'Run make setup first.' >&2; exit 1; }
	@$(COMPOSE) config --quiet

check-wait: check-compose
	@options=$$($(COMPOSE) up --help) && printf '%s\n' "$$options" | grep -q -- '--wait-timeout' \
		|| { printf '%s\n' 'Docker Compose must support up --wait and --wait-timeout.' >&2; exit 1; }

check-dev:
	@test -x backend/.venv/bin/python || { printf '%s\n' 'Install the locked backend development dependencies as described in README.md.' >&2; exit 1; }
	@backend/.venv/bin/python -c 'import sys; sys.exit("Python 3.12 or newer is required" if sys.version_info < (3, 12) else 0)'

check-curl:
	@command -v curl >/dev/null || { printf '%s\n' 'curl is required.' >&2; exit 1; }

setup: check-docker
	@if [ ! -e backend/.env ]; then \
		command -v $(PYTHON) >/dev/null || { printf '%s\n' 'Python 3 is required to create backend/.env.' >&2; exit 1; }; \
		umask 077; \
		printf '%s\n' \
			'from pathlib import Path' \
			'from secrets import token_hex' \
			'config = Path("backend/.env.example").read_text()' \
			'for key in ("POSTGRES_PASSWORD", "GRAFANA_ADMIN_PASSWORD"):' \
			'    config = config.replace(f"{key}=\n", f"{key}={token_hex(32)}\n", 1)' \
			'with Path("backend/.env").open("x") as output:' \
			'    output.write(config)' | $(PYTHON) || exit; \
		printf '%s\n' 'Created private backend/.env.'; \
	else \
		printf '%s\n' 'Using existing backend/.env.'; \
	fi
	@$(COMPOSE) config --quiet

build: check-compose
	$(COMPOSE) build api frontend

up: check-wait build
	$(COMPOSE) up -d $(WAIT) db
	$(COMPOSE) run --rm --no-deps api alembic upgrade head
	$(COMPOSE) up -d $(WAIT)
	@$(wait-observability-readiness)

down: check-compose
	$(COMPOSE) down

restart: check-wait
	@container=$$($(COMPOSE) ps --all --quiet api) && test -n "$$container" \
		|| { printf '%s\n' 'Run make up to initialize the stack first.' >&2; exit 1; }
	$(COMPOSE) restart
	$(COMPOSE) up -d --no-recreate $(WAIT)
	@$(wait-observability-readiness)

logs: check-compose
	$(COMPOSE) logs --tail 100 --follow $(SERVICES)

status: check-compose
	$(COMPOSE) ps --all

test: check-dev
	cd backend && INFRAPULSE_RUN_INTEGRATION=0 INFRAPULSE_OBSERVABILITY_INTEGRATION=0 \
		.venv/bin/python -m pytest -m 'not integration' tests ../scripts/test_evaluate_api_slos.py

lint: check-dev
	cd backend && .venv/bin/python -m ruff check . && .venv/bin/python -m ruff format --check . && .venv/bin/python -m mypy
	backend/.venv/bin/python -m ruff check scripts
	backend/.venv/bin/python -m ruff format --check scripts

observability: check-compose check-curl
	$(COMPOSE) ps $(OBSERVABILITY_SERVICES)
	$(CURL) http://127.0.0.1:3000/api/health
	@printf '%s\n' \
		'from urllib.request import urlopen' \
		'urls = (' \
		'    "http://prometheus:9090/-/ready",' \
		'    "http://alertmanager:9093/-/ready",' \
		'    "http://tempo:3200/ready",' \
		'    "http://otel-collector:13133/",' \
		'    "http://backup-monitor:9003/metrics",' \
		')' \
		'for url in urls:' \
		'    with urlopen(url, timeout=10) as response:' \
		'        print(f"{url} {response.status}")' | $(COMPOSE) exec -T api python -

smoke: check-curl
	$(CURL) http://127.0.0.1:8000/health
	$(CURL) http://127.0.0.1:8000/ready
	$(CURL) http://127.0.0.1:8080/
	$(CURL) http://127.0.0.1:8080/api/v1/services
