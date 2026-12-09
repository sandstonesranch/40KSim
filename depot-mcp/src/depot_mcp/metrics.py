"""Prometheus metrics and instrumentation helpers."""

from __future__ import annotations

import functools
import time
from collections.abc import Awaitable, Callable
from typing import ParamSpec, TypeVar

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from starlette.requests import Request
from starlette.responses import Response

P = ParamSpec("P")
T = TypeVar("T")

# A dedicated registry, not the process-wide default: /metrics is unauthenticated,
# and the default registry would also expose prometheus_client's process/python
# collectors (memory, fds, uptime, interpreter version) beyond our own metrics.
REGISTRY = CollectorRegistry()

REQUESTS = Counter(
    "depot_mcp_requests",
    "Total MCP tool requests",
    ["tool", "status"],
    registry=REGISTRY,
)

REQUEST_DURATION = Histogram(
    "depot_mcp_request_duration_seconds",
    "MCP tool request duration",
    ["tool"],
    registry=REGISTRY,
)

OIDC_VERIFY_DURATION = Histogram(
    "depot_mcp_oidc_verify_duration_seconds",
    "OIDC token verification duration",
    ["result"],
    registry=REGISTRY,
)

DATA_LOAD_DURATION = Histogram(
    "depot_mcp_data_load_duration_seconds",
    "Data source initial load duration",
    registry=REGISTRY,
)

DATASHEET_CACHE_HITS = Counter(
    "depot_mcp_datasheet_cache_hits",
    "Datasheet cache hits",
    registry=REGISTRY,
)

DATASHEET_CACHE_MISSES = Counter(
    "depot_mcp_datasheet_cache_misses",
    "Datasheet cache misses",
    registry=REGISTRY,
)

ERRORS = Counter(
    "depot_mcp_errors",
    "Errors by type",
    ["type"],
    registry=REGISTRY,
)


def track_tool(
    name: str,
) -> Callable[[Callable[P, Awaitable[T]]], Callable[P, Awaitable[T]]]:
    """Decorator that records request count and duration for a tool function."""

    def decorator(fn: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
        @functools.wraps(fn)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            start = time.monotonic()
            try:
                result = await fn(*args, **kwargs)
                REQUESTS.labels(tool=name, status="ok").inc()
                return result
            except Exception:
                REQUESTS.labels(tool=name, status="error").inc()
                raise
            finally:
                REQUEST_DURATION.labels(tool=name).observe(time.monotonic() - start)

        return wrapper

    return decorator


async def metrics_response(request: Request) -> Response:
    """Prometheus exposition format endpoint."""
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
