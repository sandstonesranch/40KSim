"""Server-side storage for active games.

The client never sends game state. It sends a game_id and the action it wants, and the
server applies that action to the copy of the state stored here.
"""
from __future__ import annotations

import copy
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

# Games are kept in memory, so cap how many exist and drop ones nobody has used.
MAX_ACTIVE_GAMES = 500
GAME_IDLE_TIMEOUT_SECONDS = 6 * 60 * 60

COMBAT_STAGES = ("hit", "wound", "save")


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
    overwatch_fired: set[str] = field(default_factory=set)
    heroic_interventions: set[str] = field(default_factory=set)

    def state_copy(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    def reset_turn_tracking(self) -> None:
        self.advance_rolls.clear()
        self.model_move_origins.clear()
        self.melee_attackers.clear()
        self.charged_units.clear()
        self.charge_rolls.clear()
        self.overwatch_fired.clear()
        self.heroic_interventions.clear()


class GameNotFound(KeyError):
    pass


class GameStore:
    def __init__(
        self,
        max_games: int = MAX_ACTIVE_GAMES,
        idle_timeout: float = GAME_IDLE_TIMEOUT_SECONDS,
    ) -> None:
        self._games: dict[str, GameSession] = {}
        self._lock = threading.Lock()
        self.max_games = max_games
        self.idle_timeout = idle_timeout

    def __len__(self) -> int:
        return len(self._games)

    def __contains__(self, game_id: object) -> bool:
        return game_id in self._games

    def create(self, state: dict[str, Any], player_factions: dict[int, str]) -> GameSession:
        session = GameSession(
            game_id=uuid.uuid4().hex,
            state=copy.deepcopy(state),
            player_factions=dict(player_factions),
        )
        with self._lock:
            self._evict(time.monotonic())
            if len(self._games) >= self.max_games:
                oldest = min(self._games.values(), key=lambda game: game.last_used)
                del self._games[oldest.game_id]
            self._games[session.game_id] = session
        return session

    def get(self, game_id: str) -> GameSession:
        with self._lock:
            self._evict(time.monotonic())
            session = self._games.get(game_id)
            if session is None:
                raise GameNotFound(game_id)
            session.last_used = time.monotonic()
            return session

    @contextmanager
    def use(self, game_id: str) -> Iterator[GameSession]:
        """Hold a game's lock so two requests cannot change it at the same time."""
        session = self.get(game_id)
        with session.lock:
            yield session

    def clear(self) -> None:
        with self._lock:
            self._games.clear()

    def _evict(self, now: float) -> None:
        expired = [
            game_id
            for game_id, game in self._games.items()
            if now - game.last_used > self.idle_timeout
        ]
        for game_id in expired:
            del self._games[game_id]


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
        },
    }
    # A volley keeps each weapon's dice too; hide those the same way.
    for item in [result, *result.get("weapon_results", [])]:
        for stage, hidden in hidden_by_stage.items():
            if COMBAT_STAGES.index(stage) > revealed:
                item.update(copy.deepcopy(hidden))
    result["revealed_stage"] = pending.revealed_stage
    return result
