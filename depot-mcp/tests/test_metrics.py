"""Prometheus /metrics endpoint tests."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from depot_mcp import auth, server
from depot_mcp.data import DepotData

DATA_DIR = Path(__file__).parent / "data"


@pytest.fixture
def unauth_client(monkeypatch: pytest.MonkeyPatch) -> httpx.AsyncClient:
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "")
    monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", "")
    transport = httpx.ASGITransport(app=server.build_app())
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.fixture
def auth_client(monkeypatch: pytest.MonkeyPatch) -> httpx.AsyncClient:
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "sekrit")
    monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", "")
    transport = httpx.ASGITransport(app=server.build_app())
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def test_metrics_endpoint_returns_prometheus_format(
    unauth_client: httpx.AsyncClient,
) -> None:
    r = await unauth_client.get("/metrics")
    assert r.status_code == 200
    assert "text/plain" in r.headers["content-type"]


async def test_metrics_endpoint_unauthenticated_when_auth_configured(
    auth_client: httpx.AsyncClient,
) -> None:
    r = await auth_client.get("/metrics")
    assert r.status_code == 200


async def test_metrics_excludes_default_process_collectors(
    unauth_client: httpx.AsyncClient,
) -> None:
    # A dedicated registry keeps /metrics to our own series — no process memory,
    # fds, or interpreter version leaking from the default collectors.
    r = await unauth_client.get("/metrics")
    assert "depot_mcp_requests" in r.text
    assert "python_info" not in r.text
    assert "process_" not in r.text


@pytest.fixture(autouse=True)
def local_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "_data", DepotData(data_dir=str(DATA_DIR)))


async def test_tool_call_increments_request_counter(
    unauth_client: httpx.AsyncClient,
) -> None:
    await server.list_factions()
    r = await unauth_client.get("/metrics")
    assert r.status_code == 200
    assert "depot_mcp_requests_total" in r.text
    assert 'tool="list_factions"' in r.text
    assert 'status="ok"' in r.text


async def test_tool_error_increments_error_counter(
    unauth_client: httpx.AsyncClient,
) -> None:
    with pytest.raises(ValueError):
        await server.get_datasheet("tyranids", "Not A Unit")
    r = await unauth_client.get("/metrics")
    assert "depot_mcp_errors_total" in r.text
    assert 'type="unknown_datasheet"' in r.text


async def test_request_duration_histogram_recorded(
    unauth_client: httpx.AsyncClient,
) -> None:
    await server.list_factions()
    r = await unauth_client.get("/metrics")
    assert "depot_mcp_request_duration_seconds" in r.text


async def test_datasheet_cache_counters(
    unauth_client: httpx.AsyncClient,
) -> None:
    await server.get_datasheet("tyranids", "Barbgaunts")
    await server.get_datasheet("tyranids", "Barbgaunts")
    r = await unauth_client.get("/metrics")
    assert "depot_mcp_datasheet_cache_misses_total" in r.text
    assert "depot_mcp_datasheet_cache_hits_total" in r.text
