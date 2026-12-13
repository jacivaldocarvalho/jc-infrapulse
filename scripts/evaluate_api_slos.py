"""Evaluate provisional API SLOs against a local Prometheus instance."""

import argparse
import json
import math
import re
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from http.client import HTTPException
from itertools import pairwise
from urllib.parse import urlencode
from urllib.request import urlopen

WINDOW = 7 * 24 * 60 * 60
SCRAPE_INTERVAL = 15
EXPECTED_SCRAPES = WINDOW // SCRAPE_INTERVAL
# At most 128 * 40,320 raw samples per family at the configured cadence.
MAX_SERIES = 128
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
JOB = 'job="infrapulse-api"'
UP = f"up{{{JOB}}}"
REQUESTS = f"http_server_requests_total{{{JOB}}}"
ERRORS = f'http_server_requests_total{{{JOB},status_code=~"5.."}}'
DURATION = f"http_server_request_duration_seconds_count{{{JOB}}}"
FAST = f'http_server_request_duration_seconds_bucket{{{JOB},le="1.0"}}'
type Query = Callable[[str, int, str], list[dict]]
type Key = tuple[str, str, str]


def prometheus_query(url: str, expression: str, end: int, kind: str) -> list[dict]:
    params = urlencode(
        {"query": expression, "time": end, "timeout": "30s", "limit": MAX_SERIES + 1}
    )
    with urlopen(f"{url.rstrip('/')}/api/v1/query?{params}", timeout=35) as response:
        body = response.read(MAX_RESPONSE_BYTES + 1)
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError("Prometheus response exceeds the evaluator size limit")
    payload = json.loads(body)
    if (
        payload["status"] != "success"
        or payload.get("warnings")
        or payload.get("infos")
    ):
        raise ValueError("Prometheus did not return an unqualified result")
    data = payload["data"]
    if data["resultType"] != kind or not isinstance(data["result"], list):
        raise ValueError("Unexpected Prometheus result type")
    return data["result"]


def samples(series: dict, start: int, end: int) -> dict[float, float]:
    points: dict[float, float] = {}
    previous = start
    for timestamp, raw_value in series["values"]:
        value = float(raw_value)
        if not previous < timestamp <= end or not math.isfinite(value) or value < 0:
            raise ValueError("Invalid Prometheus sample")
        points[timestamp] = value
        previous = timestamp
    if not points:
        raise ValueError("Empty Prometheus series")
    return points


def utc(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).isoformat()


def scrape_gaps(points: dict[float, float], start: int, end: int) -> list[list[str]]:
    times = list(points)
    intervals = [
        [utc(left), utc(right)]
        for left, right in zip([start, *times], [*times, end], strict=True)
        if right - left > SCRAPE_INTERVAL * 1.5
    ]
    intervals.extend([utc(ts), utc(ts)] for ts, value in points.items() if value != 1)
    return sorted(intervals)


def metric_series(
    rows: list[dict],
    target: dict[str, str],
    timestamps: list[float],
    start: int,
    end: int,
) -> dict[Key, dict[float, float]]:
    result = {}
    for row in rows:
        labels = {
            key: value
            for key, value in row["metric"].items()
            if key not in {"__name__", "le"}
        }
        method = labels.pop("method")
        route = labels.pop("route")
        status = labels.pop("status_code")
        key = (method, route, status)
        if (
            labels != target
            or key in result
            or not re.fullmatch(r"[1-5][0-9]{2}", status)
        ):
            raise ValueError("Unexpected or duplicate API series labels")
        points = samples(row, start, end)
        # Lazy creation and a previously missing series look alike.
        first = next(iter(points))
        if first != timestamps[0]:
            raise ValueError(f"Request series has no baseline before {utc(first)}")
        expected = timestamps
        for expected_time, observed_time in zip(expected, points):
            if expected_time != observed_time:
                raise ValueError(
                    f"Missing or misaligned request sample at {utc(expected_time)}"
                )
        if list(points) != expected or len(points) < 2:
            raise ValueError(
                f"Incomplete request series from {utc(first)} to {utc(end)}"
            )
        result[key] = points
    return result


def increase(
    query: Query, selector: str, end: int, *, empty_zero: bool = False
) -> float:
    result = query(f"sum(increase({selector}[7d]))", end, "vector")
    if not result and empty_zero:
        return 0.0
    if len(result) != 1:
        raise ValueError("Missing or ambiguous request increase")
    value = float(result[0]["value"][1])
    if not math.isfinite(value) or value < 0:
        raise ValueError("Invalid request increase")
    return value


