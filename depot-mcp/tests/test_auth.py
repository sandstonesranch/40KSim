"""Bearer middleware behaviour, exercised through the assembled ASGI app."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
import pytest
from conftest import serve_loopback

from depot_mcp import auth, server

if TYPE_CHECKING:
    from collections.abc import Iterator

    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
    from starlette.applications import Starlette
    from starlette.types import ASGIApp


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> httpx.AsyncClient:
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "sekrit")
    transport = httpx.ASGITransport(app=server.build_app())
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def _stub_wrapped_app() -> Starlette:
    # ASGITransport doesn't run the MCP session lifespan, so exercise the
    # middleware around a plain inner route instead of the real MCP app.
    from starlette.applications import Starlette
    from starlette.middleware import Middleware
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def ok(request: object) -> JSONResponse:
        return JSONResponse({"ok": True})

    return Starlette(
        middleware=[Middleware(auth.BearerAuthMiddleware)],
        routes=[Route("/mcp", ok, methods=["POST"])],
    )


async def _post(app: ASGIApp, token: str | None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        return await c.post("/mcp", json={}, headers=headers)


async def test_missing_token_rejected(client: httpx.AsyncClient) -> None:
    r = await client.post("/mcp", json={})
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


async def test_wrong_token_rejected(client: httpx.AsyncClient) -> None:
    r = await client.post("/mcp", json={}, headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


async def test_non_ascii_token_rejected_not_500(client: httpx.AsyncClient) -> None:
    # Starlette decodes header bytes as latin-1, so raw bytes >= 0x80 survive as
    # non-ASCII str. The .encode() on both sides of compare_digest makes them bytes,
    # but the UTF-8 encoding of the latin-1 chars won't match the expected token.
    headers = httpx.Headers([(b"authorization", b"Bearer caf\xe9")])
    r = await client.post("/mcp", json={}, headers=headers)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


async def test_valid_token_passes_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "sekrit")
    r = await _post(_stub_wrapped_app(), "sekrit")
    assert r.status_code == 200


async def test_lowercase_bearer_scheme_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Auth-scheme is case-insensitive per RFC 7235.
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "sekrit")
    transport = httpx.ASGITransport(app=_stub_wrapped_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.post("/mcp", json={}, headers={"Authorization": "bearer sekrit"})
    assert r.status_code == 200


async def test_unauth_mode_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    # Neither MCP_AUTH_TOKEN nor MCP_OIDC_ISSUER set — trusted-network mode, no header required.
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "")
    monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", "")
    r = await _post(_stub_wrapped_app(), None)
    assert r.status_code == 200


# ── OIDC JWT auth (real RSA keypair, real JWKS over HTTP) ──

TEST_ISSUER = "https://idp.test"


@pytest.fixture(scope="module")
def jwks_server() -> Iterator[tuple[RSAPrivateKey, str]]:
    """Local HTTP server serving a real JWKS for a freshly generated RSA key."""
    import json
    from http.server import BaseHTTPRequestHandler

    import jwt as pyjwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = pyjwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    pub.update({"kid": "test-key", "alg": "RS256", "use": "sig"})
    body = json.dumps({"keys": [pub]}).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    with serve_loopback(Handler) as base_url:
        yield private_key, f"{base_url}/jwks"


@pytest.fixture
def _reset_oidc_module_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Resets the module-level JWKS client cache and OIDC cooldown before and after each test."""
    monkeypatch.setattr(auth, "_jwks_client", None)
    monkeypatch.setattr(auth, "_oidc_cooldown_until", None)
    monkeypatch.setattr(auth, "_jwks_last_refresh", None)
    yield
    auth._jwks_client = None
    auth._oidc_cooldown_until = None
    auth._jwks_last_refresh = None


@pytest.fixture
def oidc_configured(
    monkeypatch: pytest.MonkeyPatch,
    jwks_server: tuple[RSAPrivateKey, str],
    _reset_oidc_module_state: None,
) -> Iterator[RSAPrivateKey]:
    private_key, jwks_url = jwks_server
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "")
    monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(auth, "MCP_OIDC_JWKS_URL", jwks_url)
    monkeypatch.setattr(auth, "MCP_OIDC_AUDIENCE", "")
    monkeypatch.setattr(auth, "MCP_PUBLIC_URL", "https://depot.test/mcp")
    yield private_key


