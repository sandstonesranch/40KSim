"""Tool tests against a committed subset of real depot CLI output."""

from __future__ import annotations

import asyncio
from collections.abc import MutableMapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from conftest import serve_loopback

from depot_mcp import auth, server
from depot_mcp.data import DepotData
from depot_mcp.server import strip_html

if TYPE_CHECKING:
    from collections.abc import Iterator

DATA_DIR = Path(__file__).parent / "data"


@pytest.fixture(autouse=True)
def local_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "_data", DepotData(data_dir=str(DATA_DIR)))


def test_strip_html_separates_list_items() -> None:
    text = strip_html("<ul><li>alpha</li><li>beta</li></ul> tail")
    assert "alphabeta" not in text
    lines = text.splitlines()
    assert lines[0] == "alpha"
    assert lines[1].startswith("beta")


def test_strip_html_no_blank_line_after_br_before_list() -> None:
    text = strip_html("intro: <br><ul><li>one</li><li>two</li></ul>")
    assert "\n\n" not in text


def test_strip_html_br_and_paragraph_boundaries_become_newlines() -> None:
    assert strip_html("a<br>b") == "a\nb"
    assert strip_html("<p>a</p><p>b</p>") == "a\nb"


def test_strip_html_unescapes_entities() -> None:
    assert strip_html("Tyranids &amp; Custodes") == "Tyranids & Custodes"


def test_strip_html_recurses_into_lists_and_dicts() -> None:
    value = {"a": ["<b>x</b>", {"b": "<li>y</li><li>z</li>"}]}
    result = strip_html(value)
    assert result == {"a": ["x", {"b": "y\nz"}]}


def test_strip_html_passes_through_non_strings() -> None:
    assert strip_html(42) == 42
    assert strip_html(None) is None
    assert strip_html(True) is True


async def test_list_factions() -> None:
    factions = await server.list_factions()
    assert {f["slug"] for f in factions} == {"tyranids", "adeptus-custodes"}
    assert all(f["datasheets"] > 0 for f in factions)


async def test_search_datasheets_all_factions() -> None:
    matches = (await server.search_datasheets("a"))["results"]
    assert {m["faction"] for m in matches} == {"tyranids", "adeptus-custodes"}


async def test_search_datasheets_faction_filter() -> None:
    matches = (await server.search_datasheets("barb", faction="tyranids"))["results"]
    names = {m["name"] for m in matches}
    assert "Barbgaunts" in names
    assert all(m["faction"] == "tyranids" for m in matches)


async def test_search_datasheets_accepts_faction_name_and_id() -> None:
    by_name = (await server.search_datasheets("aleya", faction="Adeptus Custodes"))[
        "results"
    ]
    by_id = (await server.search_datasheets("aleya", faction="AC"))["results"]
    assert by_name and by_name == by_id


async def test_search_datasheets_cap_truncates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "SEARCH_RESULT_CAP", 1)
    response = await server.search_datasheets("a")
    assert len(response["results"]) == 1
    assert response["truncated"] is True


async def test_search_datasheets_empty_query_returns_no_results() -> None:
    assert await server.search_datasheets("") == {"results": [], "truncated": False}


async def test_search_datasheets_empty_query_unknown_faction_raises() -> None:
    with pytest.raises(ValueError, match="Unknown faction"):
        await server.search_datasheets("", faction="typo")


async def test_get_datasheet_full_sheet() -> None:
    sheet = await server.get_datasheet("tyranids", "Barbgaunts")
    assert sheet["name"] == "Barbgaunts"
    assert sheet["models"]
    assert sheet["modelCosts"]
    # trimmed: detachment-level data lives in other tools
    assert "stratagems" not in sheet
    assert "detachmentAbilities" not in sheet
    # HTML flattened to plain text
    for ability in sheet["abilities"]:
        assert "<" not in ability["description"]


async def test_get_datasheet_unknown_unit() -> None:
    with pytest.raises(ValueError, match="search_datasheets"):
        await server.get_datasheet("tyranids", "Space Marine")


async def test_unknown_faction_lists_slugs() -> None:
    with pytest.raises(ValueError, match="tyranids"):
        await server.get_datasheet("eldar", "Aleya")


async def test_search_stratagems_core_included() -> None:
    matches = (await server.search_stratagems("insane bravery"))["results"]
    assert any(s["name"] == "INSANE BRAVERY" for s in matches)


async def test_search_stratagems_matches_description_text() -> None:
    response = await server.search_stratagems("leader")
    matches = response["results"]
    assert any(s["name"] == "BATTLEFIELD COMMAND" for s in matches)


