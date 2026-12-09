"""Server-side storage for active games.

The client sends a game_id and the action it wants with its player token; the server
applies that action to the copy of the state stored here.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import secrets
import string
import threading
import time
import uuid
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Protocol, runtime_checkable

# Games are kept in memory, so cap how many exist and drop ones nobody has used.
MAX_ACTIVE_GAMES = 500
GAME_IDLE_TIMEOUT_SECONDS = 6 * 60 * 60
PERSIST_DEBOUNCE_MS = 100

COMBAT_STAGES = ("hit", "wound", "save")
TOKEN_LOG_PREFIX_LENGTH = 6
DEFAULT_PLAYER_NAMES = {1: "Player 1", 2: "Player 2"}
logger = logging.getLogger(__name__)


class DuplicateDisplayName(ValueError):
    """Both players in a game would have the same display name."""


def token_prefix(token: str | None) -> str:
    """The only part of a player token that may appear in logs."""
    if not token:
        return "<none>"
    return f"{token[:TOKEN_LOG_PREFIX_LENGTH]}…"


@dataclass
class PendingCombat:
    """An attack whose dice have been rolled but whose damage is not applied yet.

    Dice are revealed one stage at a time so a player cannot see the save rolls
    before deciding whether to re-roll their hits.
    """

    attacker_id: str
    target_id: str
    attacker_team: int
    target_team: int
    is_melee: bool
    result: dict[str, Any]
    revealed_stage: str = "hit"
    rerolled_stages: set[str] = field(default_factory=set)


@dataclass
class GameSession:
    game_id: str
    state: dict[str, Any]
    player_factions: dict[int, str]
    join_code: str = ""
    player_2_joined: bool = False
    game_configured: bool = False
    # Each seat's display name, stored and saved alongside its token in player_tokens.
    player_names: dict[int, str] = field(default_factory=lambda: dict(DEFAULT_PLAYER_NAMES))
    player_tokens: dict[int, str] = field(default_factory=dict)
    lock: threading.RLock = field(default_factory=threading.RLock)
    last_used: float = field(default_factory=time.monotonic)
    pending_combat: PendingCombat | None = None
    roll_off: dict[str, Any] | None = None
    deployment_order_chosen: bool = False
    # Per-turn bookkeeping that is not part of the shared GameState schema.
    advance_rolls: dict[str, int | None] = field(default_factory=dict)
    model_move_origins: dict[str, dict[str, tuple[float, float, float]]] = field(default_factory=dict)
    melee_attackers: set[str] = field(default_factory=set)
    charged_units: set[str] = field(default_factory=set)
    charge_rolls: dict[str, list[int]] = field(default_factory=dict)
    heroic_interventions: set[str] = field(default_factory=set)
    # Raised by one for every broadcast, so clients can drop out-of-order messages and
    # the server can refuse actions made against an old view of the game.
    state_version: int = 0
    # Set by the store that owns this game so its token index follows every new token.
    # Not saved: it is wiring, not game data.
    token_listener: Callable[[GameSession, str | None, str], None] | None = field(
        default=None, repr=False, compare=False,
    )

    def _token_changed(self, old_token: str | None, new_token: str) -> None:
        if self.token_listener is not None:
            self.token_listener(self, old_token, new_token)

    def next_state_version(self) -> int:
        """Advance and return the version for a new broadcast. Call it under the lock."""
        self.state_version += 1
        return self.state_version

    def issue_player_token(self, player_id: int) -> str:
        """Give the player a new 43-character token, replacing any old one."""
        old_token = self.player_tokens.get(player_id)
        token = secrets.token_urlsafe(32)
        self.player_tokens[player_id] = token
        self._token_changed(old_token, token)
        logger.info(
            "Issued player token %s for game %s player %s",
            token_prefix(token), self.game_id, player_id,
        )
        return token

    def set_player_display_name(self, player_id: int, display_name: str | None) -> str:
        """Name a seat, or give it its default name ("Player 1" / "Player 2") when no
        name is given. Two players in one game may not share a name, ignoring case.

        Player 2's seat only counts once someone has joined it.
        """
        name = (display_name or "").strip() or DEFAULT_PLAYER_NAMES[player_id]
        other_id = 3 - player_id
        other_is_seated = other_id == 1 or self.player_2_joined
        other_name = self.player_names.get(other_id)
        if other_is_seated and other_name is not None and other_name.casefold() == name.casefold():
            raise DuplicateDisplayName(name)
        self.player_names[player_id] = name
        return name

    def display_names(self) -> dict[str, str]:
        """Both seats' names, keyed "1" and "2" as they appear in JSON."""
        return {
            str(player_id): self.player_names.get(player_id, default)
            for player_id, default in DEFAULT_PLAYER_NAMES.items()
        }

    def rotate_player_token(self, player_id: int) -> str:
        """Replace the player's token. The old one stops working at once."""
        old_token = self.player_tokens.get(player_id)
        if not old_token:
            raise KeyError(player_id)
        token = secrets.token_urlsafe(32)
        self.player_tokens[player_id] = token
        self._token_changed(old_token, token)
        logger.info(
            "Rotated player token for game %s player %s: %s replaced by %s",
            self.game_id, player_id, token_prefix(old_token), token_prefix(token),
        )
        return token

    def state_copy(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    def reset_turn_tracking(self) -> None:
        self.advance_rolls.clear()
        self.model_move_origins.clear()
        self.melee_attackers.clear()
        self.charged_units.clear()
        self.charge_rolls.clear()
        self.heroic_interventions.clear()


class GameNotFound(KeyError):
    pass


SESSION_BACKEND_ENV = "SESSION_BACKEND"
REDIS_URL_ENV = "REDIS_URL"
DEFAULT_REDIS_URL = "redis://localhost:6379/0"
REDIS_KEY_PREFIX = "vox"


@runtime_checkable
class SessionStore(Protocol):
    """Where active games live. api.py only talks to this interface.

    Live games are always held in memory (each has its own lock, and WebSockets hang
    off it); the backend decides where they are saved so they survive a restart.
    """

    def __len__(self) -> int: ...

    def __contains__(self, game_id: object) -> bool: ...

    def create(
        self,
        state: dict[str, Any],
        player_factions: dict[int, str],
        player_names: dict[int, str] | None = None,
    ) -> GameSession: ...

    def get(self, game_id: str) -> GameSession: ...

    def get_by_join_code(self, join_code: str) -> GameSession: ...

    def use(self, game_id: str) -> AbstractContextManager[GameSession]: ...

    def game_id_for_token(self, token: str) -> str | None: ...

    def persist(self, *game_ids: str) -> None: ...

    def clear(self) -> None: ...

    async def start_persistence(self) -> None: ...

    async def stop_persistence(self) -> None: ...


class _CachedSessionStore:
    """Live games in memory, saved by a debounced background task.

    Subclasses say where saves go by implementing _persistence_enabled, _persist_sync
    (a save made before the background task starts) and _flush (one background save).
    """

    def __init__(
        self,
        max_games: int = MAX_ACTIVE_GAMES,
        idle_timeout: float = GAME_IDLE_TIMEOUT_SECONDS,
    ) -> None:
        self._games: dict[str, GameSession] = {}
        self._join_codes: dict[str, str] = {}
        # token -> game_id, kept exact by each session's token_listener.
        self._token_index: dict[str, str] = {}
        # What changed since the last save, for backends that save game by game.
        self._dirty_ids: set[str] = set()
        self._dirty_all = False
        self._removed: dict[str, set[str]] = {}
        self._lock = threading.RLock()
        self._persist_lock = threading.Lock()
        self._persistence_scheduler_lock = threading.Lock()
        self._persistence_loop: asyncio.AbstractEventLoop | None = None
        self._persistence_event: asyncio.Event | None = None
        self._persistence_task: asyncio.Task[None] | None = None
        self._persistence_stopping = False
        self._persistence_dirty = False
        self.max_games = max_games
        self.idle_timeout = idle_timeout

    # -- backend hooks ---------------------------------------------------------------

    def _persistence_enabled(self) -> bool:
        raise NotImplementedError

    def _persist_sync(self) -> None:
        """Save now, from the calling thread; used before the background task runs."""
        raise NotImplementedError

    async def _flush(self) -> None:
        """One background save."""
        raise NotImplementedError

    async def _on_start(self) -> None:
        """Runs once when the app starts, before the background task."""

    async def _on_stop(self) -> None:
        """Runs once after the final background save."""

    # -- the store -------------------------------------------------------------------

    def __len__(self) -> int:
        return len(self._games)

    def __contains__(self, game_id: object) -> bool:
        return game_id in self._games

    def create(
        self,
        state: dict[str, Any],
        player_factions: dict[int, str],
        player_names: dict[int, str] | None = None,
    ) -> GameSession:
        with self._lock:
            self._evict(time.monotonic())
            if len(self._games) >= self.max_games:
                oldest = min(self._games.values(), key=lambda game: game.last_used)
                self._forget(oldest.game_id)
            join_code = self._new_join_code()
            session = GameSession(
                game_id=uuid.uuid4().hex,
                state=copy.deepcopy(state),
                player_factions=dict(player_factions),
                join_code=join_code,
                player_names={
                    player_id: (player_names or {}).get(player_id) or default
                    for player_id, default in DEFAULT_PLAYER_NAMES.items()
                },
            )
            self._adopt(session)
            session.issue_player_token(1)
        self.persist(session.game_id)
        return session

    def get(self, game_id: str) -> GameSession:
        with self._lock:
            evicted = self._evict(time.monotonic())
            session = self._games.get(game_id)
            if session is not None:
                session.last_used = time.monotonic()
        if evicted:
            self.persist()
        if session is None:
            raise GameNotFound(game_id)
        return session

    def get_by_join_code(self, join_code: str) -> GameSession:
        normalized_code = join_code.upper()
        with self._lock:
            evicted = self._evict(time.monotonic())
            game_id = self._join_codes.get(normalized_code)
        if evicted:
            self.persist()
        if game_id is None:
            raise GameNotFound(normalized_code)
        return self.get(game_id)

    def game_id_for_token(self, token: str) -> str | None:
        """The game a player token belongs to, in O(1). It does not authenticate:
        the caller still compares the token against that game's seats."""
        with self._lock:
            return self._token_index.get(token)

    @contextmanager
    def use(self, game_id: str) -> Iterator[GameSession]:
        """Hold a game's lock so two requests cannot change it at the same time."""
        session = self.get(game_id)
        with session.lock:
            yield session

    def clear(self) -> None:
        with self._lock:
            for game_id in list(self._games):
                self._forget(game_id)
        self.persist()

    # -- bookkeeping -------------------------------------------------------------------

    def _adopt(self, session: GameSession) -> None:
        """Start tracking a game. Call with self._lock held."""
        self._games[session.game_id] = session
        self._join_codes[session.join_code] = session.game_id
        session.token_listener = self._on_token_changed
        for token in session.player_tokens.values():
            if token:
                self._token_index[token] = session.game_id

    def _forget(self, game_id: str) -> None:
        """Stop tracking a game and remember to delete its saved copy. Call with the lock."""
        session = self._games.pop(game_id, None)
        if session is None:
            return
        self._join_codes.pop(session.join_code, None)
        session.token_listener = None
        tokens = {token for token in session.player_tokens.values() if token}
        for token in tokens:
            if self._token_index.get(token) == game_id:
                del self._token_index[token]
        self._removed.setdefault(game_id, set()).update(tokens)
        self._dirty_ids.discard(game_id)

    def _on_token_changed(self, session: GameSession, old_token: str | None, new_token: str) -> None:
        with self._lock:
            if session.game_id not in self._games:
                return
            if old_token and self._token_index.get(old_token) == session.game_id:
                del self._token_index[old_token]
            self._token_index[new_token] = session.game_id

    def _install(self, sessions: Iterable[GameSession], *, replace: bool = True) -> None:
        """Track restored games (no save is scheduled). replace drops what is in memory
        first; otherwise games already in memory win over their saved copies."""
        with self._lock:
            if replace:
                self._games.clear()
                self._join_codes.clear()
                self._token_index.clear()
            for session in sessions:
                if session.game_id in self._games or session.join_code in self._join_codes:
                    continue
                self._adopt(session)

    def _restore(
        self,
        serialized_sessions: Iterable[tuple[str, Any]],
        *,
        strict: bool,
        source: str,
    ) -> tuple[list[GameSession], set[str], bool]:
        """Turn saved games back into sessions, dropping idle and credential-less ones.

        Each item is (label, saved game). Returns (kept, ids dropped, any legacy game
        dropped). strict raises on a bad game; otherwise it is logged and skipped.
        """
        restored: dict[str, GameSession] = {}
        join_codes: set[str] = set()
        dropped: set[str] = set()
        discarded_legacy_session = False
        now_wall = time.time()
        now_monotonic = time.monotonic()
        for label, serialized in serialized_sessions:
            try:
                if not isinstance(serialized, dict):
                    raise TypeError("not an object")
                session = self._deserialize_session(serialized, now_wall, now_monotonic)
            except (KeyError, TypeError, ValueError) as error:
                if strict:
                    raise RuntimeError(f"Invalid session at {label} in {source}.") from error
                logger.exception("Skipping an unreadable saved game at %s in %s.", label, source)
                continue
            age = max(0.0, now_monotonic - session.last_used)
            if age > self.idle_timeout:
                dropped.add(session.game_id)
                continue
            if not session.player_tokens.get(1):
                logger.warning(
                    "Discarding a persisted game session without Player 1 credentials."
                )
                discarded_legacy_session = True
                dropped.add(session.game_id)
                continue
            if session.game_id in restored or session.join_code in join_codes:
                if strict:
                    raise RuntimeError(f"Duplicate game id or join code in {source}.")
                logger.error("Skipping a duplicate saved game at %s in %s.", label, source)
                continue
            restored[session.game_id] = session
            join_codes.add(session.join_code)

        kept = list(restored.values())
        if len(kept) > self.max_games:
            kept.sort(key=lambda session: session.last_used, reverse=True)
            dropped.update(session.game_id for session in kept[self.max_games:])
            kept = kept[:self.max_games]
        return kept, dropped, discarded_legacy_session

    # -- background saving -------------------------------------------------------------

    async def start_persistence(self) -> None:
        loop = asyncio.get_running_loop()
        with self._persistence_scheduler_lock:
            if self._persistence_task is not None and not self._persistence_task.done():
                if self._persistence_loop is not loop:
                    raise RuntimeError("Game persistence is already running on another event loop.")
                return
        await self._on_start()
        with self._persistence_scheduler_lock:
            event = asyncio.Event()
            self._persistence_loop = loop
            self._persistence_event = event
            self._persistence_stopping = False
            # Anything changed before startup and not saved then is saved now.
            self._persistence_dirty = self._unsaved_at_start()
            self._persistence_task = loop.create_task(self._persistence_worker(event))
            if self._persistence_dirty:
                event.set()

    async def stop_persistence(self) -> None:
        with self._persistence_scheduler_lock:
            task = self._persistence_task
            loop = self._persistence_loop
            event = self._persistence_event
            if task is None or loop is None or event is None:
                return
            self._persistence_stopping = True
        loop.call_soon_threadsafe(event.set)
        await task
        with self._persistence_scheduler_lock:
            if self._persistence_task is task:
                self._persistence_task = None
                self._persistence_loop = None
                self._persistence_event = None
                self._persistence_stopping = False
                self._persistence_dirty = False
        await self._on_stop()

    def _unsaved_at_start(self) -> bool:
        with self._lock:
            return self._dirty_all or bool(self._dirty_ids) or bool(self._removed)

    def persist(self, *game_ids: str) -> None:
        """Schedule a debounced background save, or save immediately before startup.

        Name the games that changed; with none named, every game is saved. (The JSON
        backend always rewrites its whole file; Redis writes only what changed.)
        """
        if not self._persistence_enabled():
            return
        with self._lock:
            if game_ids:
                self._dirty_ids.update(game_ids)
            else:
                self._dirty_all = True
        with self._persistence_scheduler_lock:
            loop = self._persistence_loop
            event = self._persistence_event
            task = self._persistence_task
            if loop is not None and event is not None and task is not None and not task.done():
                self._persistence_dirty = True
                try:
                    loop.call_soon_threadsafe(event.set)
                except RuntimeError:
                    logger.exception("Could not schedule the active game persistence task.")
                else:
                    return
        self._persist_sync()

    async def _persistence_worker(self, event: asyncio.Event) -> None:
        loop = asyncio.get_running_loop()
        interval = PERSIST_DEBOUNCE_MS / 1000
        last_write = loop.time() - interval
        while True:
            await event.wait()
            event.clear()
            with self._persistence_scheduler_lock:
                stopping = self._persistence_stopping
                dirty = self._persistence_dirty
            if stopping and not dirty:
                return

            while not stopping:
                try:
                    await asyncio.wait_for(event.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass
                with self._persistence_scheduler_lock:
                    stopping = self._persistence_stopping
                    dirty = self._persistence_dirty
                if stopping:
                    break
                if event.is_set():
                    event.clear()
                    continue
                remaining = interval - (loop.time() - last_write)
                if remaining > 0:
                    try:
                        await asyncio.wait_for(event.wait(), timeout=remaining)
                    except asyncio.TimeoutError:
                        pass
                    with self._persistence_scheduler_lock:
                        stopping = self._persistence_stopping
                    if stopping:
                        break
                    if event.is_set():
                        event.clear()
                        continue
                break

            with self._persistence_scheduler_lock:
                dirty = self._persistence_dirty
                self._persistence_dirty = False
            if dirty:
                try:
                    await self._flush()
                except Exception:
                    logger.exception("Could not persist active game sessions.")
                    with self._persistence_scheduler_lock:
                        retry = not self._persistence_stopping
                        if retry:
                            self._persistence_dirty = True
                    if retry:
                        loop.call_later(interval, event.set)
                last_write = loop.time()
            with self._persistence_scheduler_lock:
                if self._persistence_stopping and not self._persistence_dirty:
                    return

    def _take_changes(self) -> tuple[list[GameSession], dict[str, set[str]]]:
        """Claim what changed since the last save: (games to write, games to delete
        with their tokens). Hand them back with _return_changes if the save fails."""
        with self._lock:
            ids = set(self._games) if self._dirty_all else self._dirty_ids & set(self._games)
            removed = {game_id: set(tokens) for game_id, tokens in self._removed.items()}
            self._dirty_all = False
            self._dirty_ids.clear()
            self._removed.clear()
            return [self._games[game_id] for game_id in ids], removed

    def _return_changes(self, sessions: list[GameSession], removed: dict[str, set[str]]) -> None:
        with self._lock:
            self._dirty_ids.update(session.game_id for session in sessions)
            for game_id, tokens in removed.items():
                if game_id not in self._games:
                    self._removed.setdefault(game_id, set()).update(tokens)

    @staticmethod
    def _serialize_session(session: GameSession) -> dict[str, Any]:
        with session.lock:
            pending = session.pending_combat
            return {
                "game_id": session.game_id,
                "state": session.state_copy(),
                "player_factions": session.player_factions,
                "join_code": session.join_code,
                "player_2_joined": session.player_2_joined,
                "game_configured": session.game_configured,
                "player_names": session.player_names,
                "player_tokens": session.player_tokens,
                "last_used_at": time.time() - max(0.0, time.monotonic() - session.last_used),
                "pending_combat": None if pending is None else {
                    "attacker_id": pending.attacker_id,
                    "target_id": pending.target_id,
                    "attacker_team": pending.attacker_team,
                    "target_team": pending.target_team,
                    "is_melee": pending.is_melee,
                    "result": pending.result,
                    "revealed_stage": pending.revealed_stage,
                    "rerolled_stages": sorted(pending.rerolled_stages),
                },
                "roll_off": session.roll_off,
                "deployment_order_chosen": session.deployment_order_chosen,
                "advance_rolls": session.advance_rolls,
                "model_move_origins": {
                    unit_id: {model_id: list(origin) for model_id, origin in origins.items()}
                    for unit_id, origins in session.model_move_origins.items()
                },
                "melee_attackers": sorted(session.melee_attackers),
                "charged_units": sorted(session.charged_units),
                "charge_rolls": session.charge_rolls,
                "heroic_interventions": sorted(session.heroic_interventions),
                "state_version": session.state_version,
            }

    @staticmethod
    def _deserialize_session(
        serialized: dict[str, Any],
        now_wall: float,
        now_monotonic: float,
    ) -> GameSession:
        last_used_at = float(serialized.get("last_used_at", now_wall))
        age = max(0.0, now_wall - last_used_at)
        raw_pending = serialized.get("pending_combat")
        pending = None
        if raw_pending is not None:
            pending = PendingCombat(
                attacker_id=str(raw_pending["attacker_id"]),
                target_id=str(raw_pending["target_id"]),
                attacker_team=int(raw_pending["attacker_team"]),
                target_team=int(raw_pending["target_team"]),
                is_melee=bool(raw_pending["is_melee"]),
                result=copy.deepcopy(raw_pending["result"]),
                revealed_stage=str(raw_pending.get("revealed_stage", "hit")),
                rerolled_stages=set(raw_pending.get("rerolled_stages", [])),
            )
        session = GameSession(
            game_id=str(serialized["game_id"]),
            state=copy.deepcopy(serialized["state"]),
            player_factions={
                int(player_id): str(faction)
                for player_id, faction in serialized.get("player_factions", {}).items()
            },
            join_code=str(serialized["join_code"]),
            player_2_joined=bool(serialized.get("player_2_joined", False)),
            game_configured=bool(serialized.get("game_configured", False)),
            player_names={
                int(player_id): str(name)
                for player_id, name in serialized.get(
                    "player_names",
                    {str(key): value for key, value in DEFAULT_PLAYER_NAMES.items()},
                ).items()
            },
            player_tokens={
                int(player_id): str(token)
                for player_id, token in serialized.get("player_tokens", {}).items()
            },
            last_used=now_monotonic - age,
            pending_combat=pending,
            roll_off=copy.deepcopy(serialized.get("roll_off")),
            deployment_order_chosen=bool(serialized.get("deployment_order_chosen", False)),
            advance_rolls={
                str(unit_id): None if roll is None else int(roll)
                for unit_id, roll in serialized.get("advance_rolls", {}).items()
            },
            model_move_origins={
                str(unit_id): {
                    str(model_id): tuple(float(value) for value in origin)
                    for model_id, origin in origins.items()
                }
                for unit_id, origins in serialized.get("model_move_origins", {}).items()
            },
            melee_attackers=set(serialized.get("melee_attackers", [])),
            charged_units=set(serialized.get("charged_units", [])),
            charge_rolls={
                str(unit_id): [int(roll) for roll in rolls]
                for unit_id, rolls in serialized.get("charge_rolls", {}).items()
            },
            heroic_interventions=set(serialized.get("heroic_interventions", [])),
            state_version=int(serialized.get("state_version", 0)),
        )
        return session

    def _evict(self, now: float) -> bool:
        expired = [
            game_id
            for game_id, game in self._games.items()
            if now - game.last_used > self.idle_timeout
        ]
        for game_id in expired:
            self._forget(game_id)
        return bool(expired)

    def _new_join_code(self) -> str:
        alphabet = string.ascii_uppercase + string.digits
        while True:
            code = "".join(secrets.choice(alphabet) for _ in range(6))
            if code not in self._join_codes:
                return code


class JsonSessionStore(_CachedSessionStore):
    """Saves every active game to one JSON file. The default, for local development."""

    def __init__(
        self,
        max_games: int = MAX_ACTIVE_GAMES,
        idle_timeout: float = GAME_IDLE_TIMEOUT_SECONDS,
        persistence_path: Path | str | None = None,
    ) -> None:
        super().__init__(max_games, idle_timeout)
        self.persistence_path = Path(persistence_path) if persistence_path is not None else None
        self.load()

    def _persistence_enabled(self) -> bool:
        return self.persistence_path is not None

    def _persist_sync(self) -> None:
        self._persist_now()

    def _unsaved_at_start(self) -> bool:
        # Saves made before startup were written synchronously; nothing is owed.
        self._take_changes()
        return False

    async def _flush(self) -> None:
        # The file always holds every game, so the change sets are only cleared.
        self._take_changes()
        await asyncio.to_thread(self._persist_now)

    def _persist_now(self) -> None:
        """Atomically save all active sessions, including credentials and turn-local data."""
        path = self.persistence_path
        if path is None:
            return
        with self._persist_lock:
            with self._lock:
                sessions = list(self._games.values())
            payload = {
                "version": 1,
                "sessions": [self._serialize_session(session) for session in sessions],
            }
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = path.with_name(f"{path.name}.tmp")
            try:
                with temporary_path.open("w", encoding="utf-8") as file:
                    json.dump(payload, file, ensure_ascii=True, separators=(",", ":"))
                    file.flush()
                    os.fsync(file.fileno())
                os.replace(temporary_path, path)
            except OSError:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise

    def load(self) -> int:
        """Restore sessions and quarantine malformed JSON without preventing startup."""
        path = self.persistence_path
        if path is None or not path.exists():
            return 0
        try:
            with path.open(encoding="utf-8") as file:
                payload = json.load(file)
        except (json.JSONDecodeError, UnicodeDecodeError):
            logger.exception("Could not parse active game sessions from %s.", path)
            self._install([])
            quarantined_path = path.with_name(
                f"{path.stem}.corrupt.{time.time_ns()}{path.suffix}"
            )
            try:
                os.replace(path, quarantined_path)
            except OSError:
                logger.exception("Could not quarantine corrupt game sessions at %s.", path)
            return 0
        except OSError as error:
            raise RuntimeError(f"Could not load active game sessions from {path}.") from error
        if not isinstance(payload, dict) or payload.get("version") != 1:
            raise RuntimeError(f"Unsupported active game session file format: {path}.")
        serialized_sessions = payload.get("sessions")
        if not isinstance(serialized_sessions, list):
            raise RuntimeError(f"Active game session file has no session list: {path}.")

        restored, _, discarded_legacy_session = self._restore(
            ((f"index {index}", serialized) for index, serialized in enumerate(serialized_sessions)),
            strict=True,
            source=str(path),
        )
        self._install(restored)
        if discarded_legacy_session:
            self.persist()
        return len(restored)


# The original name; existing code and tests use it for the JSON store.
GameStore = JsonSessionStore


def redis_game_key(game_id: str, prefix: str = REDIS_KEY_PREFIX) -> str:
    return f"{prefix}:game:{game_id}"


def redis_player_key(token: str, prefix: str = REDIS_KEY_PREFIX) -> str:
    return f"{prefix}:player:{token}"


class RedisSessionStore(_CachedSessionStore):
    """Saves each active game to Redis with the async client.

    vox:game:{game_id}  -> the game, in exactly the schema of one entry in the JSON
                           file's "sessions" list (so either backend can load it)
    vox:player:{token}  -> game_id, for O(1) token lookups

    Both expire after the idle timeout, refreshed on every save. Games are loaded when
    the app starts; while it runs they are served from memory and written behind.
    """

    def __init__(
        self,
        url: str = DEFAULT_REDIS_URL,
        *,
        client: Any = None,
        key_prefix: str = REDIS_KEY_PREFIX,
        max_games: int = MAX_ACTIVE_GAMES,
        idle_timeout: float = GAME_IDLE_TIMEOUT_SECONDS,
    ) -> None:
        super().__init__(max_games, idle_timeout)
        self.url = url
        self.key_prefix = key_prefix
        self._client = client
        self._owns_client = client is None
        # The tokens last written to Redis for each game, so replaced ones are deleted.
        self._saved_tokens: dict[str, set[str]] = {}

    def _persistence_enabled(self) -> bool:
        return True

    def _persist_sync(self) -> None:
        # The async client only runs on the app's event loop. Changes made before it
        # starts stay marked and are written as soon as it does.
        pass

    def _redis(self) -> Any:
        if self._client is None:
            from redis.asyncio import Redis

            self._client = Redis.from_url(self.url, decode_responses=True)
        return self._client

    def _ttl_seconds(self) -> int:
        return max(1, int(self.idle_timeout))

    async def _on_start(self) -> None:
        await self.load()

    async def _on_stop(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def load(self) -> int:
        """Restore every saved game. Unreadable ones are logged and skipped."""
        client = self._redis()
        keys = [key async for key in client.scan_iter(match=redis_game_key("*", self.key_prefix), count=500)]
        values = await client.mget(keys) if keys else []
        saved: list[tuple[str, Any]] = []
        for key, raw in zip(keys, values):
            if raw is None:  # expired between SCAN and MGET
                continue
            try:
                saved.append((key, json.loads(raw)))
            except (json.JSONDecodeError, TypeError):
                logger.exception("Skipping an unreadable saved game at %s.", key)
        restored, dropped, _ = self._restore(saved, strict=False, source="Redis")
        # Loading runs at startup; anything created before it is newer than Redis.
        self._install(restored, replace=False)
        with self._lock:
            restored = [session for session in restored if self._games.get(session.game_id) is session]
        dropped_tokens = {
            game_id: {str(token) for token in (data.get("player_tokens") or {}).values() if token}
            for _, data in saved
            if isinstance(data, dict) and (game_id := data.get("game_id")) in dropped
        }
        with self._lock:
            self._saved_tokens = {
                session.game_id: {token for token in session.player_tokens.values() if token}
                for session in restored
            }
            for game_id in dropped:
                self._removed.setdefault(game_id, set()).update(dropped_tokens.get(game_id, set()))
        return len(restored)

    async def _flush(self) -> None:
        sessions, removed = self._take_changes()
        if not sessions and not removed:
            return
        try:
            # Serializing takes each game's lock, which request threads hold; keep it
            # off the event loop.
            payloads = await asyncio.to_thread(
                lambda: [self._serialize_session(session) for session in sessions]
            )
            await self._write(payloads, removed)
        except Exception:
            self._return_changes(sessions, removed)
            raise

    async def _write(self, payloads: list[dict[str, Any]], removed: Mapping[str, set[str]]) -> None:
        ttl = self._ttl_seconds()
        prefix = self.key_prefix
        written: dict[str, set[str]] = {}
        pipeline = self._redis().pipeline(transaction=True)
        for payload in payloads:
            game_id = payload["game_id"]
            tokens = {token for token in payload["player_tokens"].values() if token}
            for stale_token in self._saved_tokens.get(game_id, set()) - tokens:
                pipeline.delete(redis_player_key(stale_token, prefix))
            pipeline.set(
                redis_game_key(game_id, prefix),
                json.dumps(payload, ensure_ascii=True, separators=(",", ":")),
                ex=ttl,
            )
            for token in tokens:
                pipeline.set(redis_player_key(token, prefix), game_id, ex=ttl)
            written[game_id] = tokens
        for game_id, tokens in removed.items():
            stale = tokens | self._saved_tokens.get(game_id, set())
            pipeline.delete(
                redis_game_key(game_id, prefix),
                *(redis_player_key(token, prefix) for token in stale),
            )
        await pipeline.execute()
        with self._lock:
            self._saved_tokens.update(written)
            for game_id in removed:
                if game_id not in self._games:
                    self._saved_tokens.pop(game_id, None)


def create_session_store(
    json_path: Path | str | None,
    environ: Mapping[str, str] | None = None,
) -> SessionStore:
    """Pick the backend from SESSION_BACKEND=json|redis (default json).
    Redis connects to REDIS_URL (default redis://localhost:6379/0) when the app starts."""
    env = os.environ if environ is None else environ
    backend = (env.get(SESSION_BACKEND_ENV) or "json").strip().lower()
    if backend == "json":
        return JsonSessionStore(persistence_path=json_path)
    if backend == "redis":
        url = env.get(REDIS_URL_ENV) or DEFAULT_REDIS_URL
        logger.info("Active games are saved to Redis.")
        return RedisSessionStore(url)
    raise ValueError(f"{SESSION_BACKEND_ENV} must be 'json' or 'redis', not {backend!r}.")


def redact_combat_result(pending: PendingCombat) -> dict[str, Any]:
    """Return the attack with dice from stages the player has not reached yet hidden."""
    result = copy.deepcopy(pending.result)
    revealed = COMBAT_STAGES.index(pending.revealed_stage)
    hidden_by_stage = {
        "wound": {
            "wound_rolls": [], "wound_results": [], "wounds": 0, "lethal_wounds": 0,
            "devastating_wounds": 0,
        },
        "save": {
            "save_rolls": [], "save_results": [], "failed_saves": 0, "damage_rolls": [],
            "damage_values": [], "applied_damage_values": [], "damage": 0,
            "mortal_wounds": 0, "mortal_damage": 0, "mortal_wound_dice": [],
            "fnp_rolls": [], "fnp_results": [], "log": "",
            "target_current_wounds": None,
            "damage_by_unit": {}, "save_allocation": [], "save_targets": [],
        },
    }
    # A volley keeps each weapon's dice too; hide those the same way.
    for item in [result, *result.get("weapon_results", [])]:
        for stage, hidden in hidden_by_stage.items():
            if COMBAT_STAGES.index(stage) > revealed:
                item.update(copy.deepcopy(hidden))
    result["revealed_stage"] = pending.revealed_stage
    return result
