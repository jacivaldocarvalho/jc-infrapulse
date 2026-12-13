"""Synthetic scrape history for the Sprint 09 API SLO evaluator."""

from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import evaluate_api_slos as slo
import pytest

END = 1_800_000_000
START = END - slo.WINDOW


@pytest.fixture
def history() -> tuple[dict, dict, Callable]:
    times = range(START + 15, END + 1, 15)

    def series(selector: str, values: list, **labels: str) -> dict:
        return {
            "metric": {
                "__name__": selector.split("{")[0],
                "job": "infrapulse-api",
                "instance": "api:9000",
                **labels,
            },
            "values": values,
        }

    labels = {"method": "GET", "route": "/services", "status_code": "404"}
    counts = [[ts, str(index % 20000)] for index, ts in enumerate(times)]
    raw = {
        slo.UP: [series(slo.UP, [[ts, "1"] for ts in times])],
        slo.REQUESTS: [series(slo.REQUESTS, counts.copy(), **labels)],
        slo.DURATION: [series(slo.DURATION, counts.copy(), **labels)],
        slo.FAST: [series(slo.FAST, counts.copy(), le="1.0", **labels)],
    }
    aggregates = {slo.REQUESTS: 1000, slo.DURATION: 1000, slo.FAST: 950}

    def query(expression: str, end: int, kind: str) -> list[dict]:
        assert end == END
        if kind == "matrix":
            return raw[expression.removesuffix("[7d]")]
        selector = expression.removeprefix("sum(increase(").removesuffix("[7d]))")
        return (
            [{"value": [END, str(aggregates[selector])]}]
            if selector in aggregates
            else []
        )

    return raw, aggregates, query


def test_thresholds_and_resets(history: tuple[dict, dict, Callable]) -> None:
    raw, aggregates, query = history
    for selector in (slo.REQUESTS, slo.DURATION, slo.FAST):
        row = raw[selector][0]
        raw[selector].append({**row, "metric": {**row["metric"], "status_code": "500"}})
    aggregates[slo.ERRORS] = 5
    report = slo.evaluate(query, END)
    assert report["counter_resets"] == 4
    assert report["slos"]["without_5xx"]["status"] == "met"
    assert report["slos"]["within_1s"]["status"] == "met"
    aggregates.update({slo.ERRORS: 6, slo.FAST: 949})
    assert {row["status"] for row in slo.evaluate(query, END)["slos"].values()} == {
        "violated"
    }


def test_low_volume_and_absent_5xx(history: tuple[dict, dict, Callable]) -> None:
    _, aggregates, query = history
    aggregates.update({slo.REQUESTS: 999, slo.DURATION: 999, slo.FAST: 950})
    report = slo.evaluate(query, END)
    assert report["slos"]["without_5xx"]["fraction"] == 1
    assert report["slos"]["within_1s"]["denominator"] == 999
    assert {row["reason"] for row in report["slos"].values()} == {"insufficient sample"}


@pytest.mark.parametrize(
    "damage", ["absent", "old", "gap", "down", "metric", "cardinality"]
)
def test_incomplete_telemetry(
    history: tuple[dict, dict, Callable], damage: str
) -> None:
    raw, _, query = history
    up = raw[slo.UP][0]["values"]
    if damage == "absent":
        raw[slo.UP].clear()
    elif damage == "old":
        del up[:10]
    elif damage == "gap":
        del up[300]
    elif damage == "down":
        up[300] = [up[300][0], "0"]
    elif damage == "metric":
        del raw[slo.FAST][0]["values"][300]
    else:
        raw[slo.REQUESTS] *= slo.MAX_SERIES + 1
    report = slo.evaluate(query, END)
    assert {row["status"] for row in report["slos"].values()} == {"inconclusive"}
    if damage in {"absent", "old", "gap", "down"}:
        assert report["missing_intervals"]
    if damage == "cardinality":
        assert report["series"]["requests"] == slo.MAX_SERIES + 1


def test_prometheus_http_query(monkeypatch: pytest.MonkeyPatch) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            request = urlsplit(self.path)
            if request.path != "/api/v1/query" or parse_qs(request.query)["time"] != [
                str(END)
            ]:
                self.send_error(400)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(
                b'{"status":"success","data":{"resultType":"matrix","result":[]}}'
            )

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            assert slo.prometheus_query(url, f"{slo.UP}[7d]", END, "matrix") == []
            monkeypatch.setattr(slo, "MAX_RESPONSE_BYTES", 20)
            with pytest.raises(ValueError, match="size limit"):
                slo.prometheus_query(url, f"{slo.UP}[7d]", END, "matrix")
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("selector", [slo.REQUESTS, slo.DURATION, slo.FAST])
def test_absent_metric_family(
    history: tuple[dict, dict, Callable], selector: str
) -> None:
    raw, _, query = history
    raw[selector].clear()
    assert all(
        result["status"] == "inconclusive" and result["denominator"] is None
        for result in slo.evaluate(query, END)["slos"].values()
    )


def test_missing_scrape_within_gap_tolerance(
    history: tuple[dict, dict, Callable],
) -> None:
    raw, _, query = history
    up = raw[slo.UP][0]["values"]
    up[301] = [up[301][0] - 7.5, "1"]
    del up[300]
    assert "scrape count" in slo.evaluate(query, END)["slos"]["without_5xx"]["reason"]


def test_late_series_without_baseline(history: tuple[dict, dict, Callable]) -> None:
    raw, _, query = history
    for selector in (slo.REQUESTS, slo.DURATION, slo.FAST):
        del raw[selector][0]["values"][:10]
    assert "no baseline" in slo.evaluate(query, END)["slos"]["without_5xx"]["reason"]


def test_mismatched_denominators(history: tuple[dict, dict, Callable]) -> None:
    _, aggregates, query = history
    aggregates[slo.DURATION] = 1001
    assert (
        "denominators disagree"
        in slo.evaluate(query, END)["slos"]["within_1s"]["reason"]
    )


def test_bucket_reset_without_count_reset(history: tuple[dict, dict, Callable]) -> None:
    raw, _, query = history
    bucket = raw[slo.FAST][0]["values"]
    bucket[300] = [bucket[300][0], "0"]
    assert "bucket change" in slo.evaluate(query, END)["slos"]["within_1s"]["reason"]


def test_cardinality_at_limit(
    history: tuple[dict, dict, Callable], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, query = history
    monkeypatch.setattr(slo, "MAX_SERIES", 1)
    assert slo.evaluate(query, END)["slos"]["without_5xx"]["status"] == "met"


@pytest.mark.parametrize("good, objective", [(995, 0.995), (950, 0.95)])
def test_exact_limits(good: float, objective: float) -> None:
    assert slo.classify(good, 1000, objective, observed=1000)["status"] == "met"
    assert (
        slo.classify(good - 0.000001, 1000, objective, observed=1000)["status"]
        == "violated"
    )
    assert (
        slo.classify(good, 999.999999, objective, observed=999)["status"]
        == "inconclusive"
    )
    assert slo.classify(good, 1000, objective, observed=999)["status"] == "inconclusive"
