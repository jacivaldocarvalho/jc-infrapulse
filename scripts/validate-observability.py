"""Validate real telemetry, outage and recovery in an owned disposable stack."""

import argparse
import json
import logging
import os
import re
import subprocess
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from integration_support import (
    ROOT,
    IntegrationProject,
    redact_credentials,
    run_cli,
)

logger = logging.getLogger("infrapulse.integration")


def validate_api_slo_panel_queries() -> None:
    dashboard = json.loads(
        (ROOT / "observability/grafana/dashboards/api.json").read_text()
    )
    test_rules = json.loads(
        (ROOT / "observability/tests/api-slo.rules.yaml").read_text()
    )
    actual = {
        f"d2_panel_{panel['id']}": panel["targets"][0]["expr"]
        for panel in dashboard["panels"]
        if panel["id"] in {9, 10, 11, 12, 13, 14}
    }
    expected = {
        rule["record"]: rule["expr"] for rule in test_rules["groups"][0]["rules"]
    }
    if actual != expected or len(actual) != 6:
        raise ValueError("D2 dashboard queries differ from promtool test rules")


def validate_probe_panel_queries() -> None:
    dashboard = json.loads(
        (ROOT / "observability/grafana/dashboards/reliability.json").read_text()
    )
    test_rules = json.loads(
        (ROOT / "observability/tests/probe-panels.rules.yaml").read_text()
    )
    actual = {
        f"d3_panel_{panel['id']}": panel["targets"][0]["expr"]
        for panel in dashboard["panels"]
        if panel["id"] in {7, 8, 9, 10}
    }
    expected = {
        rule["record"]: rule["expr"] for rule in test_rules["groups"][0]["rules"]
    }
    if actual != expected or len(actual) != 4:
        raise ValueError("D3 dashboard queries differ from promtool test rules")


def validate_worker_panel_queries() -> None:
    dashboard = json.loads(
        (ROOT / "observability/grafana/dashboards/worker.json").read_text()
    )
    test_rules = json.loads(
        (ROOT / "observability/tests/worker-panels.rules.yaml").read_text()
    )
    panel_ids = {5, 9, 10, 11, 12, 13, 14, 15}
    actual = {
        f"d4_panel_{panel['id']}": panel["targets"][0]["expr"].replace(
            "$__rate_interval", "5m"
        )
        for panel in dashboard["panels"]
        if panel["id"] in panel_ids
    }
    expected = {
        rule["record"]: rule["expr"] for rule in test_rules["groups"][0]["rules"]
    }
    if actual != expected or len(actual) != len(panel_ids):
        raise ValueError("D4 dashboard queries differ from promtool test rules")


def run_case(
    project: IntegrationProject,
    case: str,
    label: str,
    results: Path,
    *,
    baseline: float | None = None,
) -> None:
    container = f"{project.name}-{label}"
    primary_error: Exception | None = None
    try:
        output = project.run(
            [
                *project.compose,
                "run",
                "--name",
                container,
                "--no-deps",
                "-e",
                f"INFRAPULSE_COLLECTOR_OUTAGE={int(label == 'outage')}",
                *(
                    ["-e", f"INFRAPULSE_PROBE_BASELINE={baseline}"]
                    if baseline is not None
                    else []
                ),
                "observability-tests",
                "pytest",
                "-v",
                "-s",
                "--strict-markers",
                f"tests/test_observability_stack.py::{case}",
                "-o",
                "cache_dir=/tmp/pytest_cache",
                "--junitxml=/tmp/result.xml",
            ],
            capture=True,
        )
        print(redact_credentials(output), flush=True)
    except Exception as error:
        primary_error = error
        if isinstance(error, subprocess.CalledProcessError):
            print(redact_credentials(error.stdout or ""), flush=True)
        logger.exception("Required observability test failed")
    try:
        project.run(
            [
                "docker",
                "cp",
                f"{container}:/tmp/result.xml",
                str(results / f"{label}.xml"),
            ]
        )
    except Exception:
        logger.exception("JUnit collection failed")
        if primary_error is None:
            raise
    if primary_error is not None:
        raise primary_error
    tree = ET.parse(results / f"{label}.xml")
    assert len(list(tree.getroot().iter("testcase"))) == 1
    assert not any(
        list(tree.getroot().iter(tag)) for tag in ("failure", "error", "skipped")
    )


