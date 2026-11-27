import asyncio

import httpcore
import pytest
from prometheus_client import generate_latest

from app import functional_probe as probe


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b'{"items":[],"total":0,"limit":1,"offset":0}', True),
        (b'{"items":[],"total":true,"limit":1,"offset":0}', False),
        (b'{"items":{},"total":0,"limit":1,"offset":0}', False),
        (b'{"items":["bad"],"total":1,"limit":1,"offset":0}', False),
        (b'{"items":[],"total":0,"limit":1,"offset":0,"url":"x"}', False),
        (b"not-json", False),
    ],
)
async def test_page_structure(body: bytes, expected: bool) -> None:
    assert probe.valid_page(body) is expected


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status", "body", "headers", "expected"),
    [
        (
            200,
            b'{"items":[],"total":0,"limit":1,"offset":0}',
            b"Content-Type: application/json\r\n",
            "success",
        ),
        (200, b"not-json", b"Content-Type: application/json\r\n", "invalid_response"),
        (200, b"{}", b"Content-Type: text/plain\r\n", "invalid_response"),
        (
            200,
            b"x" * (probe.MAX_BODY_BYTES + 1),
            b"Content-Type: application/json\r\n",
            "invalid_response",
        ),
        (302, b"", b"Location: http://forbidden.invalid/\r\n", "http_failure"),
        (500, b"", b"", "http_failure"),
    ],
)
async def test_http_outcomes(
    monkeypatch: pytest.MonkeyPatch, status: int, body: bytes, headers: bytes, expected: str
) -> None:
    connections = 0

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal connections
        connections += 1
        await reader.readuntil(b"\r\n\r\n")
        writer.write(
            f"HTTP/1.1 {status} Test\r\nContent-Length: {len(body)}\r\n".encode()
            + headers
            + b"\r\n"
            + body
        )
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    try:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setenv("HTTP_PROXY", "http://forbidden.invalid:1234")
        monkeypatch.setattr(probe, "TARGET", f"http://127.0.0.1:{port}/api/v1/services?limit=1")
        assert await probe.probe_once() == expected
        assert connections == 1  # No Location follow-up.
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.anyio
async def test_total_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    async def stall(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.readuntil(b"\r\n\r\n")
            await asyncio.sleep(1)
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(stall, "127.0.0.1", 0)
    try:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(probe, "TARGET", f"http://127.0.0.1:{port}/")
        monkeypatch.setattr(probe, "TIMEOUT_SECONDS", 0.05)
        assert await probe.probe_once() == "timeout"
    finally:
        server.close()
        await server.wait_closed()


def test_fixed_destination_and_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://forbidden.invalid:1234")
    monkeypatch.setenv("FUNCTIONAL_PROBE_TARGET", "http://forbidden.invalid/")
    assert probe.TARGET == "http://api:8000/api/v1/services?limit=1"
    metrics = probe.ProbeMetrics()
    metrics.record("http_failure")
    payload = generate_latest(metrics.registry).decode()
    assert 'outcome="http_failure"' in payload
    assert "forbidden.invalid" not in payload
    assert "service_id" not in payload


def test_probe_interval_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FUNCTIONAL_PROBE_INTERVAL_SECONDS", raising=False)
    assert probe.probe_interval_seconds() == 300
    monkeypatch.setenv("FUNCTIONAL_PROBE_INTERVAL_SECONDS", "30")
    assert probe.probe_interval_seconds() == 30
    for invalid in ("0", "3601", "invalid"):
        monkeypatch.setenv("FUNCTIONAL_PROBE_INTERVAL_SECONDS", invalid)
        with pytest.raises(ValueError):
            probe.probe_interval_seconds()


@pytest.mark.anyio
async def test_transport_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    class TimedOutPool:
        async def __aenter__(self) -> "TimedOutPool":
            raise httpcore.ReadTimeout

        async def __aexit__(self, *args: object) -> None:
            return None

    monkeypatch.setattr(httpcore, "AsyncConnectionPool", lambda **kwargs: TimedOutPool())
    assert await probe.probe_once() == "timeout"
