"""Independent, fixed-target diagnostic probe for the local Compose API."""

import asyncio
import json
import logging
import os
import time
from typing import Literal

import httpcore
from prometheus_client import CollectorRegistry, Counter, Gauge
from pydantic import ValidationError

from app.core.logging import configure_logging
from app.observability.metrics import MetricsServer
from app.schemas.service import ServicePage

TARGET = "http://api:8000/api/v1/services?limit=1"
MAX_BODY_BYTES = 65536
TIMEOUT_SECONDS = 5.0
DEFAULT_INTERVAL_SECONDS = 300
Outcome = Literal["success", "http_failure", "invalid_response", "timeout", "transport_error"]
OUTCOMES: tuple[Outcome, ...] = (
    "success",
    "http_failure",
    "invalid_response",
    "timeout",
    "transport_error",
)
logger = logging.getLogger(__name__)


def probe_interval_seconds() -> int:
    value = int(os.environ.get("FUNCTIONAL_PROBE_INTERVAL_SECONDS", DEFAULT_INTERVAL_SECONDS))
    if not 10 <= value <= 3600:
        raise ValueError("FUNCTIONAL_PROBE_INTERVAL_SECONDS must be between 10 and 3600")
    return value


class ProbeMetrics:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.attempts = Counter(
            "infrapulse_functional_probe_attempts_total",
            "Executed functional probe attempts by observed outcome",
            ("outcome",),
            registry=self.registry,
        )
        self.last_attempt = Gauge(
            "infrapulse_functional_probe_last_attempt_timestamp_seconds",
            "Last completed attempt UTC epoch; zero before first attempt",
            registry=self.registry,
        )
        self.last_success = Gauge(
            "infrapulse_functional_probe_last_success_timestamp_seconds",
            "Last successful attempt UTC epoch; zero before first success",
            registry=self.registry,
        )
        for outcome in OUTCOMES:
            self.attempts.labels(outcome)
        self.last_attempt.set(0)
        self.last_success.set(0)

    def record(self, outcome: Outcome) -> None:
        now = time.time()
        self.attempts.labels(outcome).inc()
        self.last_attempt.set(now)
        if outcome == "success":
            self.last_success.set(now)


def valid_page(body: bytes) -> bool:
    try:
        page = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(page, dict) or set(page) != {"items", "total", "limit", "offset"}:
        return False
    if not isinstance(page["items"], list):
        return False
    if any(type(page[key]) is not int for key in ("total", "limit", "offset")):
        return False
    if not (
        page["total"] >= 0
        and page["limit"] == 1
        and page["offset"] == 0
        and len(page["items"]) <= 1
        and page["total"] >= len(page["items"])
    ):
        return False
    try:
        ServicePage.model_validate(page)
    except ValidationError:
        return False
    return True


async def probe_once() -> Outcome:
    try:
        # A fixed direct connection has no proxy or redirect handling. The outer
        # deadline covers DNS, connect, headers, body, and pool shutdown.
        async with asyncio.timeout(TIMEOUT_SECONDS):
            async with httpcore.AsyncConnectionPool(
                max_connections=1, max_keepalive_connections=0, retries=0, http2=False
            ) as pool:
                async with pool.stream(
                    "GET",
                    TARGET,
                    headers={"Accept": "application/json", "Accept-Encoding": "identity"},
                    extensions={
                        "timeout": {
                            "connect": TIMEOUT_SECONDS,
                            "read": TIMEOUT_SECONDS,
                            "write": TIMEOUT_SECONDS,
                            "pool": TIMEOUT_SECONDS,
                        }
                    },
                ) as response:
                    if response.status != 200:
                        return "http_failure"
                    content_type = next(
                        (
                            value
                            for key, value in response.headers
                            if key.lower() == b"content-type"
                        ),
                        b"",
                    )
                    if content_type.split(b";", 1)[0].strip().lower() != b"application/json":
                        return "invalid_response"
                    chunks: list[bytes] = []
                    size = 0
                    async for chunk in response.aiter_stream():
                        size += len(chunk)
                        if size > MAX_BODY_BYTES:
                            return "invalid_response"
                        chunks.append(chunk)
                    return "success" if valid_page(b"".join(chunks)) else "invalid_response"
    except TimeoutError:
        return "timeout"
    except httpcore.TimeoutException:
        return "timeout"
    except (httpcore.NetworkError, httpcore.ProtocolError, httpcore.ProxyError):
        return "transport_error"


async def run_loop(
    metrics: ProbeMetrics,
    *,
    interval_seconds: int,
    stop: asyncio.Event | None = None,
) -> None:
    while stop is None or not stop.is_set():
        started = time.monotonic()
        outcome = await probe_once()
        metrics.record(outcome)
        logger.info("functional_probe_completed", extra={"outcome": outcome})
        delay = max(0.0, interval_seconds - (time.monotonic() - started))
        if stop is None:
            await asyncio.sleep(delay)
        else:
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
            except TimeoutError:
                pass


async def main() -> None:
    configure_logging("INFO")
    metrics = ProbeMetrics()
    server = MetricsServer(metrics, "0.0.0.0", 9002)
    await server.start()
    try:
        await run_loop(metrics, interval_seconds=probe_interval_seconds())
    finally:
        await server.close()


if __name__ == "__main__":
    asyncio.run(main())