async def test_search_stratagems_faction() -> None:
    response = await server.search_stratagems("", faction="tyranids")
    matches = response["results"]
    detachments = {s.get("detachment") for s in matches}
    assert "Core" in detachments
    assert len(detachments) > 1
    assert len(matches) <= server.SEARCH_RESULT_CAP
    assert isinstance(response["truncated"], bool)


async def test_search_stratagems_every_row_has_faction_key() -> None:
    response = await server.search_stratagems("", faction="tyranids")
    matches = response["results"]
    assert matches
    assert all("faction" in s for s in matches)
    core_rows = [s for s in matches if s["detachment"] == "Core"]
    assert core_rows
    assert all(s["faction"] == "core" for s in core_rows)
    assert any(s["faction"] == "tyranids" for s in matches)


async def test_get_detachment_listing_and_lookup() -> None:
    listing = await server.get_detachment("tyranids")
    assert "Assimilation Swarm" in listing["detachments"]
    det = await server.get_detachment("tyranids", "Assimilation Swarm")
    assert det["enhancements"]
    assert det["stratagems"]
    assert det["abilities"]


async def test_get_detachment_unknown_lists_available() -> None:
    with pytest.raises(ValueError, match="Assimilation Swarm"):
        await server.get_detachment("tyranids", "Not A Real Detachment")


async def test_datasheet_lazy_fetch_cached() -> None:
    data = DepotData(data_dir=str(DATA_DIR))
    await data.load()
    faction = data.faction("tyranids")
    assert faction is not None
    first = await data.datasheet(faction, "biovores")
    again = await data.datasheet(faction, "Biovores")
    assert first is again


async def test_load_failure_names_data_source(tmp_path: Path) -> None:
    data = DepotData(data_dir=str(tmp_path))
    with pytest.raises(RuntimeError, match="depot data source failed"):
        await data.load()


def _write_depot(
    tmp_path: Path,
    *,
    index: object,
    core: object = None,
    details: dict[str, object] | None = None,
) -> None:
    import json

    (tmp_path / "index.json").write_text(json.dumps(index))
    (tmp_path / "core-stratagems.json").write_text(
        json.dumps([] if core is None else core)
    )
    for slug, detail in (details or {}).items():
        faction_dir = tmp_path / "factions" / slug
        faction_dir.mkdir(parents=True)
        (faction_dir / "faction.json").write_text(json.dumps(detail))


def _index_entry(slug: str) -> dict[str, str]:
    return {
        "slug": slug,
        "name": slug.title(),
        "id": slug.upper(),
        "path": f"/data/factions/{slug}/faction.json",
    }


_VALID_DETAIL: dict[str, object] = {"datasheets": [], "detachments": []}


async def test_load_rejects_faction_detail_missing_keys(tmp_path: Path) -> None:
    _write_depot(
        tmp_path,
        index=[_index_entry("x")],
        details={"x": {"slug": "x"}},
    )
    data = DepotData(data_dir=str(tmp_path))
    with pytest.raises(RuntimeError, match="detail missing"):
        await data.load()


async def test_load_rejects_malformed_index_before_fetching_details(
    tmp_path: Path,
) -> None:
    # Index entries missing 'path' must hit the curated schema error, not a
    # KeyError from the faction-detail fetch that would otherwise run first.
    _write_depot(tmp_path, index=[{"slug": "x"}])
    data = DepotData(data_dir=str(tmp_path))
    with pytest.raises(RuntimeError, match="index entry missing"):
        await data.load()


async def test_load_rejects_later_index_entry_no_coroutine_leak(
    tmp_path: Path,
    recwarn: pytest.WarningsRecorder,
) -> None:
    # A non-first bad entry must be caught before the gather builds (and leaks)
    # per-entry fetch coroutines. The first entry is valid; the second lacks path.
    _write_depot(
        tmp_path,
        index=[_index_entry("x"), {"slug": "y", "name": "Y", "id": "Y"}],
        details={"x": _VALID_DETAIL},
    )
    data = DepotData(data_dir=str(tmp_path))
    with pytest.raises(RuntimeError, match="index entry missing"):
        await data.load()
    assert not [w for w in recwarn.list if "never awaited" in str(w.message)]


async def test_load_rejects_non_list_core_stratagems(tmp_path: Path) -> None:
    _write_depot(
        tmp_path,
        index=[_index_entry("x")],
        core={"not": "a list"},
        details={"x": _VALID_DETAIL},
    )
    data = DepotData(data_dir=str(tmp_path))
    with pytest.raises(RuntimeError, match="core-stratagems"):
        await data.load()


def test_env_int_rejects_non_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_SEARCH_RESULT_CAP", "-2")
    with pytest.raises(SystemExit, match="positive"):
        server._env_int("MCP_SEARCH_RESULT_CAP", "50")
    monkeypatch.setenv("MCP_SEARCH_RESULT_CAP", "0")
    with pytest.raises(SystemExit, match="positive"):
        server._env_int("MCP_SEARCH_RESULT_CAP", "50")


