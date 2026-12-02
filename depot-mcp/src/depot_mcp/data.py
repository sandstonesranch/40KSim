"""Load depot's generated JSON from a depot site (HTTP) or a local directory.

depot's CLI writes /data/index.json, /data/factions/<slug>/faction.json,
/data/factions/<slug>/datasheets/<id>.json and /data/core-stratagems.json.
Faction indexes are loaded eagerly (small); full datasheets are fetched
lazily and cached, since they total >100MB across the game.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx

from depot_mcp import metrics

logger = logging.getLogger("depot_mcp")


class DepotData:
    """One data source: either `url` (a depot site) or `data_dir` (CLI output)."""

    def __init__(self, url: str = "", data_dir: str = "") -> None:
        if bool(url) == bool(data_dir):
            raise ValueError("set exactly one of DEPOT_DATA_URL or DEPOT_DATA_DIR")
        self._url = url.rstrip("/")
        self._dir = Path(data_dir) if data_dir else None
        self._client: httpx.AsyncClient | None = None
        self._loaded = False
        self.factions: list[dict[str, Any]] = []
        self.core_stratagems: list[dict[str, Any]] = []
        self._faction_detail: dict[str, dict[str, Any]] = {}
        self._datasheet_cache: dict[str, dict[str, Any]] = {}

    async def _get(self, path: str) -> Any:
        """Fetch a JSON document by its depot path (e.g. /data/index.json)."""
        if self._dir is not None:
            # Sync read is fine here: dir mode is dev/test-only, URL mode is the served path.
            rel = path.removeprefix("/data/")
            file_path = self._dir / rel
            try:
                return json.loads(file_path.read_text())
            except (OSError, json.JSONDecodeError) as e:
                metrics.ERRORS.labels(type="data_load_failed").inc()
                logger.error("data source read failed: %s", file_path, exc_info=True)
                raise RuntimeError("depot data source failed") from e
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0, follow_redirects=True)
        url = f"{self._url}{path}"
        try:
            r = await self._client.get(url)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, json.JSONDecodeError) as e:
            metrics.ERRORS.labels(type="data_load_failed").inc()
            logger.error("data source fetch failed: %s", url, exc_info=True)
            raise RuntimeError("depot data source failed") from e

    @staticmethod
    def _schema_error(message: str) -> RuntimeError:
        metrics.ERRORS.labels(type="data_load_failed").inc()
        return RuntimeError(f"depot data schema: {message}")

    async def load(self) -> None:
        if self._loaded:
            return
        start = time.monotonic()
        self.factions = await self._get("/data/index.json")
        if not isinstance(self.factions, list):
            raise self._schema_error("index.json is not a list")
        # Validate every entry before the gather below dereferences entry["path"]:
        # a later bad entry would otherwise raise an uncurated KeyError and leak
        # the coroutines already built for earlier entries.
        for entry in self.factions:
            if not isinstance(entry, dict) or any(
                key not in entry for key in ("name", "slug", "id", "path")
            ):
                raise self._schema_error(
                    "faction index entry missing name/slug/id/path"
                )
        self.core_stratagems = await self._get("/data/core-stratagems.json")
        if not isinstance(self.core_stratagems, list):
            raise self._schema_error("core-stratagems.json is not a list")
        details = await asyncio.gather(
            *(self._get(entry["path"]) for entry in self.factions)
        )
        for detail in details:
            if not isinstance(detail, dict) or any(
                key not in detail for key in ("datasheets", "detachments")
            ):
                raise self._schema_error(
                    "faction detail missing datasheets/detachments"
                )
        self._faction_detail = {
            entry["slug"]: detail
            for entry, detail in zip(self.factions, details, strict=True)
        }
        self._loaded = True
        metrics.DATA_LOAD_DURATION.observe(time.monotonic() - start)

    @property
    def loaded(self) -> bool:
        return self._loaded

    def faction(self, name: str) -> dict[str, Any] | None:
        """Resolve a faction by slug, id, or name (case-insensitive)."""
        key = name.strip().lower()
        for entry in self.factions:
            if key in (entry["slug"], entry["id"].lower(), entry["name"].lower()):
                return self._faction_detail[entry["slug"]]
        return None

    def faction_slugs(self) -> list[str]:
        return [f["slug"] for f in self.factions]

    def faction_details(self) -> list[dict[str, Any]]:
        return [self._faction_detail[f["slug"]] for f in self.factions]

    async def datasheet(
        self, faction: dict[str, Any], name: str
    ) -> dict[str, Any] | None:
        """Resolve a datasheet within a faction by slug, id, or name; fetch full JSON."""
        key = name.strip().lower()
        for entry in faction["datasheets"]:
            if key in (entry["slug"], entry["id"].lower(), entry["name"].lower()):
                if entry["path"] in self._datasheet_cache:
                    metrics.DATASHEET_CACHE_HITS.inc()
                else:
                    metrics.DATASHEET_CACHE_MISSES.inc()
                    self._datasheet_cache[entry["path"]] = await self._get(
                        entry["path"]
                    )
                return self._datasheet_cache[entry["path"]]
        return None

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