def probe_count(project: IntegrationProject, outcome: str) -> float:
    code = (
        "import httpx\n"
        "with httpx.Client(timeout=5, trust_env=False) as client:\n"
        " response=client.get('http://prometheus:9090/api/v1/query', "
        f"params={{'query':'infrapulse_functional_probe_attempts_total{{outcome=\"{outcome}\"}}'}})\n"
        " response.raise_for_status()\n"
        " result=response.json()['data']['result']\n"
        " print(result[0]['value'][1] if result else '0')\n"
    )
    return float(
        project.run(
            [
                *project.compose,
                "run",
                "--rm",
                "--no-deps",
                "observability-tests",
                "python",
                "-c",
                code,
            ],
            capture=True,
        ).strip()
    )


def correlate(project: IntegrationProject) -> None:
    candidates: dict[str, list[str]] = {}
    for role in ("api", "worker"):
        logs = project.run([*project.compose, "logs", "--no-color", role], capture=True)
        candidates[role] = list(
            dict.fromkeys(re.findall(r'"trace_id": "([a-f0-9]{32})"', logs))
        )[-30:]
        assert candidates[role], f"No correlated {role} log records"
    # Check actual log IDs against Tempo from a container on the private network.
    probe = (
        "import httpx, json, sys, time\n"
        "candidates=json.loads(sys.stdin.read())\n"
        "with httpx.Client(timeout=5, trust_env=False) as client:\n"
        " for role, identifiers in candidates.items():\n"
        "  deadline=time.monotonic()+30\n"
        "  while True:\n"
        "   found=next((identifier for identifier in identifiers if "
        "client.get('http://tempo:3200/api/traces/'+identifier).status_code == 200), None)\n"
        "   if found:\n"
        "    print('LOG_TRACE_CORRELATION', role, found); break\n"
        "   if time.monotonic() > deadline: raise RuntimeError('No trace for '+role)\n"
        "   time.sleep(1)\n"
    )
    project.run(
        [
            *project.compose,
            "run",
            "--rm",
            "-T",
            "--no-deps",
            "observability-tests",
            "python",
            "-c",
            probe,
        ],
        source=json.dumps(candidates),
    )


