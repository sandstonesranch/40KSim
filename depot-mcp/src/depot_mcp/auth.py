"""Bearer auth middleware — static token and/or OIDC JWT validation."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import threading
import time
from urllib.parse import urlsplit

import httpx
import jwt
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from depot_mcp import metrics

logger = logging.getLogger("depot_mcp")

MCP_AUTH_TOKEN = os.environ.get("MCP_AUTH_TOKEN", "")

MCP_OIDC_ISSUER = os.environ.get("MCP_OIDC_ISSUER", "")
MCP_OIDC_JWKS_URL = os.environ.get("MCP_OIDC_JWKS_URL", "")
MCP_OIDC_AUDIENCE = os.environ.get("MCP_OIDC_AUDIENCE", "")
MCP_PUBLIC_URL = os.environ.get("MCP_PUBLIC_URL", "")

_jwks_client: jwt.PyJWKClient | None = None
_jwks_client_lock = threading.Lock()

_OIDC_COOLDOWN_SECONDS = 60.0
_oidc_cooldown_lock = threading.Lock()
_oidc_cooldown_until: float | None = None

_JWKS_REFRESH_MIN_INTERVAL = 30.0
_jwks_last_refresh: float | None = None
_jwks_refresh_lock = threading.Lock()

_OIDC_LEEWAY_SECONDS = 30


class OIDCCooldownError(Exception):
    """Raised when OIDC verification cannot be attempted: an infra failure just
    occurred, or its cooldown is still active."""

    def __init__(self, retry_after: int) -> None:
        self.retry_after = retry_after
        super().__init__()


def _oidc_issuer() -> str:
    """Read-time normalisation so a trailing slash can't split discovery from jwt.decode(issuer=...)."""
    return MCP_OIDC_ISSUER.rstrip("/")


def _get_jwks_client() -> jwt.PyJWKClient:
    global _jwks_client
    with _jwks_client_lock:
        if _jwks_client is not None:
            return _jwks_client
    # Discovery runs outside the lock: holding it across the blocking httpx.get
    # serialised every concurrent verifier behind one 3s probe (and hid a
    # freshly-armed cooldown from threads already waiting). Concurrent cold-start
    # threads now probe in parallel and fail together; last assignment wins.
    url = MCP_OIDC_JWKS_URL
    if not url:
        resp = httpx.get(
            f"{_oidc_issuer()}/.well-known/openid-configuration",
            timeout=3.0,
            follow_redirects=True,
        )
        resp.raise_for_status()
        url = str(resp.json()["jwks_uri"])
    client = jwt.PyJWKClient(url, timeout=3.0)
    with _jwks_client_lock:
        if _jwks_client is None:
            _jwks_client = client
        return _jwks_client


def _signing_key_for(token: str) -> jwt.PyJWK:
    """Like PyJWKClient.get_signing_key_from_jwt, but rate-limits the unknown-kid
    refetch so attacker-minted kids can't drive JWKS fetches at the IdP."""
    global _jwks_last_refresh
    client = _get_jwks_client()
    kid = jwt.get_unverified_header(token).get("kid", "")
    key = client.match_kid(client.get_signing_keys(), kid)
    if key is None:
        with _jwks_refresh_lock:
            now = time.monotonic()
            if (
                _jwks_last_refresh is not None
                and now - _jwks_last_refresh < _JWKS_REFRESH_MIN_INTERVAL
            ):
                raise jwt.PyJWKClientError(
                    f"kid {kid!r} not in cached JWKS; refresh rate-limited"
                )
            _jwks_last_refresh = now
        key = client.match_kid(client.get_signing_keys(refresh=True), kid)
        if key is None:
            raise jwt.PyJWKClientError(f"no signing key matches kid {kid!r}")
    return key