def _make_jwt(
    private_key: RSAPrivateKey,
    *,
    iss: str = TEST_ISSUER,
    aud: str | None = None,
    exp_delta: int = 3600,
    kid: str = "test-key",
) -> str:
    import time

    import jwt as pyjwt

    now = int(time.time())
    claims: dict[str, object] = {
        "iss": iss,
        "sub": "tester",
        "iat": now,
        "exp": now + exp_delta,
    }
    if aud:
        claims["aud"] = aud
    return pyjwt.encode(claims, private_key, algorithm="RS256", headers={"kid": kid})


async def test_oidc_valid_jwt_accepted(oidc_configured: RSAPrivateKey) -> None:
    r = await _post(_stub_wrapped_app(), _make_jwt(oidc_configured))
    assert r.status_code == 200


async def test_oidc_lowercase_bearer_scheme_accepted(
    oidc_configured: RSAPrivateKey,
) -> None:
    token = _make_jwt(oidc_configured)
    transport = httpx.ASGITransport(app=_stub_wrapped_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.post("/mcp", json={}, headers={"Authorization": f"bearer {token}"})
    assert r.status_code == 200


async def test_oidc_garbage_token_rejected_with_discovery_header(
    oidc_configured: RSAPrivateKey,
) -> None:
    r = await _post(_stub_wrapped_app(), "not-a-jwt")
    assert r.status_code == 401
    assert (
        r.headers["www-authenticate"]
        == 'Bearer resource_metadata="https://depot.test/.well-known/oauth-protected-resource"'
    )


async def test_oidc_expired_jwt_rejected(oidc_configured: RSAPrivateKey) -> None:
    r = await _post(_stub_wrapped_app(), _make_jwt(oidc_configured, exp_delta=-60))
    assert r.status_code == 401


async def test_oidc_wrong_issuer_rejected(oidc_configured: RSAPrivateKey) -> None:
    r = await _post(
        _stub_wrapped_app(), _make_jwt(oidc_configured, iss="https://evil.test")
    )
    assert r.status_code == 401


async def test_oidc_audience_enforced_when_configured(
    oidc_configured: RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth, "MCP_OIDC_AUDIENCE", "https://depot.test/mcp")
    r = await _post(_stub_wrapped_app(), _make_jwt(oidc_configured))
    assert r.status_code == 401
    r = await _post(
        _stub_wrapped_app(), _make_jwt(oidc_configured, aud="https://depot.test/mcp")
    )
    assert r.status_code == 200


async def test_static_token_still_works_alongside_oidc(
    oidc_configured: RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "sekrit")
    r = await _post(_stub_wrapped_app(), "sekrit")
    assert r.status_code == 200


async def test_oidc_discovery_failure_logs_warning(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    _reset_oidc_module_state: None,
) -> None:
    # Nothing listens on 127.0.0.1:1, so discovery hits a real connection failure.
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "")
    monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", "http://127.0.0.1:1")
    monkeypatch.setattr(auth, "MCP_OIDC_JWKS_URL", "")
    monkeypatch.setattr(auth, "MCP_OIDC_AUDIENCE", "")
    with caplog.at_level("WARNING", logger="depot_mcp"):
        r = await _post(_stub_wrapped_app(), "irrelevant")
    assert r.status_code == 503
    assert "retry-after" in r.headers
    assert any("JWKS/discovery" in rec.message for rec in caplog.records)


async def test_oidc_jwks_fetch_failure_logs_warning(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    jwks_server: tuple[RSAPrivateKey, str],
    _reset_oidc_module_state: None,
) -> None:
    # MCP_OIDC_JWKS_URL set directly (no discovery step) but unreachable — PyJWKClient
    # fetches keys via urllib, not httpx, and wraps the failure as PyJWKClientConnectionError.
    # The token must be a structurally valid JWT so get_signing_key_from_jwt gets past
    # header parsing and actually attempts the (failing) key fetch.
    private_key, _real_jwks_url = jwks_server
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "")
    monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", "https://idp.test")
    monkeypatch.setattr(auth, "MCP_OIDC_JWKS_URL", "http://127.0.0.1:1/jwks")
    monkeypatch.setattr(auth, "MCP_OIDC_AUDIENCE", "")
    with caplog.at_level("WARNING", logger="depot_mcp"):
        r = await _post(_stub_wrapped_app(), _make_jwt(private_key))
    assert r.status_code == 503
    assert "retry-after" in r.headers
    assert any("JWKS/discovery" in rec.message for rec in caplog.records)
    assert not any("token rejected" in rec.message for rec in caplog.records)