def validate_buckets(
    requests: dict[Key, dict[float, float]], fast: dict[Key, dict[float, float]]
) -> None:
    if requests.keys() != fast.keys():
        raise ValueError("Request counters and histogram coverage disagree")
    for key, counts in requests.items():
        bucket = fast[key]
        if counts.keys() != bucket.keys() or any(
            bucket[ts] > count for ts, count in counts.items()
        ):
            raise ValueError("Incomplete or inconsistent latency bucket")
        for left, right in pairwise(counts):
            if counts[right] >= counts[left] and not (
                0 <= bucket[right] - bucket[left] <= counts[right] - counts[left]
            ):
                raise ValueError(f"Unreconciled latency bucket change at {utc(right)}")


def classify(good: float, total: float, objective: float, *, observed: float) -> dict:
    if good < 0 or good > total:
        raise ValueError("Request numerator exceeds its denominator")
    fraction = good / total if total else None
    if min(total, observed) < 1000:
        state, reason = "inconclusive", "insufficient sample"
    else:
        threshold = Decimal(str(objective)) * Decimal(str(total))
        state = "met" if Decimal(str(good)) >= threshold else "violated"
        reason = None
    return {
        "status": state,
        "reason": reason,
        "numerator": good,
        "denominator": total,
        "fraction": fraction,
        "objective": objective,
    }


def evaluate(query: Query, end: int) -> dict:
    start = end - WINDOW
    report = {
        "window_start": utc(start),
        "window_end": utc(end),
        "missing_intervals": [],
        "series": {},
        "counter_resets": None,
        "observed_requests": None,
        "slos": {},
    }
    objectives = {"without_5xx": 0.995, "within_1s": 0.95}
    try:
        up = query(f"{UP}[7d]", end, "matrix")
        if len(up) != 1:
            report["missing_intervals"] = [[utc(start), utc(end)]] if not up else []
            raise ValueError("Expected exactly one API scrape target")
        points = samples(up[0], start, end)
        report["missing_intervals"] = scrape_gaps(points, start, end)
        if report["missing_intervals"]:
            raise ValueError("Incomplete API scrape history")
        if len(points) != EXPECTED_SCRAPES:
            raise ValueError("API scrape count does not match the configured cadence")
        target = {
            key: value for key, value in up[0]["metric"].items() if key != "__name__"
        }
        requests = {}
        for name, selector in (
            ("requests", REQUESTS),
            ("duration", DURATION),
            ("fast", FAST),
        ):
            rows = query(f"{selector}[7d]", end, "matrix")
            report["series"][name] = len(rows)
            if len(rows) > MAX_SERIES:
                raise ValueError(f"{name} cardinality exceeds {MAX_SERIES} series")
            if not rows:
                raise ValueError(f"No observed {name} series")
            family = metric_series(rows, target, list(points), start, end)
            del rows
            if name == "requests":
                requests = family
            elif name == "duration" and requests != family:
                raise ValueError("Request counters and histogram counts disagree")
            elif name == "fast":
                validate_buckets(requests, family)
            del family
        resets = 0
        observed = 0.0
        for points in requests.values():
            for left, right in pairwise(points.values()):
                if right < left:
                    resets += 1
                    observed += right
                else:
                    observed += right - left
        report["counter_resets"] = resets
        report["observed_requests"] = observed
        total = increase(query, REQUESTS, end)
        errors = increase(
            query,
            ERRORS,
            end,
            empty_zero=not any(status.startswith("5") for _, _, status in requests),
        )
        duration_total = increase(query, DURATION, end)
        fast_total = increase(query, FAST, end)
        if total != duration_total:
            raise ValueError("Request and duration denominators disagree")
        report["slos"] = {
            "without_5xx": classify(
                total - errors, total, objectives["without_5xx"], observed=observed
            ),
            "within_1s": classify(
                fast_total, duration_total, objectives["within_1s"], observed=observed
            ),
        }
    except (
        OSError,
        HTTPException,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
    ) as error:
        report["slos"] = {
            name: {
                **classify(0, 0, objective, observed=0),
                "numerator": None,
                "denominator": None,
                "reason": str(error),
            }
            for name, objective in objectives.items()
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:9090")
    parser.add_argument("--end", type=int, default=int(datetime.now(UTC).timestamp()))
    args = parser.parse_args()

    def query(expression: str, end: int, kind: str) -> list[dict]:
        return prometheus_query(args.url, expression, end, kind)

    report = evaluate(query, args.end)
    print(json.dumps(report, indent=2, allow_nan=False))
    states = {slo["status"] for slo in report["slos"].values()}
    return 2 if "inconclusive" in states else int("violated" in states)


if __name__ == "__main__":
    raise SystemExit(main())