def validate_trace_restart(project: IntegrationProject, results: Path) -> None:
    trace_id = uuid.uuid4().hex
    for phase in ("before", "after"):
        project.run(
            [
                *project.compose,
                "run",
                "--rm",
                "--no-deps",
                "-e",
                f"INFRAPULSE_RESTART_TRACE={trace_id}",
                "-e",
                f"INFRAPULSE_RESTART_PHASE={phase}",
                "observability-tests",
                "pytest",
                "-qs",
                "-o",
                "cache_dir=/tmp/pytest_cache",
                "tests/test_observability_stack.py::test_trace_restart",
            ]
        )
        if phase == "before":
            container = project.run(
                [*project.compose, "ps", "-q", "tempo"], capture=True
            ).strip()
            assert container
            inspect = ["docker", "inspect", "--format"]
            mounts = project.run(
                [*inspect, "{{json .Mounts}}", container], capture=True
            )
            assert any(
                mount["Type"] == "volume" and mount["Destination"] == "/var/tempo"
                for mount in json.loads(mounts)
            )
            started = time.monotonic()
            project.run([*project.compose, "stop", "tempo"])
            elapsed = time.monotonic() - started
            exit_code = project.run(
                [*inspect, "{{.State.ExitCode}}", container], capture=True
            ).strip()
            print(f"Tempo shutdown: {elapsed:.2f}s, exit={exit_code}", flush=True)
            (results / "tempo-shutdown.txt").write_text(
                f"seconds={elapsed:.2f} exit={exit_code} trace={trace_id}\n"
            )
            project.run([*project.compose, "start", "tempo"])
            assert (
                project.run([*inspect, "{{json .Mounts}}", container], capture=True)
                == mounts
            )
            assert exit_code in {"0", "137"}, (
                f"Unexpected Tempo shutdown exit={exit_code}"
            )

    (results / "tempo-restart.log").write_text(
        redact_credentials(
            project.run([*project.compose, "logs", "--no-color", "tempo"], capture=True)
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cleanup", action="store_true")
    args = parser.parse_args()
    project = IntegrationProject(
        "observability", ["compose.yaml", "compose.observability.test.yaml"]
    )
    project.env.update(
        POSTGRES_DB="infrapulse", POSTGRES_USER="infrapulse", GRAFANA_ADMIN_USER="admin"
    )
    if args.cleanup:
        project.cleanup()
        return
    validate_api_slo_panel_queries()
    validate_probe_panel_queries()
    validate_worker_panel_queries()
    results = Path(
        os.environ.get(
            "OBSERVABILITY_RESULTS_DIR",
            tempfile.mkdtemp(prefix="infrapulse-observability-results-"),
        )
    )
    results.mkdir(parents=True, exist_ok=True)
    with project:
        base_compose = [
            "docker",
            "compose",
            "--env-file",
            "/dev/null",
            "-p",
            project.name,
            "-f",
            "compose.yaml",
        ]
        default_services = project.run(
            [*base_compose, "config", "--services"], capture=True
        )
        enabled_services = project.run(
            [*base_compose, "--profile", "sre-probe", "config", "--services"],
            capture=True,
        )
        assert "functional-probe" not in default_services.splitlines()
        assert "functional-probe" in enabled_services.splitlines()
        project.run([*project.compose, "config", "--quiet"])
        integration_config = json.loads(
            project.run([*project.compose, "config", "--format", "json"], capture=True)
        )
        probe_config = integration_config["services"]["functional-probe"]
        assert probe_config.get("profiles", []) == []
        assert probe_config["environment"]["FUNCTIONAL_PROBE_INTERVAL_SECONDS"] == "30"
        project.run(
            [
                *project.compose,
                "build",
                "api",
                "worker",
                "monitoring-target",
                "observability-tests",
            ]
        )
        project.allow_target("telemetry")
        for service, entrypoint, command in (
            (
                "prometheus",
                "/bin/promtool",
                ["check", "config", "/etc/prometheus/prometheus.yaml"],
            ),
            (
                "prometheus",
                "/bin/promtool",
                ["check", "rules", "/etc/prometheus/alerts.yaml"],
            ),
            (
                "prometheus",
                "/bin/promtool",
                ["test", "rules", "/tests/rules.test.yaml"],
            ),
            (
                "prometheus",
                "/bin/promtool",
                ["test", "rules", "/tests/api-slo.test.yaml"],
            ),
            (
                "prometheus",
                "/bin/promtool",
                ["test", "rules", "/tests/probe-panels.test.yaml"],
            ),
            (
                "prometheus",
                "/bin/promtool",
                ["test", "rules", "/tests/worker-panels.test.yaml"],
            ),
            (
                "prometheus",
                "/bin/promtool",
                ["test", "rules", "/tests/backup-alerts.test.yaml"],
            ),
            (
                "prometheus",
                "/bin/promtool",
                ["test", "rules", "/tests/backup-thresholds.test.yaml"],
            ),
            (
                "otel-collector",
                "/otelcol-contrib",
                ["validate", "--config=/etc/otelcol/config.yaml"],
            ),
            (
                "alertmanager",
                "/bin/amtool",
                ["check-config", "/etc/alertmanager/config.yaml"],
            ),
        ):
            project.run(
                [
                    *project.compose,
                    "run",
                    "--rm",
                    "--no-deps",
                    "--entrypoint",
                    entrypoint,
                    service,
                    *command,
                ]
            )
        project.run(
            [*project.compose, "up", "-d", "--wait", "--wait-timeout", "120", "db"]
        )
        project.run(
            [
                *project.compose,
                "run",
                "--rm",
                "--no-deps",
                "api",
                "alembic",
                "upgrade",
                "head",
            ]
        )
        project.run([*project.compose, "up", "-d", "--wait", "--wait-timeout", "180"])
        containers = {
            role: project.run(
                [*project.compose, "ps", "-q", role], capture=True
            ).strip()
            for role in ("api", "worker", "functional-probe")
        }
        assert all(containers.values()), "All backend roles must be running"
        images = {
            role: project.run(
                ["docker", "inspect", "--format", "{{.Image}}", container], capture=True
            ).strip()
            for role, container in containers.items()
        }
        assert len(set(images.values())) == 1, "Backend roles must use one image ID"
        probe_networks = json.loads(
            project.run(
                [
                    "docker",
                    "inspect",
                    "--format",
                    "{{json .NetworkSettings.Networks}}",
                    containers["functional-probe"],
                ],
                capture=True,
            )
        )
        assert set(probe_networks) == {
            f"{project.name}_probe_api",
            f"{project.name}_telemetry",
        }
        probe_ports = project.run(
            [
                "docker",
                "inspect",
                "--format",
                "{{json .HostConfig.PortBindings}}",
                containers["functional-probe"],
            ],
            capture=True,
        ).strip()
        assert probe_ports in ("null", "{}"), "Probe must have no published ports"
        probe_env = json.loads(
            project.run(
                [
                    "docker",
                    "inspect",
                    "--format",
                    "{{json .Config.Env}}",
                    containers["functional-probe"],
                ],
                capture=True,
            )
        )
        assert "FUNCTIONAL_PROBE_INTERVAL_SECONDS=30" in probe_env
        assert not any(
            any(
                token in item.split("=", 1)[0]
                for token in ("PASSWORD", "SECRET", "TOKEN", "DATABASE_URL")
            )
            for item in probe_env
        )
        project.run(
            [
                "python3",
                str(ROOT / "scripts/verify-observability-ports.py"),
                project.name,
            ]
        )
        for network in ("internal", "telemetry"):
            project.assert_internal(network)
        run_case(project, "test_real_observability_stack", "normal", results)
        correlate(project)
        validate_trace_restart(project, results)
        project.run([*project.compose, "stop", "otel-collector"])
        run_case(project, "test_collector_outage_real_processes", "outage", results)
        project.run([*project.compose, "start", "otel-collector"])
        run_case(project, "test_real_observability_stack", "recovery", results)
        project.run([*project.compose, "stop", "functional-probe"])
        run_case(project, "test_probe_telemetry_absent", "probe-absent", results)
        project.run([*project.compose, "start", "functional-probe"])
        transport_baseline = probe_count(project, "transport_error")
        project.run([*project.compose, "stop", "api"])
        run_case(
            project,
            "test_probe_observed_failure[transport_error]",
            "api-absent",
            results,
            baseline=transport_baseline,
        )
        project.run([*project.compose, "start", "api"])
        project.run(
            [*project.compose, "up", "-d", "--wait", "--wait-timeout", "120", "api"]
        )
        project.run([*project.compose, "stop", "worker"])
        logs = project.run(
            [*project.compose, "logs", "--no-color", "worker"], capture=True
        )
        assert '"message": "worker_stopped"' in logs
        assert '"message": "scheduler_stopped"' in logs
        print("Verified graceful worker and scheduler shutdown", flush=True)
        project.run(
            [*project.compose, "up", "-d", "--wait", "--wait-timeout", "120", "worker"]
        )
        http_baseline = probe_count(project, "http_failure")
        project.run([*project.compose, "stop", "db"])
        run_case(
            project,
            "test_probe_observed_failure[http_failure]",
            "db-absent",
            results,
            baseline=http_baseline,
        )
        project.run([*project.compose, "start", "db"])
        print(f"Observability JUnit reports: {results}", flush=True)


if __name__ == "__main__":
    run_cli(main)