def test_data_source_requires_exactly_one() -> None:
    with pytest.raises(ValueError):
        DepotData()
    with pytest.raises(ValueError):
        DepotData(url="http://x", data_dir="/y")


# ── DepotData URL mode (real loopback HTTP, no mocks) ──


@pytest.fixture(scope="module")
def http_data_server() -> Iterator[str]:
    """Serves tests/data (whose 'data' dirname matches depot's /data/... paths) over loopback HTTP."""
    import functools
    from http.server import SimpleHTTPRequestHandler

    handler = functools.partial(
        SimpleHTTPRequestHandler, directory=str(DATA_DIR.parent)
    )
    with serve_loopback(handler) as base_url:
        yield base_url


async def test_depotdata_url_mode_load_and_fetch(http_data_server: str) -> None:
    data = DepotData(url=http_data_server)
    await data.load()
    faction = data.faction("tyranids")
    assert faction is not None
    sheet = await data.datasheet(faction, "Barbgaunts")
    assert sheet is not None
    assert sheet["name"] == "Barbgaunts"


async def test_depotdata_url_mode_follows_redirects(http_data_server: str) -> None:
    # http→https-style redirects are near-universal on hosted depots.
    from http.server import BaseHTTPRequestHandler

    target = http_data_server

    class RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(301)
            self.send_header("Location", f"{target}{self.path}")
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    with serve_loopback(RedirectHandler) as base_url:
        data = DepotData(url=base_url)
        try:
            await data.load()
            assert data.faction("tyranids") is not None
        finally:
            await data.aclose()


async def test_depotdata_url_mode_404_wrapped(http_data_server: str) -> None:
    data = DepotData(url=http_data_server)
    with pytest.raises(RuntimeError, match="depot data source failed"):
        await data._get("/data/does-not-exist.json")


async def test_lifespan_closes_data(
    monkeypatch: pytest.MonkeyPatch, http_data_server: str
) -> None:
    data = DepotData(url=http_data_server)
    await data.load()
    assert data._client is not None
    monkeypatch.setattr(server, "_data", data)
    monkeypatch.setattr(auth, "MCP_AUTH_TOKEN", "")
    monkeypatch.setattr(auth, "MCP_OIDC_ISSUER", "")
    app = server.build_app()

    events: asyncio.Queue[MutableMapping[str, Any]] = asyncio.Queue()
    await events.put({"type": "lifespan.startup"})

    async def receive() -> MutableMapping[str, Any]:
        return await events.get()

    async def send(message: MutableMapping[str, Any]) -> None:
        if message["type"] == "lifespan.startup.complete":
            await events.put({"type": "lifespan.shutdown"})

    await app({"type": "lifespan", "asgi": {"version": "3.0"}}, receive, send)
    assert data._client is None


async def test_depotdata_url_mode_invalid_json_wrapped() -> None:
    from http.server import BaseHTTPRequestHandler

    body = b"not json"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    with serve_loopback(Handler) as base_url:
        data = DepotData(url=base_url)
        with pytest.raises(RuntimeError, match="depot data source failed"):
            await data._get("/data/whatever.json")


# ── search_enhancements ──


async def test_search_enhancements_all_factions() -> None:
    response = await server.search_enhancements("aura")
    matches = response["results"]
    assert {m["faction"] for m in matches} == {"tyranids", "adeptus-custodes"}


async def test_search_enhancements_faction_filter() -> None:
    response = await server.search_enhancements("adaptive", faction="tyranids")
    matches = response["results"]
    assert matches
    assert all(m["faction"] == "tyranids" for m in matches)


async def test_search_enhancements_by_description() -> None:
    response = await server.search_enhancements("feel no pain")
    matches = response["results"]
    assert any(m["name"] == "Adaptive Biology" for m in matches)


async def test_search_enhancements_empty_query() -> None:
    response = await server.search_enhancements("")
    assert response["results"]
    assert isinstance(response["truncated"], bool)


async def test_search_enhancements_cap_truncates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(server, "SEARCH_RESULT_CAP", 1)
    response = await server.search_enhancements("")
    assert len(response["results"]) == 1
    assert response["truncated"] is True


async def test_search_enhancements_every_row_has_faction_and_detachment() -> None:
    response = await server.search_enhancements("", faction="tyranids")
    matches = response["results"]
    assert matches
    assert all("faction" in m and "detachment" in m for m in matches)


async def test_search_enhancements_html_stripped() -> None:
    response = await server.search_enhancements("", faction="tyranids")
    for m in response["results"]:
        assert "<" not in m.get("description", "")