def _verify_oidc_token(token: str) -> bool:
    """Validate signature/issuer/expiry (and audience when configured) against the IdP's JWKS."""
    global _oidc_cooldown_until
    start = time.monotonic()
    result_label = "rejected"
    try:
        with _oidc_cooldown_lock:
            now = time.monotonic()
            if _oidc_cooldown_until is not None:
                if now < _oidc_cooldown_until:
                    result_label = "cooldown"
                    raise OIDCCooldownError(int(_oidc_cooldown_until - now) + 1)
                _oidc_cooldown_until = None
        try:
            key = _signing_key_for(token)
            jwt.decode(
                token,
                key.key,
                algorithms=["RS256", "ES256", "EdDSA"],
                issuer=_oidc_issuer(),
                audience=MCP_OIDC_AUDIENCE or None,
                leeway=_OIDC_LEEWAY_SECONDS,
                options={"verify_aud": bool(MCP_OIDC_AUDIENCE)},
            )
            # No eager cooldown clear: a cached-key success proves nothing about
            # IdP reachability, and clearing here would wipe a cooldown a
            # concurrent thread just armed on a real infra failure. Expiry (the
            # check above) is the only thing that lifts a cooldown.
            result_label = "ok"
            return True
        except (
            httpx.HTTPError,
            jwt.PyJWKClientConnectionError,
            json.JSONDecodeError,
            KeyError,
        ) as e:
            # json.JSONDecodeError/KeyError come from OIDC infrastructure (discovery or
            # JWKS fetch returning malformed JSON) — a bad/malicious token triggers
            # PyJWTErrors, which fall through to the catch-all below.
            with _oidc_cooldown_lock:
                _oidc_cooldown_until = time.monotonic() + _OIDC_COOLDOWN_SECONDS
            logger.warning(
                "OIDC JWKS/discovery request failed: %s: %s", type(e).__name__, e
            )
            result_label = "infra_error"
            raise OIDCCooldownError(int(_OIDC_COOLDOWN_SECONDS)) from e
        except Exception as e:
            logger.info("OIDC token rejected: %s: %s", type(e).__name__, e)
            return False
    finally:
        metrics.OIDC_VERIFY_DURATION.labels(result=result_label).observe(
            time.monotonic() - start
        )


WELL_KNOWN_PATHS = frozenset(
    {
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
    }
)

AUTH_BYPASS_PATHS = WELL_KNOWN_PATHS | frozenset({"/metrics"})


class BearerAuthMiddleware(BaseHTTPMiddleware):
    """Static-token and/or OIDC-JWT bearer auth. Neither configured = no auth (trusted networks only)."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        if request.url.path in AUTH_BYPASS_PATHS:
            return await call_next(request)
        if not MCP_AUTH_TOKEN and not MCP_OIDC_ISSUER:
            return await call_next(request)
        # Auth-scheme is case-insensitive (RFC 7235); the credential is not.
        scheme, _, credential = request.headers.get("authorization", "").partition(" ")
        bearer = scheme.lower() == "bearer" and bool(credential)
        if (
            MCP_AUTH_TOKEN
            and bearer
            and secrets.compare_digest(credential.encode(), MCP_AUTH_TOKEN.encode())
        ):
            return await call_next(request)
        if MCP_OIDC_ISSUER and bearer:
            try:
                if await asyncio.to_thread(_verify_oidc_token, credential):
                    return await call_next(request)
            except OIDCCooldownError as e:
                return JSONResponse(
                    {"error": "temporarily unavailable"},
                    status_code=503,
                    headers={"Retry-After": str(e.retry_after)},
                )
        headers = {"WWW-Authenticate": "Bearer"}
        if MCP_OIDC_ISSUER and MCP_PUBLIC_URL:
            parts = urlsplit(MCP_PUBLIC_URL)
            authority = parts.hostname or ""
            if parts.port:
                authority = f"{authority}:{parts.port}"
            headers["WWW-Authenticate"] = (
                f'Bearer resource_metadata="{parts.scheme}://{authority}'
                '/.well-known/oauth-protected-resource"'
            )
        return JSONResponse({"error": "unauthorized"}, status_code=401, headers=headers)


async def protected_resource_metadata(request: Request) -> Response:
    """RFC 9728 metadata — how OAuth clients discover the authorization server."""
    if not (MCP_OIDC_ISSUER and MCP_PUBLIC_URL):
        return JSONResponse({"error": "not found"}, status_code=404)
    return JSONResponse(
        {
            "resource": MCP_PUBLIC_URL,
            "authorization_servers": [_oidc_issuer()],
            "bearer_methods_supported": ["header"],
        }
    )
