"""Shared test fixtures and helpers."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from http.server import HTTPServer
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from socketserver import BaseRequestHandler


@contextmanager
def serve_loopback(
    handler_cls: Callable[[Any, Any, Any], BaseRequestHandler],
) -> Iterator[str]:
    """Serves handler_cls on a loopback socket in a daemon thread; yields its base URL."""
    httpd = HTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        httpd.server_close()