async def test_protected_resource_metadata_served_unauthenticated(
    oidc_configured: RSAPrivateKey,
) -> None:
    transport = httpx.ASGITransport(app=server.build_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        for path in (
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-protected-resource/mcp",
        ):
            r = await c.get(path)
            assert r.status_code == 200
            assert r.json() == {
                "resource": "https://depot.test/mcp",
                "authorization_servers": [TEST_ISSUER],
                "bearer_methods_supported": ["header"],
            }


async def test_other_well_known_path_requires_auth(
    oidc_configured: RSAPrivateKey,
) -> None:
    transport = httpx.ASGITransport(app=server.build_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/.well-known/anything-else")
    assert r.status_code == 401


async def test_oidc_hs256_confusion_token_rejected(
    oidc_configured: RSAPrivateKey, caplog: pytest.LogCaptureFixture
) -> None:
    """HS256 token signed with the RSA public key PEM as HMAC secret — the algorithms
    allowlist must reject it regardless of what key material would otherwise verify it.
    Built by hand: PyJWT's own encode() refuses to use a PEM as an HMAC key, but a real
    attacker isn't bound by that."""
    import base64
    import hashlib
    import hmac
    import json
    import time

    from cryptography.hazmat.primitives import serialization

    public_pem = oidc_configured.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    def b64url(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT", "kid": "test-key"}
    payload = {"iss": TEST_ISSUER, "sub": "tester", "iat": now, "exp": now + 3600}
    signing_input = (
        f"{b64url(json.dumps(header).encode())}.{b64url(json.dumps(payload).encode())}"
    )
    signature = hmac.new(public_pem, signing_input.encode(), hashlib.sha256).digest()
    token = f"{signing_input}.{b64url(signature)}"
    with caplog.at_level("INFO", logger="depot_mcp"):
        r = await _post(_stub_wrapped_app(), token)
    assert r.status_code == 401
    # Pins the rejection to the algorithms allowlist, not incidentally to PyJWT
    # refusing an RSA key object as an HMAC secret.
    assert any("InvalidAlgorithmError" in rec.message for rec in caplog.records)


async def test_oidc_cooldown_skips_discovery_after_failure(
    monkeypatch: pytest.MonkeyPatch, _reset_oidc_module_state: None
) -> None:
    from http.server import BaseHTTPRequestHandler

    hits = 0

    class CountingHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nonlocal hits
            hits += 1
            self.send_response(500)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    with serve_loopback(CountingHandler) as base_url:
        monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "")
        # Nothing listens on 127.0.0.1:1 — the first request's discovery fetch fails fast.
        monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", "http://127.0.0.1:1")
        monkeypatch.setattr(auth, "MCP_OIDC_JWKS_URL", "")
        monkeypatch.setattr(auth, "MCP_OIDC_AUDIENCE", "")

        # The request that trips the infra failure gets the same 503 as
        # requests inside the cooldown window — not a token-shaped 401.
        r1 = await _post(_stub_wrapped_app(), "irrelevant")
        assert r1.status_code == 503
        assert "retry-after" in r1.headers

        # Swap in a real, counting server: if the cooldown didn't short-circuit,
        # this second request would hit it.
        monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", base_url)
        r2 = await _post(_stub_wrapped_app(), "irrelevant")
        assert r2.status_code == 503
        assert "retry-after" in r2.headers
        assert hits == 0


class _HitCounter:
    """Mutable request counter a fixture-scoped handler can close over."""

    def __init__(self) -> None:
        self.hits = 0


@pytest.fixture
def counting_jwks_server(
    jwks_server: tuple[RSAPrivateKey, str],
) -> Iterator[tuple[RSAPrivateKey, str, _HitCounter]]:
    """Serves jwks_server's key material over a fresh loopback server, counting GETs."""
    import json
    from http.server import BaseHTTPRequestHandler

    import jwt as pyjwt

    private_key, _ = jwks_server
    pub = pyjwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    pub.update({"kid": "test-key", "alg": "RS256", "use": "sig"})
    body = json.dumps({"keys": [pub]}).encode()
    counter = _HitCounter()

    class CountingJWKSHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            counter.hits += 1
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    with serve_loopback(CountingJWKSHandler) as base_url:
        yield private_key, f"{base_url}/jwks", counter


async def test_unknown_kid_jwks_refetch_rate_limited(
    monkeypatch: pytest.MonkeyPatch,
    counting_jwks_server: tuple[RSAPrivateKey, str, _HitCounter],
    _reset_oidc_module_state: None,
) -> None:
    private_key, jwks_url, counter = counting_jwks_server
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "")
    monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(auth, "MCP_OIDC_JWKS_URL", jwks_url)
    monkeypatch.setattr(auth, "MCP_OIDC_AUDIENCE", "")

    # Cold cache: one initial fetch plus the one allowed unknown-kid refresh.
    r = await _post(_stub_wrapped_app(), _make_jwt(private_key, kid="rogue-1"))
    assert r.status_code == 401
    assert counter.hits == 2

    # Second unknown kid inside the interval: rejected without any fetch.
    r = await _post(_stub_wrapped_app(), _make_jwt(private_key, kid="rogue-2"))
    assert r.status_code == 401
    assert counter.hits == 2

    # Rate limiting never arms the cooldown, and known-kid auth still works.
    assert auth._oidc_cooldown_until is None
    r = await _post(_stub_wrapped_app(), _make_jwt(private_key))
    assert r.status_code == 200
    assert counter.hits == 2


async def test_unknown_kid_jwks_refetch_allowed_after_interval(
    monkeypatch: pytest.MonkeyPatch,
    counting_jwks_server: tuple[RSAPrivateKey, str, _HitCounter],
    _reset_oidc_module_state: None,
) -> None:
    import time

    private_key, jwks_url, counter = counting_jwks_server
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "")
    monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", TEST_ISSUER)
    monkeypatch.setattr(auth, "MCP_OIDC_JWKS_URL", jwks_url)
    monkeypatch.setattr(auth, "MCP_OIDC_AUDIENCE", "")

    # Cold cache: one initial fetch plus the one allowed unknown-kid refresh.
    r = await _post(_stub_wrapped_app(), _make_jwt(private_key, kid="rogue-1"))
    assert r.status_code == 401
    assert counter.hits == 2

    # Still inside the interval: no extra hit.
    r = await _post(_stub_wrapped_app(), _make_jwt(private_key, kid="rogue-2"))
    assert r.status_code == 401
    assert counter.hits == 2

    # Backdate the last-refresh stamp past the interval, no sleeping required.
    assert auth._jwks_last_refresh is not None
    monkeypatch.setattr(
        auth,
        "_jwks_last_refresh",
        time.monotonic() - auth._JWKS_REFRESH_MIN_INTERVAL - 1,
    )

    # Interval elapsed: exactly one more refetch is allowed.
    r = await _post(_stub_wrapped_app(), _make_jwt(private_key, kid="rogue-3"))
    assert r.status_code == 401
    assert counter.hits == 3


async def test_www_authenticate_falls_back_without_public_url(
    oidc_configured: RSAPrivateKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth, "MCP_PUBLIC_URL", "")
    r = await _post(_stub_wrapped_app(), "not-a-jwt")
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


async def test_protected_resource_metadata_404_without_oidc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "")
    monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", "")
    monkeypatch.setattr(auth, "MCP_PUBLIC_URL", "")
    transport = httpx.ASGITransport(app=server.build_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/.well-known/oauth-protected-resource")
    assert r.status_code == 404


async def test_oidc_verify_records_duration_histogram(
    oidc_configured: RSAPrivateKey,
) -> None:
    r = await _post(_stub_wrapped_app(), _make_jwt(oidc_configured))
    assert r.status_code == 200
    transport = httpx.ASGITransport(app=server.build_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        metrics_r = await c.get("/metrics")
    assert "depot_mcp_oidc_verify_duration_seconds" in metrics_r.text
    assert 'result="ok"' in metrics_r.text
