"""depot-mcp — MCP tools over a depot instance's Warhammer 40k data.

Six read-only tools: list_factions, search_datasheets, get_datasheet,
search_stratagems, get_detachment, search_enhancements. Transport is streamable HTTP with
bearer auth (see depot_mcp.auth); both auth modes empty = no auth,
for trusted-network deployments only.
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Mount, Route
from starlette.types import ASGIApp

from depot_mcp import auth, metrics
from depot_mcp.data import DepotData

logger = logging.getLogger("depot_mcp")

DEPOT_DATA_URL = os.environ.get("DEPOT_DATA_URL", "")
DEPOT_DATA_DIR = os.environ.get("DEPOT_DATA_DIR", "")
MCP_HOST = os.environ.get("MCP_HOST", "127.0.0.1")


def _env_int(name: str, default: str) -> int:
    raw = os.environ.get(name, default)
    try:
        value = int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be an integer, got {raw!r}") from None
    if value < 1:
        raise SystemExit(f"{name} must be a positive integer, got {value}")
    return value


MCP_PORT = _env_int("MCP_PORT", "11437")

SEARCH_RESULT_CAP = _env_int("MCP_SEARCH_RESULT_CAP", "50")

_TAG_RE = re.compile(r"<br\s*/?>|</p>\s*<p>|<li[^>]*>", re.IGNORECASE)
_STRIP_RE = re.compile(r"<[^>]+>")
_BLANK_LINE_RE = re.compile(r"\n\s*\n+")

_data: DepotData | None = None
_load_lock = asyncio.Lock()


async def get_data() -> DepotData:
    global _data
    d = _data
    if d is not None and d.loaded:
        return d
    async with _load_lock:
        if _data is None:
            _data = DepotData(url=DEPOT_DATA_URL, data_dir=DEPOT_DATA_DIR)
        await _data.load()
    return _data


def strip_html(value: Any) -> Any:
    """Recursively flatten HTML fragments in strings to plain text."""
    if isinstance(value, str):
        text = html.unescape(_STRIP_RE.sub("", _TAG_RE.sub("\n", value)))
        return _BLANK_LINE_RE.sub("\n", text).strip()
    if isinstance(value, list):
        return [strip_html(v) for v in value]
    if isinstance(value, dict):
        return {k: strip_html(v) for k, v in value.items()}
    return value


def _truncate(value: str, limit: int = 100) -> str:
    return value if len(value) <= limit else value[:limit] + "..."


def _unknown_faction(data: DepotData, name: str) -> ValueError:
    return ValueError(
        f"Unknown faction {_truncate(name)!r}. "
        f"Valid slugs: {', '.join(data.faction_slugs())}"
    )


def _resolve_faction(data: DepotData, name: str) -> dict[str, Any]:
    faction = data.faction(name)
    if faction is None:
        metrics.ERRORS.labels(type="unknown_faction").inc()
        raise _unknown_faction(data, name)
    return faction


def _sheet_summary(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": entry["name"],
        "slug": entry["slug"],
        "faction": entry["factionSlug"],
        "role": entry["roleLabel"],
        "legends": entry["isLegends"],
    }


mcp = FastMCP(
    name="depot",
    instructions=(
        "Warhammer 40,000 (10th edition) game data from a depot instance: "
        "faction datasheets, unit stats, wargear, stratagems, detachments "
        "and enhancements. Call `list_factions` to discover faction slugs, "
        "`search_datasheets` to find units, then `get_datasheet` for full "
        "rules. Use `get_detachment` / `search_stratagems` / "
        "`search_enhancements` for army-level "
        "rules. All data is read-only."
    ),
    host=MCP_HOST,
    port=MCP_PORT,
    stateless_http=True,
    json_response=True,
)


@mcp.tool(
    title="List factions",
    description=(
        "Return every faction in the dataset with its `slug` (use this in "
        "the other tools), name, datasheet count, detachment count, and "
        "data version. Call this first when you don't know a faction slug."
    ),
)
@metrics.track_tool("list_factions")
async def list_factions() -> list[dict[str, Any]]:
    data = await get_data()
    return [
        {
            "slug": f["slug"],
            "name": f["name"],
            "datasheets": f["datasheetCount"],
            "detachments": f["detachmentCount"],
            "data_version": f["dataVersion"],
        }
        for f in data.factions
    ]


@mcp.tool(
    title="Search datasheets",
    description=(
        "Find units by name substring (case-insensitive), e.g. 'terminator' "
        "or 'tyrant'. Optional `faction` (slug, id, or name) narrows the "
        "search; empty searches all factions. Returns matches with name, "
        "slug, faction, and battlefield role, capped at the configured "
        "limit (default 50) — pass `faction` + `name` to `get_datasheet` "
        "for full rules. If `truncated` is true, narrow the query or add "
        "`faction`."
    ),
)
@metrics.track_tool("search_datasheets")
async def search_datasheets(query: str, faction: str = "") -> dict[str, Any]:
    data = await get_data()
    q = query.strip().lower()
    factions = [_resolve_faction(data, faction)] if faction else data.faction_details()
    if not q:
        return {"results": [], "truncated": False}
    matches = [
        _sheet_summary(entry)
        for f in factions
        for entry in f["datasheets"]
        if q in entry["name"].lower()
    ]
    return {
        "results": matches[:SEARCH_RESULT_CAP],
        "truncated": len(matches) > SEARCH_RESULT_CAP,
    }


@mcp.tool(
    title="Get a datasheet",
    description=(
        "Full rules for one unit: model stats (M/T/Sv/W/Ld/OC), abilities, "
        "wargear and weapon profiles, unit composition, points costs, "
        "keywords, wargear options, and leader attachments. `faction` is a "
        "slug/id/name; `datasheet` is a unit name, slug, or id (exact, "
        "case-insensitive — use `search_datasheets` to find it). Detachment "
        "rules and stratagems are excluded; use `get_detachment` and "
        "`search_stratagems` for those."
    ),
)
@metrics.track_tool("get_datasheet")
async def get_datasheet(faction: str, datasheet: str) -> dict[str, Any]:
    data = await get_data()
    f = _resolve_faction(data, faction)
    sheet = await data.datasheet(f, datasheet)
    if sheet is None:
        metrics.ERRORS.labels(type="unknown_datasheet").inc()
        raise ValueError(
            f"No datasheet {_truncate(datasheet)!r} in faction {f['slug']!r}. "
            "Use search_datasheets to find the exact name."
        )
    trimmed = {
        k: v
        for k, v in sheet.items()
        if k
        not in ("stratagems", "detachmentAbilities", "enhancements", "link", "virtual")
    }
    return cast(dict[str, Any], strip_html(trimmed))


@mcp.tool(
    title="Search stratagems",
    description=(
        "Search stratagems by name, type, phase, or rules text substring "
        "across core stratagems and faction detachments. Optional `faction` "
        "(slug/id/name) limits to one faction's detachments plus core; "
        "empty searches everything. An empty `query` matches all stratagems "
        "in scope, capped at the configured limit (default 50) — if "
        "`truncated` is true, narrow the query or add `faction`. Each "
        'result includes name, CP cost, detachment, faction ("core" for '
        "core stratagems), when it's used (turn/phase), and the full rules "
        "text."
    ),
)
@metrics.track_tool("search_stratagems")
async def search_stratagems(query: str = "", faction: str = "") -> dict[str, Any]:
    data = await get_data()
    q = query.strip().lower()
    factions = [_resolve_faction(data, faction)] if faction else data.faction_details()
    pool: list[dict[str, Any]] = [
        strip_html(dict(s, detachment=s.get("detachment") or "Core", faction="core"))
        for s in data.core_stratagems
    ]
    for f in factions:
        for det in f["detachments"]:
            pool.extend(
                strip_html(dict(s, faction=f["slug"])) for s in det["stratagems"]
            )
    matches = [
        s
        for s in pool
        if q in s["name"].lower()
        or q in s["type"].lower()
        or q in s["phase"].lower()
        or q in s.get("description", "").lower()
    ]
    return {
        "results": matches[:SEARCH_RESULT_CAP],
        "truncated": len(matches) > SEARCH_RESULT_CAP,
    }


@mcp.tool(
    title="Get a detachment",
    description=(
        "Full rules for one detachment of a faction: detachment abilities, "
        "enhancements, and its stratagems. `faction` is a slug/id/name; "
        "`detachment` is the detachment name or slug (case-insensitive). "
        "Omit `detachment` to list the faction's detachment names instead."
    ),
)
@metrics.track_tool("get_detachment")
async def get_detachment(faction: str, detachment: str = "") -> dict[str, Any]:
    data = await get_data()
    f = _resolve_faction(data, faction)
    if not detachment:
        return {
            "faction": f["slug"],
            "detachments": [d["name"] for d in f["detachments"]],
        }
    key = detachment.strip().lower()
    for det in f["detachments"]:
        if key in (det["slug"], det["name"].lower()):
            return cast(dict[str, Any], strip_html(dict(det, faction=f["slug"])))
    names = ", ".join(d["name"] for d in f["detachments"])
    metrics.ERRORS.labels(type="unknown_detachment").inc()
    raise ValueError(
        f"No detachment {_truncate(detachment)!r} in {f['slug']!r}. Available: {names}"
    )


@mcp.tool(
    title="Search enhancements",
    description=(
        "Search detachment enhancements by name or rules text "
        "(case-insensitive substring). Optional `faction` (slug/id/name) "
        "limits to one faction's detachments; empty searches all factions. "
        "An empty `query` matches all enhancements in scope, capped at "
        "the configured limit (default 50) — if `truncated` is true, "
        "narrow the query or add `faction`. Each result includes name, "
        "points cost, flavour text, full rules, detachment name, and "
        "faction slug. Use `get_detachment` for the full detachment "
        "context (abilities, stratagems, all enhancements)."
    ),
)
@metrics.track_tool("search_enhancements")
async def search_enhancements(query: str = "", faction: str = "") -> dict[str, Any]:
    data = await get_data()
    q = query.strip().lower()
    factions = [_resolve_faction(data, faction)] if faction else data.faction_details()
    pool: list[dict[str, Any]] = []
    for f in factions:
        for det in f["detachments"]:
            pool.extend(
                strip_html(dict(enh, faction=f["slug"])) for enh in det["enhancements"]
            )
    matches = [
        enh
        for enh in pool
        if not q or q in enh["name"].lower() or q in enh.get("description", "").lower()
    ]
    return {
        "results": matches[:SEARCH_RESULT_CAP],
        "truncated": len(matches) > SEARCH_RESULT_CAP,
    }


def build_app() -> ASGIApp:
    inner = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with inner.router.lifespan_context(app):
            yield
        if _data is not None:
            await _data.aclose()

    return Starlette(
        middleware=[Middleware(auth.BearerAuthMiddleware)],
        routes=[
            *(
                Route(path, auth.protected_resource_metadata)
                for path in auth.WELL_KNOWN_PATHS
            ),
            Route("/metrics", metrics.metrics_response),
            Mount("/", app=inner),
        ],
        lifespan=lifespan,
    )


_UVICORN_LEVEL_ALIASES = {"WARN": "warning", "FATAL": "critical", "NOTSET": "info"}


def main() -> None:
    import uvicorn

    try:
        DepotData(url=DEPOT_DATA_URL, data_dir=DEPOT_DATA_DIR)
    except ValueError as e:
        raise SystemExit(str(e)) from e

    log_level = os.environ.get("LOG_LEVEL", "INFO")
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    logger.info("depot-mcp starting on %s:%d", MCP_HOST, MCP_PORT)
    if not auth.MCP_AUTH_TOKEN and not auth.MCP_OIDC_ISSUER:
        logger.warning("no MCP_AUTH_TOKEN or MCP_OIDC_ISSUER — running without auth")
    if auth.MCP_OIDC_ISSUER and not auth.MCP_OIDC_AUDIENCE:
        logger.warning(
            "MCP_OIDC_ISSUER set without MCP_OIDC_AUDIENCE — any valid JWT from the "
            "issuer grants access, including tokens minted for other services"
        )
    uvicorn_log_level = _UVICORN_LEVEL_ALIASES.get(log_level.upper(), log_level.lower())
    uvicorn.run(build_app(), host=MCP_HOST, port=MCP_PORT, log_level=uvicorn_log_level)


if __name__ == "__main__":
    main()
