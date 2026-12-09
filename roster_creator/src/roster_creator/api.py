import asyncio
import copy
import hmac
import json
import logging
import math
import os
import random
import re
import threading
from contextlib import asynccontextmanager
from dataclasses import asdict as dataclass_asdict
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Callable, List, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from .mathhammer import Context, Target, expected_damage, profile_from_dataset
from wh40kdc import describe_ability
from wh40kdc.data import option_cap
from wh40kdc.data.normalize import normalize_name
from .validator import (
    Roster,
    RosterEntry,
    WargearSelection,
    compute_points_by_entry,
    detachment_point_limit,
    detachment_points,
    subfaction_faction,
    validate,
)
from .ai.advisor import get_suggestions
from .engine.state import (
    attached_unit_groups,
    resolve_attached_unit_allocation,
    BoardUnit,
    Model,
    ArmyRule,
    ChoiceArmyRule,
    FACTION_RULES,
    FORCE_DISPOSITIONS,
    DEFAULT_PLAYER_1_DISPOSITION,
    DEFAULT_PLAYER_2_DISPOSITION,
    DEFAULT_PRIMARY_MISSION,
    GameState,
    MISSION_DATASET,
    MISSION_MATRIX,
    MISSION_DATA,
    PRIMARY_MISSION_NAMES,
    SECONDARY_MISSION_DECK,
    SYNAPTIC_IMPERATIVES,
    Terrain,
    model_elevation_is_supported,
    apply_damage_by_model_with_fnp,
    apply_devastating_mortal_wounds,
    heroic_intervention_candidates,
    queue_battle_shock_tests,
    record_stratagem_use,
    resolve_battle_shock_tests,
    stratagem_phase_key,
    stratagem_used_this_phase,
    unit_has_keyword,
    unit_is_engaged,
    use_counteroffensive,
    use_crushing_impact,
    use_epic_challenge,
    use_explosives,
    use_heroic_intervention,
    use_rapid_ingress,
    use_smokescreen,
    use_stratagem,
    EPIC_CHALLENGE_BUFF,
    calculate_shooting,
    calculate_shooting_volley,
    combine_weapon_results,
    is_ranged_weapon,
    select_shooting_weapons,
    within_engagement_range,
    check_battle_shock,
    check_line_of_sight,
    advance_fight_pile_in,
    calculate_primary_score,
    calculate_mortal_wounds,
    check_unit_coherency,
    get_active_auras,
    get_closest_model_distance,
    EMPOWER_ADVANCE_CHARGE_BUFF,
    ORDER_BUFFS,
    ORDER_ADVANCE_BONUS,
    FIRST_PLAYER,
    award_pain_token,
    clear_katah_effects,
    katah_move_bonus,
    katah_pile_in_penalty,
    katah_range_bonus,
    use_katah,
    grant_miracle_die,
    issue_order,
    spend_miracle_die,
    spend_pain_tokens,
    get_movement_blocking_terrain,
    get_model_movement_blocking_terrain,
    get_model_count,
    translate_unit_models,
    unit_model_center,
    unit_is_coherent,
    set_model_count,
    complete_fight_activation,
    create_game_from_rosters,
    get_deployment_zones,
    get_objectives_for_map,
    army_rules_for_rosters,
    army_rule_for_faction,
    normalize_army_rule_faction,
    player_has_army_rule,
    register_unit_destruction,
    resolve_destruction_triggers,
    teleport_assault,
    has_infiltrators_keyword,
    is_ork_unit,
    is_within_infiltrator_exclusion_zone,
    refresh_fight_activations,
    resolve_grenade_stratagem,
    resolve_charge,
    resolve_melee,
    roll_damage,
    weapon_keyword_rules,
)
from .mcp_client import MCP_SERVER_DIR, call_mcp_tool
from .game_sessions import (
    COMBAT_STAGES,
    GameNotFound,
    GameSession,
    SessionStore,
    create_session_store,
    DuplicateDisplayName,
    PendingCombat,
    redact_combat_result,
    token_prefix,
)


ASTARTES_CHAPTER_FACTION_IDS = {
    "black-templars",
    "blood-angels",
    "crimson-fists",
    "dark-angels",
    "deathwatch",
    "imperial-fists",
    "iron-hands",
    "raven-guard",
    "salamanders",
    "space-wolves",
    "ultramarines",
    "white-scars",
}

FACTION_SUBFACTIONS = {
    "necrons": (
        "Mephrit",
        "Nephrekh",
        "Nihilakh",
        "Novokh",
        "Sautekh",
        "Szarekhan",
    ),
    "orks": (
        "Bad Moons",
        "Blood Axes",
        "Deathskulls",
        "Evil Sunz",
        "Goffs",
        "Snakebites",
    ),
}

MCP_FACTION_ALIASES = {
    "adeptus-astartes": "space-marines",
    "agents-of-the-imperium": "imperial-agents",
    "black-templars": "space-marines",
    "blood-angels": "space-marines",
    "crimson-fists": "space-marines",
    "dark-angels": "space-marines",
    "deathwatch": "space-marines",
    "imperial-fists": "space-marines",
    "iron-hands": "space-marines",
    "raven-guard": "space-marines",
    "salamanders": "space-marines",
    "space-wolves": "space-marines",
    "ultramarines": "space-marines",
    "white-scars": "space-marines",
}

WEAPON_ABILITIES = {
    "Assault": "This weapon can be shot even if the bearer's unit Advanced this turn.",
    "Rapid Fire": "Add the listed value to the weapon's Attacks when targeting a unit within half range.",
    "Ignores Cover": "The target cannot use the Benefit of Cover against this weapon.",
    "Twin-linked": "Re-roll the Wound roll for attacks made with this weapon.",
    "Pistol": "Can be fired even while within Engagement Range (only at an enemy in that combat).",
    "Torrent": "Attacks hit automatically — no Hit roll is made.",
    "Lethal Hits": "A Critical Hit (unmodified 6 to hit) automatically wounds the target.",
    "Lance": "Add 1 to the Wound roll for attacks made with this weapon if the bearer made a Charge move this turn.",
    "Indirect Fire": "Can target units not visible to the attacker, with penalties (-1 to Hit and target gains Benefit of Cover).",
    "Precision": "If the target unit has an attached Character, the attacker may allocate the wound to that Character.",
    "Blast": "Add 1 to the Attacks for every 5 models in the target unit; cannot target units within Engagement Range.",
    "Melta": "Improve the weapon's Damage by the listed value when targeting a unit within half range.",
    "Heavy": "Add 1 to the Hit roll if the bearer's unit Remained Stationary this turn.",
    "Hazardous": "After firing, roll one D6 per Hazardous weapon used; on a 1 or 2, a model in the unit is destroyed (Characters/Monsters/Vehicles instead take 3 mortal wounds).",
    "Devastating Wounds": "A Critical Wound (unmodified 6 to wound) inflicts its damage as mortal wounds — no saves of any kind are allowed.",
    "Sustained Hits": "Each Critical Hit (unmodified 6 to hit) scores the listed number of additional hits.",
    "Extra Attacks": "These attacks are made in addition to the model's other melee weapon attacks.",
    "Anti": "An unmodified Wound roll of the listed value or better against the listed keyword counts as a Critical Wound.",
    "One Shot": "The weapon can be shot only once per battle.",
    "Psychic": "A Psychic weapon/ability; interacts with rules affecting Psychic attacks.",
    "Close Quarters": "A weapon type used in Boarding Actions and close-range engagements.",
}


@asynccontextmanager
async def lifespan(_: FastAPI):
    await ACTIVE_GAMES.start_persistence()
    
    # Load MCP units data to supplement wh40kdc dataset
    # This ensures units from all factions (including Adepta Sororitas) 
    # are findable via the API even when wh40kdc has incomplete coverage
    mcp_unit_lookup = {}
    try:
        mcp_dir = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "..", "..", "40k-mcp-server", "data")
        )
        if os.path.isdir(mcp_dir):
            for faction_name in os.listdir(mcp_dir):
                faction_path = os.path.join(mcp_dir, faction_name)
                if not os.path.isdir(faction_path):
                    continue
                units_file = os.path.join(faction_path, "units.json")
                if not os.path.exists(units_file):
                    continue
                import json
                with open(units_file) as f:
                    data = json.load(f)
                for unit in data:
                    name = unit.get("name", "")
                    normalized = normalize_name(name).lower()
                    mcp_unit_lookup[normalized] = unit
                    # Also store by ID-style variant
                    id_variant = name.lower().replace(" ", "-").replace("'", "").replace("‑", "-")
                    mcp_unit_lookup[id_variant] = unit
            logger.info(f"Loaded {len(mcp_unit_lookup)} MCP unit entries for fallback lookup")
    except Exception as e:
        logger.warning(f"Failed to load MCP unit bridge: {e}")
    
    # Store the lookup in app state for endpoint access
    app.state.mcp_unit_lookup = mcp_unit_lookup
    
    try:
        yield
    finally:
        await ACTIVE_GAMES.stop_persistence()


app = FastAPI(title="40Ksim Validator API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    # Tablets/phones on the home network (private LAN ranges only) can use the dev client.
    allow_origin_regex=r"http://(192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}):5173",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

ds = MISSION_DATASET
logger = logging.getLogger(__name__)

# WebSocket close codes the client acts on.
WS_CLOSE_AUTH_FAILED = 4001     # Missing, invalid or someone else's token: do not retry.
WS_CLOSE_TOKEN_ROTATED = 4002   # The token this socket used was rotated: reconnect with the new one.
WS_CLOSE_REPLACED = 4003        # The same player connected again elsewhere: do not retry.

_TOKEN_IN_URL = re.compile(r"(token=)([^&\s\"']*)")


def redact_url_tokens(text: str) -> str:
    """Cut ?token=... down to its first few characters."""
    return _TOKEN_IN_URL.sub(lambda match: match.group(1) + token_prefix(match.group(2)), text)


class RedactPlayerTokens(logging.Filter):
    """Uvicorn logs each WebSocket handshake with its full query string, which carries
    the player token. Rewrite those lines so only the token's prefix is kept."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except (TypeError, ValueError):
            return True
        if "token=" in message:
            record.msg = redact_url_tokens(message)
            record.args = ()
        return True


for _logger_name in ("uvicorn.error", "uvicorn.access"):
    _uvicorn_logger = logging.getLogger(_logger_name)
    if not any(isinstance(item, RedactPlayerTokens) for item in _uvicorn_logger.filters):
        _uvicorn_logger.addFilter(RedactPlayerTokens())


class ConnectionManager:
    def __init__(self) -> None:
        self.active_connections: dict[
            str, dict[int, tuple[WebSocket, asyncio.AbstractEventLoop]]
        ] = {}
        self._lock = threading.Lock()

    async def connect(self, websocket: WebSocket, game_id: str, player_id: int) -> None:
        await websocket.accept()
        loop = asyncio.get_running_loop()
        with self._lock:
            players = self.active_connections.setdefault(game_id, {})
            previous = players.get(player_id)
            players[player_id] = (websocket, loop)
        if previous is not None:
            try:
                await previous[0].close(code=WS_CLOSE_REPLACED, reason="Player reconnected elsewhere.")
            except (OSError, RuntimeError, WebSocketDisconnect):
                logger.debug("Previous WebSocket for game %s player %s was already closed", game_id, player_id)

    def close_player(self, game_id: str, player_id: int, code: int, reason: str) -> None:
        """Close a player's socket from any thread, e.g. after their token is rotated."""
        with self._lock:
            connection = self.active_connections.get(game_id, {}).get(player_id)
        if connection is None:
            return
        websocket, loop = connection
        if not loop.is_running():
            return
        try:
            asyncio.run_coroutine_threadsafe(websocket.close(code=code, reason=reason), loop)
        except RuntimeError:
            logger.warning("Could not close the WebSocket for game %s player %s", game_id, player_id, exc_info=True)

    def disconnect(self, game_id: str, player_id: int, websocket: WebSocket) -> bool:
        with self._lock:
            players = self.active_connections.get(game_id)
            connection = players.get(player_id) if players is not None else None
            if connection is None or connection[0] is not websocket:
                return False
            del players[player_id]
            if not players:
                del self.active_connections[game_id]
            return True

    def is_connected(self, game_id: str, player_id: int) -> bool:
        with self._lock:
            return player_id in self.active_connections.get(game_id, {})

    def broadcast_to_game(self, game_id: str, message: dict[str, Any]) -> None:
        with self._lock:
            connections = list(self.active_connections.get(game_id, {}).items())
        for player_id, (websocket, loop) in connections:
            if not loop.is_running():
                continue
            try:
                player_message = copy.deepcopy(message)
                private_fields = player_message.pop("_private_fields", {})
                if isinstance(private_fields, dict):
                    for field, owner_id in private_fields.items():
                        if owner_id != player_id:
                            player_message.pop(field, None)
                state = player_message.get("game_state")
                if isinstance(state, dict):
                    player_message["game_state"] = project_game_state(state, player_id)
                future = asyncio.run_coroutine_threadsafe(
                    websocket.send_json(player_message),
                    loop,
                )
            except RuntimeError:
                logger.warning(
                    "Could not schedule WebSocket broadcast for game %s player %s",
                    game_id,
                    player_id,
                    exc_info=True,
                )
                continue
            future.add_done_callback(
                lambda result, room_id=game_id, room_player_id=player_id:
                    self._log_broadcast_failure(room_id, room_player_id, result)
            )

    @staticmethod
    def _log_broadcast_failure(
        game_id: str,
        player_id: int,
        result: Any,
    ) -> None:
        try:
            result.result()
        except (OSError, RuntimeError, WebSocketDisconnect):
            logger.warning(
                "WebSocket broadcast failed for game %s player %s",
                game_id,
                player_id,
                exc_info=True,
            )


manager = ConnectionManager()


def asdict(instance: Any) -> dict[str, Any]:
    result = dataclass_asdict(instance)
    if isinstance(instance, GameState):
        for team in ("player_1_units", "player_2_units"):
            for unit_data in result[team]:
                unit_data["model_count"] = sum(
                    model["wounds"] > 0 for model in unit_data["models"]
                )
    return result


def sync_unit_model_wounds(unit_data: dict[str, Any]) -> None:
    unit = BoardUnit(**unit_data)
    set_model_count(
        unit,
        math.ceil(unit.current_wounds / max(1, unit.wounds_per_model)),
    )
    serialized = dataclass_asdict(unit)
    unit_data["models"] = serialized["models"]
    unit_data["model_count"] = get_model_count(unit)
    unit_data["x"], unit_data["y"] = unit_model_center(unit)


def mcp_faction_id(faction_id: str) -> str:
    faction_name = faction_id.split("|", 1)[0].strip()
    normalized_id = faction_name.casefold().replace(" ", "-")
    if normalized_id in MCP_FACTION_ALIASES:
        return MCP_FACTION_ALIASES[normalized_id]

    faction = next(
        (
            faction
            for faction in ds.factions
            if faction.id.casefold() == normalized_id
            or faction.name.casefold() == faction_name.casefold()
        ),
        None,
    )
    if faction:
        normalized_name = faction.name.casefold().replace(" ", "-")
        return MCP_FACTION_ALIASES.get(normalized_name, normalized_name)
    return normalized_id


@lru_cache(maxsize=64)
def load_mcp_faction_file(faction_id: str, filename: str) -> list[dict]:
    if filename not in {"detachments.json", "enhancements.json", "units.json"}:
        raise ValueError(f"Unsupported 40k MCP data file: {filename}")

    if not faction_id:
        data_dir = MCP_SERVER_DIR / "data"
        try:
            faction_dirs = [
                path for path in data_dir.iterdir()
                if path.is_dir() and path.name != "index"
            ]
        except FileNotFoundError as error:
            raise HTTPException(
                status_code=503,
                detail=f"40k MCP data directory is unavailable: {data_dir}",
            ) from error
        return [
            item
            for faction_dir in faction_dirs
            for item in load_mcp_faction_file(faction_dir.name, filename)
        ]

    if not re.fullmatch(r"[a-z0-9-]+", faction_id):
        raise HTTPException(status_code=400, detail="Invalid faction identifier")

    path = MCP_SERVER_DIR / "data" / faction_id / filename
    try:
        with path.open(encoding="utf-8") as data_file:
            data = json.load(data_file)
    except FileNotFoundError as error:
        raise HTTPException(
            status_code=503,
            detail=f"40k MCP data file is unavailable: {path}",
        ) from error
    except json.JSONDecodeError as error:
        raise HTTPException(
            status_code=502,
            detail=f"40k MCP data file contains invalid JSON: {path}",
        ) from error
    if not isinstance(data, list):
        raise HTTPException(
            status_code=502,
            detail=f"40k MCP data file has an unexpected format: {path}",
        )
    return data


async def call_40k_tool(tool_name: str, arguments: dict) -> str:
    result = await call_mcp_tool(tool_name, arguments)
    if result.startswith("Error"):
        raise HTTPException(status_code=502, detail=result)
    return result


def translate_ability_dsl(ability: Any) -> str | None:
    if not isinstance(ability, dict):
        return None

    def translate(node: Any) -> str | None:
        if isinstance(node, str):
            aliases = {
                "shoot_after_advance": "This unit is eligible to shoot in a turn in which it Advanced.",
                "shoot-after-advance": "This unit is eligible to shoot in a turn in which it Advanced.",
                "charge_after_advance": "This unit is eligible to declare a charge in a turn in which it Advanced.",
                "charge-after-advance": "This unit is eligible to declare a charge in a turn in which it Advanced.",
                "shoot_after_fall_back": "This unit is eligible to shoot in a turn in which it Fell Back.",
                "shoot-after-fall-back": "This unit is eligible to shoot in a turn in which it Fell Back.",
                "charge_after_fall_back": "This unit is eligible to declare a charge in a turn in which it Fell Back.",
                "charge-after-fall-back": "This unit is eligible to declare a charge in a turn in which it Fell Back.",
            }
            return aliases.get(node.strip().casefold())
        if isinstance(node, list):
            translated = [translate(item) for item in node]
            return "; ".join(item for item in translated if item) if all(translated) else None
        if not isinstance(node, dict):
            return None

        effect_type = str(node.get("type", "")).casefold().replace("_", "-")
        if effect_type == "sequence":
            steps = node.get("steps")
            return translate(steps) if isinstance(steps, list) and steps else None
        if effect_type == "conditional":
            condition = node.get("condition")
            effect = translate(node.get("effect"))
            if not isinstance(condition, dict) or not effect:
                return None
            condition_type = str(condition.get("type", "")).casefold().replace("_", "-")
            parameters = condition.get("parameters", {})
            if not isinstance(parameters, dict):
                parameters = {}
            condition_text = {
                "advanced-this-turn": "this unit Advanced this turn",
                "unit-below-starting-strength": "this unit is below its Starting Strength",
                "unit-below-half-strength": "this unit is Below Half-strength",
                "is-battle-shocked": "this unit is Battle-shocked",
                "opponent-unit-within-range": (
                    f"an enemy unit is within "
                    f"{parameters.get('range_inches', '?')} inches"
                ),
                "phase-is": (
                    f"it is the {parameters.get('phase', 'specified')} phase"
                ),
            }.get(condition_type)
            return f"If {condition_text}, {effect[0].lower() + effect[1:]}" if condition_text else None
        if effect_type == "select-units":
            effect = translate(node.get("effect"))
            selector = node.get("selector", {})
            if not effect or not isinstance(selector, dict):
                return None
            count = selector.get("max_count")
            count_text = f"up to {count} " if isinstance(count, int) else ""
            owner = "friendly " if selector.get("owner") == "friendly" else ""
            return f"Select {count_text}{owner}units: {effect[0].lower() + effect[1:]}"

        modifier = node.get("modifier", {})
        if not isinstance(modifier, dict):
            modifier = {}
        if effect_type == "ability-grant":
            grant = str(modifier.get("grant_type", "")).casefold().replace("_", "-")
            grants = {
                "shoot-after-advance": "This unit is eligible to shoot in a turn in which it Advanced.",
                "charge-after-advance": "This unit is eligible to declare a charge in a turn in which it Advanced.",
                "shoot-after-fall-back": "This unit is eligible to shoot in a turn in which it Fell Back.",
                "charge-after-fall-back": "This unit is eligible to declare a charge in a turn in which it Fell Back.",
                "deep-strike": "This unit has the Deep Strike ability.",
                "fight-first": "This unit has the Fights First ability.",
            }
            return grants.get(grant)
        if effect_type == "keyword-grant":
            keywords = modifier.get("keywords", [modifier.get("keyword")])
            if not isinstance(keywords, list):
                return None
            keywords = [str(keyword).strip() for keyword in keywords if keyword]
            if not keywords:
                return None
            weapon_type = str(modifier.get("weapon_type", "")).casefold()
            subject = f"This unit's {weapon_type} weapons" if weapon_type else "This unit"
            ability_names = ", ".join(f"[{keyword.title()}]" for keyword in keywords)
            verb = "gain" if weapon_type else "gains"
            return f"{subject} {verb} {ability_names}."
        if effect_type in {"stat-modifier", "movement-modifier", "roll-modifier", "bs-modifier"}:
            stat = str(modifier.get("stat", "")).upper()
            operation = str(modifier.get("operation", "add")).casefold()
            value = modifier.get("value", modifier.get("distance", modifier.get("amount")))
            if not isinstance(value, (int, float)):
                return None
            if effect_type == "movement-modifier":
                move_type = str(modifier.get("move_type", "")).replace("-", " ")
                return f"This unit receives a {value:g}-inch {move_type} move.".strip()
            if effect_type in {"roll-modifier", "bs-modifier"}:
                roll = str(modifier.get("roll", "hit")).casefold()
                if effect_type == "bs-modifier":
                    roll = "hit"
                direction = "add" if operation in {"add", "improve"} else "subtract"
                return f"{'Add' if direction == 'add' else 'Subtract'} {value:g} to {roll.title()} rolls for this unit."
            stat_names = {"M": "Move", "S": "Strength", "A": "Attacks", "OC": "Objective Control", "T": "Toughness"}
            stat_name = stat_names.get(stat)
            if not stat_name:
                return None
            if operation == "set":
                return f"Set this unit's {stat_name} characteristic to {value:g}."
            sign = "+" if operation in {"add", "improve"} else "-"
            return f"{sign}{value:g} to this unit's {stat_name} characteristic."
        if effect_type == "feel-no-pain":
            threshold = modifier.get("threshold")
            return f"This unit has Feel No Pain {threshold}+." if isinstance(threshold, int) else None
        if effect_type in {"deep-strike", "fight-first", "fight-on-death"}:
            names = {
                "deep-strike": "Deep Strike",
                "fight-first": "Fights First",
                "fight-on-death": "Fight on Death",
            }
            return f"This unit has the {names[effect_type]} ability."
        if effect_type == "mortal-wounds":
            count = modifier.get("count")
            return f"This unit inflicts {count} mortal wound(s)." if count is not None else None
        if effect_type == "cp-refund":
            amount = modifier.get("amount")
            return f"Refund {amount} CP." if isinstance(amount, (int, float)) else None
        if effect_type == "resurrection":
            count = modifier.get("count")
            return f"Return {count} destroyed model(s) to this unit." if count is not None else None
        return None

    return translate(ability.get("effect"))


def extract_mcp_detachment_text(
    response: str,
    detachment_name: str,
    rule_name: str,
) -> str | None:
    normalized_detachment = normalize_rule_name(detachment_name)
    if not response.strip() or any(
        marker in response.casefold()
        for marker in (
            "vector index not built",
            "no results found",
            "connection failed",
            "error from 40k mcp",
        )
    ):
        return None
    for block in re.split(r"(?m)^###\s+\d+\.", response):
        match = re.search(r"(?m)^\*\*Detachment:\*\*\s*(.+?)\s*$", block)
        if not match or normalize_rule_name(match.group(1)) != normalized_detachment:
            continue
        rule_match = re.search(
            r"(?m)^\[Detachment Rule:[^\]]+\]\s*\([^)]*\)\s*[^:]+:\s*(.+(?:\n(?!\*\*).+)*)",
            block,
        )
        if rule_match:
            text = rule_match.group(1).strip()
            if text and normalize_rule_name(text) != normalize_rule_name(rule_name):
                return text
    return None


def normalize_rule_name(name: str) -> str:
    return name.casefold().replace("’", "'").strip()


def parse_abilities_text(abilities_text: str) -> list[dict[str, str]]:
    abilities = []
    current_ability = None

    for line in abilities_text.strip().splitlines():
        match = re.match(r"\s*(?:-\s*)?\*\*(.+?):\*\*\s*(.*)", line)
        if match:
            current_ability = {"name": match.group(1), "text": match.group(2)}
            abilities.append(current_ability)
        elif current_ability and line.strip():
            current_ability["text"] += f"\n{line.strip()}"

    if not abilities and abilities_text.strip():
        return [{"name": "Abilities", "text": abilities_text.strip()}]
    return abilities


def parse_mcp_stratagems(text: str) -> list[dict]:
    if text.startswith("No stratagems found"):
        return []

    _, separator, body = text.partition("\n\n")
    if not separator:
        raise HTTPException(
            status_code=502,
            detail="40k MCP returned stratagem data in an unexpected format",
        )

    stratagems = []
    for block in body.split("\n\n---\n\n"):
        lines = block.splitlines()
        if not lines:
            continue
        heading = re.match(r"\*\*(.+?)\*\* \((.+?)CP\) — (.+)", lines[0])
        if not heading:
            raise HTTPException(
                status_code=502,
                detail="40k MCP returned stratagem data in an unexpected format",
            )

        sections = {}
        for line in lines[1:]:
            section = re.match(
                r"\*\*(WHEN|TARGET|EFFECT|RESTRICTIONS):\*\*\s*(.*)",
                line,
            )
            if section:
                sections[section.group(1)] = section.group(2)
        description = "\n".join(
            f"{label}: {sections[label]}"
            for label in ("WHEN", "TARGET", "EFFECT", "RESTRICTIONS")
            if sections.get(label)
        )
        stratagems.append({
            "name": heading.group(1),
            "cp_cost": heading.group(2),
            "description": description,
        })
    return stratagems


def find_unit_by_name(unit_name: str, faction_id: str = ""):
    requested_faction = faction_id.split("|", 1)[0].strip().casefold()
    subfaction = faction_id.split("|", 1)[1].strip().casefold() if "|" in faction_id else ""
    matching_units = [
        unit for unit in ds.units
        if unit.name.casefold() == unit_name.strip().casefold()
    ]
    if requested_faction:
        matching_units = [
            unit for unit in matching_units
            if unit.faction_id.casefold() == requested_faction
            or (
                subfaction
                and any(keyword.casefold() == subfaction for keyword in unit.faction_keywords)
            )
        ]
    return matching_units[0] if matching_units else None
FACTION_METADATA_PATH = (
    Path(__file__).resolve().parents[3]
    / "data-schema"
    / "factions"
    / "faction_metadata.json"
)


def get_weapon_name(weapon_id: str) -> str:
    """Helper to turn a weapon ID into a readable name."""
    weapon = ds.weapons.find(weapon_id)
    if weapon:
        return getattr(weapon, 'name', weapon_id)
    wargear = ds.wargear.find(weapon_id)
    if isinstance(wargear, dict) and isinstance(wargear.get("name"), str):
        name = wargear["name"]
        return name.title() if name == name.lower() else name
    return weapon_id.replace("-", " ").title()


class WargearSelectionData(BaseModel):
    name: str
    replaced: list[str] = Field(default_factory=list)
    quantity: int = Field(default=1, ge=1)


class EntryData(BaseModel):
    instance_id: str
    datasheet_id: str
    size: int
    points: int | None = None
    wargear: list[WargearSelectionData | str] = Field(default_factory=list)
    is_warlord: bool = False
    enhancement: Optional[str] = None
    attached_to: Optional[str] = None
    assigned_detachment: Optional[str] = None

class RosterData(BaseModel):
    faction_id: str
    detachment_id: str
    points_limit: int
    entries: List[EntryData]
    detachments: List[str] = Field(default_factory=list)
    subfaction: Optional[str] = None
    force_disposition: str = DEFAULT_PLAYER_1_DISPOSITION


def roster_from_data(roster_data: RosterData) -> Roster:
    return Roster(
        faction_id=roster_data.faction_id,
        detachment_id=roster_data.detachment_id,
        points_limit=roster_data.points_limit,
        entries=[
            RosterEntry(
                instance_id=e.instance_id,
                datasheet_id=e.datasheet_id,
                size=e.size,
                wargear=[
                    WargearSelection(
                        name=selection.name,
                        replaced=selection.replaced,
                        quantity=selection.quantity,
                    ) if isinstance(selection, WargearSelectionData) else selection
                    for selection in e.wargear
                ],
                is_warlord=e.is_warlord,
                enhancement=e.enhancement,
                attached_to=e.attached_to,
                assigned_detachment=e.assigned_detachment,
            )
            for e in roster_data.entries
        ],
        detachment_ids=list(roster_data.detachments),
        subfaction=roster_data.subfaction or None,
        force_disposition=roster_data.force_disposition,
    )


class MathhammerContext(BaseModel):
    models_firing: int = Field(default=1, ge=1)
    in_half_range: bool = False
    target_models: int = Field(default=1, ge=1)
    hit_modifier: int = Field(default=0, ge=-10, le=10)
    wound_modifier: int = Field(default=0, ge=-10, le=10)
    reroll_hits: Literal["none", "ones", "all"] = "none"
    reroll_wounds: Literal["none", "ones", "all"] = "none"


class MathhammerRequest(BaseModel):
    attacker_id: str
    weapon_id: str
    profile_index: int = Field(default=0, ge=0)
    defender_toughness: int = Field(gt=0)
    defender_save: int = Field(ge=2, le=7)
    defender_wounds: int = Field(gt=0)
    defender_invuln: Optional[int] = Field(default=None, ge=2, le=7)
    defender_fnp: Optional[int] = Field(default=None, ge=2, le=6)
    defender_keywords: list[str] = Field(default_factory=list)
    context: MathhammerContext = Field(default_factory=MathhammerContext)


def _blank_to_none(value: str) -> str | None:
    return value or None


# A player's display name: whitespace stripped, at most 32 characters, and blank
# counts as not given (the server then uses "Player 1" / "Player 2").
DisplayName = Annotated[
    Annotated[str, StringConstraints(strip_whitespace=True, max_length=32), AfterValidator(_blank_to_none)]
    | None,
    Field(default=None),
]


class EngineStartGameRequest(BaseModel):
    roster_1: dict[str, Any]
    roster_2: dict[str, Any]
    display_name: DisplayName = None
    deployment_map: Literal[
        "Dawn of War",
        "Hammer and Anvil",
        "Search and Destroy",
    ] = "Dawn of War"
    mission_mode: Literal["Matched Play", "Open Play"] = "Matched Play"
    primary_mission: str | None = None
    player_1_secondaries: list[str] = Field(default_factory=list)


class EngineGameSetupRequest(BaseModel):
    player_id: int = Field(ge=1, le=2)
    display_name: DisplayName = None
    deployment_map: Literal[
        "Dawn of War",
        "Hammer and Anvil",
        "Search and Destroy",
    ]
    mission_mode: Literal["Matched Play", "Open Play"]
    primary_mission: str | None = None


class EngineJoinGameRequest(BaseModel):
    display_name: DisplayName = None


class EnginePlayerNameRequest(BaseModel):
    player_id: int = Field(ge=1, le=2)
    display_name: DisplayName = None


class PrimaryMissionRequest(BaseModel):
    mission_mode: Literal["Matched Play", "Open Play"]
    player_1_force_disposition: str
    player_2_force_disposition: str


class EngineEndTurnRequest(BaseModel):
    turn: int = Field(ge=1)
    phase: str
    active_player: int = Field(ge=1, le=2)
    attacker_id: int = Field(default=1, ge=1, le=2)
    defender_id: int = Field(default=2, ge=1, le=2)
    player_1_detachment_id: str = "none"
    player_2_detachment_id: str = "none"
    waaagh_active: bool = False
    active_doctrine: Literal["Assault", "Devastator", "Tactical"] | None = None
    doctrina_imperative: str | None = None
    synaptic_imperative: str | None = None
    active_army_rules: list[dict[str, Any]] = Field(default_factory=list)
    pending_army_rule_choices: list[dict[str, Any]] = Field(default_factory=list)
    fate_dice_pool: list[int] = Field(default_factory=list)
    fate_dice_player: int | None = None
    fate_die_value: int | None = Field(default=None, ge=1, le=6)
    fate_die_roll_type: str | None = None
    blood_tithe_points: int = Field(default=0, ge=0)
    blood_tithe_player: int | None = None
    blood_tithe_charge_bonus: int = Field(default=0, ge=0)
    blood_tithe_registered_destructions: list[str] = Field(default_factory=list)
    miracle_dice_pool: list[int] = Field(default_factory=list)
    miracle_dice_player: int | None = None
    miracle_die_unit_id: str | None = None
    acts_of_faith_used: list[str] = Field(default_factory=list)
    pain_tokens: int = Field(default=0, ge=0)
    pain_player: int | None = None
    orders_issued: list[str] = Field(default_factory=list)
    reanimation_used: bool = False
    teleport_assault_available: bool = False
    player_1_units: list[dict[str, Any]]
    player_2_units: list[dict[str, Any]]
    player_1_vp: int = Field(default=0, ge=0, le=100)
    player_2_vp: int = Field(default=0, ge=0, le=100)
    player_1_primary_vp: int = Field(default=0, ge=0, le=45)
    player_2_primary_vp: int = Field(default=0, ge=0, le=45)
    player_1_cp: int = Field(default=0, ge=0, le=6)
    player_2_cp: int = Field(default=0, ge=0, le=6)
    deployment_map: Literal[
        "Dawn of War",
        "Hammer and Anvil",
        "Search and Destroy",
    ] = "Dawn of War"
    primary_mission: str = DEFAULT_PRIMARY_MISSION
    player_2_primary_mission: str = DEFAULT_PRIMARY_MISSION
    mission_mode: Literal["Matched Play", "Open Play"] = "Matched Play"
    player_1_force_disposition: str = DEFAULT_PLAYER_1_DISPOSITION
    player_2_force_disposition: str = DEFAULT_PLAYER_2_DISPOSITION
    player_1_zone: dict[str, int] = Field(
        default_factory=lambda: get_deployment_zones("Dawn of War")[0]
    )
    player_2_zone: dict[str, int] = Field(
        default_factory=lambda: get_deployment_zones("Dawn of War")[1]
    )
    objectives: list[dict[str, Any]] = Field(
        default_factory=lambda: get_objectives_for_map("Dawn of War")
    )
    primary_scored: list[str] = Field(default_factory=list)
    player_1_secondaries: list[str] = Field(default_factory=list)
    secondary_deck: list[dict[str, Any]] = Field(
        default_factory=lambda: [card.copy() for card in SECONDARY_MISSION_DECK]
    )
    secondary_hand: list[dict[str, Any]] = Field(default_factory=list)
    player_1_secondary_hand: list[dict[str, Any]] = Field(default_factory=list)
    player_2_secondary_hand: list[dict[str, Any]] = Field(default_factory=list)
    player_1_secondary_drawn_turn: int = 0
    player_2_secondary_drawn_turn: int = 0
    secondary_discard_pile: list[dict[str, Any]] = Field(default_factory=list)
    terrain: list[dict[str, Any]] = Field(default_factory=list)
    fight_active_player: int = Field(default=1, ge=1, le=2)
    fight_available_unit_ids: list[str] = Field(default_factory=list)
    fight_pile_in_player: int | None = Field(default=None, ge=1, le=2)
    fight_pile_in_unit_ids: list[str] = Field(default_factory=list)
    winner: Optional[str] = None
    stratagems_used: list[dict[str, Any]] = Field(default_factory=list)
    battle_shock_pending_unit_ids: list[str] = Field(default_factory=list)
    counteroffensive_unit_id: str | None = None
    fight_last_unit_team: int | None = Field(default=None, ge=1, le=2)
    # Martial Ka'tah selections; must be declared here or STATE_FIELDS drops them between actions.
    katah_log: list[dict[str, Any]] = Field(default_factory=list)


class EngineReanimationRequest(EngineEndTurnRequest):
    pass


class EngineDeployUnitRequest(EngineEndTurnRequest):
    unit_id: str
    x: float
    y: float


class EngineActivateArmyRuleRequest(EngineEndTurnRequest):
    army_rule: Literal[
        "waaagh",
        "combat-doctrine",
        "doctrina-imperatives",
        "synaptic-imperatives",
    ]
    doctrine: Literal["Assault", "Devastator", "Tactical"] | None = None
    choice: str | None = None


class EngineMoveUnitRequest(EngineEndTurnRequest):
    unit_id: str
    x: float
    y: float
    advance_move: bool = False
    fall_back: bool = False
    movement_bonus: float = 0.0


class EngineFightActivationRequest(EngineEndTurnRequest):
    unit_id: str


class EngineFightMoveRequest(EngineEndTurnRequest):
    unit_id: str
    x: float
    y: float
    move_type: Literal["pile-in", "consolidation"]


class EngineModelMoveAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unit_id: str
    model_id: str
    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)
    z: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class EngineShootRequest(BaseModel):
    attacker_id: str
    attacker_name: str
    attacker_model_count: int = Field(default=1, ge=1)
    attacker_base_size: float = Field(default=1.0, gt=0)
    attacker_z: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    attacker_models: list[dict[str, Any]] = Field(default_factory=list)
    attacker_current_wounds: int = Field(default=1, ge=0)
    attacker_max_wounds: int = Field(default=1, ge=1)
    attacker_leader_name: str | None = None
    attacker_leader_keywords: list[str] = Field(default_factory=list)
    attacker_has_attached_character: bool = False
    attacker_detachment_id: str = "none"
    attacker_keywords: list[str] = Field(default_factory=list)
    attacker_enhancement: str | None = None
    attacker_attacks_bonus: int = Field(default=0, ge=0)
    attacker_has_advanced: bool = False
    attacker_has_shot: bool = False
    attacker_faction_id: str = ""
    attacker_leadership: int = Field(default=7, ge=2, le=12)
    attacker_active_auras: list[str] = Field(default_factory=list)
    attacker_turn_buffs: list[str] = Field(default_factory=list)
    target_active_auras: list[str] = Field(default_factory=list)
    target_judgement_tokens: int = Field(default=0, ge=0, le=3)
    dark_pact_choice: Literal["Lethal Hits", "Sustained Hits"] | None = None
    kata_stance: str | None = None
    target_katah: str | None = None
    doctrina_imperative: str | None = None
    waaagh_active: bool = False
    active_doctrine: Literal["Assault", "Devastator", "Tactical"] | None = None
    target_id: str
    target_name: str
    target_toughness: int = Field(default=4, ge=1)
    target_save: int = Field(default=3, ge=2, le=7)
    target_current_wounds: int = Field(default=1, ge=0)
    target_max_wounds: int = Field(default=1, ge=1)
    target_model_count: int = Field(default=1, ge=0)
    target_base_size: float = Field(default=1.0, gt=0)
    target_z: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    target_models: list[dict[str, Any]] = Field(default_factory=list)
    target_wounds_per_model: int = Field(default=1, ge=1)
    target_invulnerable_save: int | None = Field(default=None, ge=2, le=7)
    target_feel_no_pain: int | None = Field(default=None, ge=2, le=6)
    target_keywords: list[str] = Field(default_factory=list)
    target_enhancement: str | None = None
    target_is_attached_leader: bool = False
    target_has_character_keyword: bool = False
    target_bodyguard_alive: bool = False
    # LONE OPERATIVE (24.24) range, unless the target is part of an attached unit.
    target_lone_operative_range: float | None = Field(default=None, gt=0)
    # [PRECISION] (24.28): the CHARACTER unit the attacking player selected.
    precision_character_id: str | None = None
    target_smokescreen: bool = False
    # 19: CHARACTER units leading the target (stored unit dicts); one attached unit.
    target_attached_characters: list[dict[str, Any]] = Field(default_factory=list)
    attacker_x: float = 0.0
    attacker_y: float = 0.0
    target_x: float = 0.0
    target_y: float = 0.0
    terrain: list[dict[str, Any]] = Field(default_factory=list)
    # One weapon for a melee attack; `weapons` is the whole volley for a ranged attack.
    weapon: dict[str, Any] | None = None
    weapons: list[dict[str, Any]] = Field(default_factory=list)


def get_weapon_range(weapon: dict[str, Any]) -> float | None:
    raw_range = weapon.get("range")
    if isinstance(raw_range, (int, float)) and not isinstance(raw_range, bool):
        return float(raw_range)
    if isinstance(raw_range, str):
        if raw_range.casefold() == "melee":
            return None
        range_match = re.search(r"\d+(?:\.\d+)?", raw_range)
        if range_match:
            return float(range_match.group())
    return None


def weapon_with_range_bonus(weapon: dict[str, Any], bonus: float) -> dict[str, Any]:
    """A copy of `weapon` whose Range characteristic is raised by `bonus` inches (no-op for melee or 0)."""
    if not bonus or get_weapon_range(weapon) is None:
        return weapon
    raw_range = weapon["range"]
    if isinstance(raw_range, (int, float)) and not isinstance(raw_range, bool):
        return {**weapon, "range": raw_range + bonus}
    return {
        **weapon,
        "range": re.sub(r"\d+(?:\.\d+)?", lambda match: f"{float(match.group()) + bonus:g}", str(raw_range), count=1),
    }


class EngineCombatRerollRequest(BaseModel):
    stage: Literal["hit", "wound", "save"]
    rerolling_player: int = Field(default=1, ge=1, le=2)
    player_1_cp: int = Field(default=0, ge=0, le=6)
    player_2_cp: int = Field(default=0, ge=0, le=6)
    attack_rolls: list[int] = Field(default_factory=list)
    hit_rolls: list[int]
    hit_results: list[bool]
    hit_target: int = Field(ge=2, le=7)
    wound_rolls: list[int]
    wound_results: list[bool]
    wound_target: int = Field(ge=2, le=7)
    save_rolls: list[int]
    save_results: list[bool]
    save_target: int = Field(ge=2, le=7)
    damage_per_wound: int = Field(ge=1)
    damage_characteristic: str | None = None
    damage_rolls: list[int | None] = Field(default_factory=list)
    damage_values: list[int] = Field(default_factory=list)
    target_current_wounds: int = Field(default=1, ge=0)
    target_model_count: int = Field(default=1, ge=0)
    target_wounds_per_model: int = Field(default=1, ge=1)
    target_feel_no_pain: int | None = Field(default=None, ge=2, le=6)
    lethal_wounds: int = Field(default=0, ge=0)
    mortal_wounds: int = Field(default=0, ge=0)
    mortal_damage: int = Field(default=0, ge=0)
    mortal_wound_dice: list[int] = Field(default_factory=list)
    fnp_rolls: list[int] = Field(default_factory=list)
    fnp_results: list[bool] = Field(default_factory=list)
    weapon_keywords: list[str] = Field(default_factory=list)
    modifiers: list[str] = Field(default_factory=list)
    attacker_name: str
    target_name: str
    # Command Re-roll (15.02) re-rolls ONE die; None means the first failed die.
    roll_index: int | None = Field(default=None, ge=0)
    # Lowest unmodified wound roll that is a Critical Wound ([ANTI-X Y+], 24.03).
    critical_wound_on: int = Field(default=6, ge=2, le=6)
    # One entry per Devastating Wounds critical wound, and the FNP dice already shown for them.
    mortal_damage_values: list[int] = Field(default_factory=list)
    mortal_fnp_rolls: list[int] = Field(default_factory=list)
    # Attached unit (19): [bodyguard, *characters] as they were before this weapon,
    # so saves and damage are re-allocated with the 05.03 allocation order.
    attached_units: list[dict[str, Any]] = Field(default_factory=list)
    precision_character_id: str | None = None
    weapon_ap: int = 0
    bodyguard_invulnerable_save: int | None = None


class EngineChargeRequest(EngineEndTurnRequest):
    attacker_id: str
    attacker_name: str
    target_id: str
    target_name: str
    distance: float = Field(ge=0)
    fate_die: int | None = Field(default=None, ge=1, le=6)
    charge_rolls: list[int] = Field(default_factory=list)


class EngineMovementOverwatchRequest(EngineEndTurnRequest):
    decision: Literal["yes", "no"]
    shooter_id: str | None = None
    target_id: str | None = None


class EngineFightPileInRequest(EngineEndTurnRequest):
    finish_player: bool = False


class EngineSpendFateDieRequest(EngineEndTurnRequest):
    die_index: int = Field(ge=0)
    roll_type: Literal["charge", "save", "hit"]


class EngineSpendMiracleDieRequest(EngineEndTurnRequest):
    die_index: int = Field(ge=0)
    unit_id: str


class EngineMiracleCombatRequest(BaseModel):
    game_state: EngineEndTurnRequest
    combat: EngineCombatRerollRequest
    die_index: int = Field(ge=0)
    roll_index: int = Field(ge=0)
    unit_id: str


class EngineSpendPainTokensRequest(EngineEndTurnRequest):
    unit_id: str
    buff: Literal["advance-charge", "melee-hit"]


class EngineIssueOrderRequest(EngineEndTurnRequest):
    officer_id: str
    target_id: str
    order: Literal["Take Aim!", "Move! Move! Move!"]


class EngineSpendBloodTitheRequest(EngineEndTurnRequest):
    buff: Literal["feel-no-pain", "charge"]


class EngineTeleportAssaultRequest(EngineEndTurnRequest):
    instance_ids: list[str] = Field(default_factory=list)


class EngineUnitDestroyedRequest(EngineEndTurnRequest):
    destroyed_unit_id: str
    destroyer_id: str | None = None


class EngineHeroicInterventionRequest(EngineEndTurnRequest):
    # HEROIC INTERVENTION (15.11): the intervening unit, its charge target and mode.
    unit_id: str
    target_id: str
    mode: Literal["leap-to-defend", "into-the-fray"] = "leap-to-defend"


class EngineStratagemUnitRequest(EngineEndTurnRequest):
    unit_id: str


class EngineStratagemTargetRequest(EngineEndTurnRequest):
    unit_id: str
    target_id: str


class EngineUseKatahRequest(EngineEndTurnRequest):
    """Martial Ka'tah: a readied Adeptus Custodes unit selects one ka'tah ability. `target_id` is the
    enemy unit for a Favoured Ka'tah effect that picks one (Emperor's Chosen + Rendax, Shadowkeepers + Kaptaris)."""
    unit_id: str
    katah: str
    target_id: str | None = None


class EngineRapidIngressRequest(EngineEndTurnRequest):
    unit_id: str
    x: float = Field(ge=0, le=82)
    y: float = Field(ge=0, le=58)


class EngineBattleShockRequest(EngineEndTurnRequest):
    insane_bravery_unit_id: str | None = None


class EngineGrenadeRequest(EngineEndTurnRequest):
    attacker_id: str
    target_id: str


@app.get("/")
def read_root():
    return {"status": "ok"}

@app.get("/api/factions")
def get_factions():
    faction_list = []
    chapter_names = {
        faction.id: faction.name
        for faction in ds.factions
        if faction.id in ASTARTES_CHAPTER_FACTION_IDS
    }

    for faction in ds.factions:
        if faction.id in ASTARTES_CHAPTER_FACTION_IDS:
            continue

        subfactions = set()
        faction_units = [unit for unit in ds.units if unit.faction_id == faction.id]

        for unit in faction_units:
            for keyword in unit.faction_keywords:
                if keyword.upper() != faction.name.upper() and len(keyword) > 2:
                    if keyword.upper() not in ["IMPERIUM", "CHAOS", "XENOS", "AELDARI"]:
                        subfactions.add(keyword)

        if faction.id == "adeptus-astartes":
            subfactions.update(chapter_names.values())
        subfactions.update(FACTION_SUBFACTIONS.get(faction.id, ()))

        faction_list.append({
            "id": faction.id,
            "name": faction.name,
            "subfactions": sorted(list(subfactions))
        })

    return faction_list


def get_faction_subfaction_keywords(faction_id: str) -> set[str]:
    faction = next((item for item in ds.factions if item.id == faction_id), None)
    if faction is None:
        return set()

    subfactions = {
        keyword.casefold()
        for unit in ds.units
        if unit.faction_id == faction_id
        for keyword in unit.faction_keywords
        if keyword.casefold() != faction.name.casefold()
        and len(keyword) > 2
        and keyword.upper() not in {"IMPERIUM", "CHAOS", "XENOS", "AELDARI"}
    }
    if faction_id == "adeptus-astartes":
        subfactions.update(
            item.name.casefold()
            for item in ds.factions
            if item.id in ASTARTES_CHAPTER_FACTION_IDS
        )
    subfactions.update(
        name.casefold() for name in FACTION_SUBFACTIONS.get(faction_id, ())
    )
    return subfactions


@app.get("/api/faction-metadata/{faction_id}")
def get_faction_metadata(faction_id: str):
    try:
        with FACTION_METADATA_PATH.open(encoding="utf-8") as metadata_file:
            metadata = json.load(metadata_file)
    except FileNotFoundError as error:
        raise HTTPException(status_code=500, detail="Faction metadata file was not found") from error
    except json.JSONDecodeError as error:
        raise HTTPException(status_code=500, detail="Faction metadata file contains invalid JSON") from error

    faction_metadata = metadata.get(
        faction_id,
        {"lore": "", "playstyle": "", "subfactions": {}},
    )
    faction = next((item for item in ds.factions if item.id == faction_id), None)
    army_rules = []
    if faction is not None:
        for ability_id in (getattr(faction, "raw", {}) or {}).get("faction_rule_ids", []):
            ability = ds.abilities.find(ability_id)
            if ability is None:
                continue
            raw = getattr(ability, "raw", ability)
            summary = describe_ability(raw) if isinstance(raw, dict) else ""
            army_rules.append({
                "name": getattr(ability, "name", "Army rule"),
                "description": summary or "Structured army rule needs review.",
                "source": "40kdc-ability-dsl",
            })
    return {
        **faction_metadata,
        "army_rules": army_rules,
        "army_rule": army_rules[0] if army_rules else None,
    }

def detachment_summary(detachment: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": detachment.get("id"),
        "name": detachment.get("name"),
        "detachment_points": detachment_points(detachment),
    }


@app.get("/api/detachments")
def get_detachments(faction_id: str = "", subfaction: str = "", points_limit: int = 2000):
    """List a faction's detachments, with a subfaction's own detachments kept apart.

    faction_id may carry the subfaction after a bar ("adeptus-astartes|Salamanders").
    Chapters are separate factions in the dataset that repeat the generic Space Marine
    detachments; only the ones unique to the Chapter (Forgefather's Seekers) are
    returned as subfaction detachments. Subfactions without detachments of their own,
    such as Necron Dynasties, get only the generic list.
    """
    if "|" in faction_id:
        faction_id, subfaction = faction_id.split("|", 1)
    faction = next((item for item in ds.factions if item.id == faction_id), None)
    generic = [
        detachment for detachment in ds.detachments
        if not faction_id or detachment.get("faction_id") == faction_id
    ]
    chapter = subfaction_faction(ds, faction_id, subfaction) if faction_id else None
    generic_names = {normalize_rule_name(item.get("name", "")) for item in generic}
    specific = [
        detachment for detachment in ds.detachments
        if chapter is not None
        and detachment.get("faction_id") == chapter.id
        and normalize_rule_name(detachment.get("name", "")) not in generic_names
    ]

    def by_name(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted((detachment_summary(item) for item in items), key=lambda item: item["name"] or "")

    return {
        "faction_id": faction_id,
        "faction_name": faction.name if faction else faction_id,
        "subfaction": chapter.name if chapter else (subfaction or None),
        "detachment_point_limit": detachment_point_limit(points_limit),
        "generic_detachments": by_name(generic),
        "subfaction_detachments": by_name(specific),
    }


@app.get("/api/detachments/{detachment_id}")
async def get_detachment_details(detachment_id: str):
    detachment = next((d for d in ds.detachments if d.get('id') == detachment_id), None)
    if not detachment:
        raise HTTPException(status_code=404, detail="Detachment not found")

    def describe(ability_id: str | None) -> tuple[str, str]:
        ability = ds.abilities.find(ability_id) if ability_id else None
        if not ability:
            return "", ""
        raw = getattr(ability, "raw", ability)
        summary = describe_ability(raw) if isinstance(raw, dict) else ""
        return getattr(ability, "name", ""), summary.strip()

    faction_id = detachment.get("faction_id", "")
    faction = next((item for item in ds.factions if item.id == faction_id), None)
    faction_rule_ids = (getattr(faction, "raw", {}) or {}).get("faction_rule_ids", [])
    army_rules = []
    for ability_id in faction_rule_ids:
        rule_name, rule_text = describe(ability_id)
        if rule_name or rule_text:
            army_rules.append({
                "name": rule_name or "Army rule",
                "description": rule_text or "Structured army rule needs review.",
                "source": "40kdc-ability-dsl",
            })
    rules = []
    rule_ids = detachment.get("detachment_rule_ids") or [detachment.get("detachment_rule_id")]
    for ability_id in rule_ids:
        rule_name, rule_text = describe(ability_id)
        if rule_name or rule_text:
            rules.append({
                "name": rule_name or "Detachment rule",
                "description": rule_text or "Structured rule effect needs review.",
                "source": "40kdc-ability-dsl",
            })

    stratagems = []
    for stratagem_id in detachment.get("stratagem_ids", []):
        stratagem = ds.stratagems.find(stratagem_id)
        if not stratagem:
            continue
        raw = getattr(stratagem, "raw", stratagem)
        _, description = describe(raw.get("ability_id"))
        stratagems.append({
            "id": stratagem_id,
            "name": raw.get("name", stratagem_id),
            "cp_cost": raw.get("cp_cost", "?"),
            "description": description or "Structured rule effect needs review.",
        })

    enhancements = []
    for enhancement_id in detachment.get("enhancement_ids", []):
        enhancement = ds.enhancements.find(enhancement_id)
        if not enhancement:
            continue
        raw = getattr(enhancement, "raw", enhancement)
        _, description = describe(raw.get("ability_id"))
        enhancements.append({
            "id": raw.get("id", enhancement_id),
            "name": raw.get("name", enhancement_id),
            "cost": raw.get("cost", "?"),
            "description": description or "Structured rule effect needs review.",
        })

    return {
        "id": detachment.get("id"),
        "name": detachment.get("name", detachment_id),
        "army_rules": army_rules,
        "army_rule": {
            "name": army_rules[0]["name"] if army_rules else "Army rule unavailable",
            "description": army_rules[0]["description"] if army_rules else "Structured army rule needs review.",
        },
        "rules": rules,
        "stratagems": stratagems,
        "enhancements": enhancements,
    }

@app.get("/api/search")
def search_units(q: str = "", faction_id: str = "", limit: int = Query(500, ge=1, le=1000)):
    # Roster entries must have a published point cost. Provisional data can be
    # shown elsewhere as reference, but it cannot be added to a priced army.
    results = [
        unit for unit in ds.units
        if unit.points and not (getattr(unit, "raw", {}) or {}).get("points_provisional", False)
    ]
    if faction_id:
        if "|" in faction_id:
            main_id, sub_name = (part.strip() for part in faction_id.split("|", 1))
            selected_subfaction = sub_name.casefold()
            if main_id.casefold() == "orks":
                results = [
                    unit for unit in results
                    if unit.faction_id.casefold() == "orks"
                ]
            else:
                available_subfactions = get_faction_subfaction_keywords(main_id)
                selected_subfaction_id = next(
                    (
                        item.id
                        for item in ds.factions
                        if item.id in ASTARTES_CHAPTER_FACTION_IDS
                        and item.name.casefold() == selected_subfaction
                    ),
                    "",
                ) if main_id == "adeptus-astartes" else ""
                results = [
                    unit
                    for unit in results
                    if (
                        unit.faction_id == main_id
                        and (
                            selected_subfaction in {
                                keyword.casefold() for keyword in unit.faction_keywords
                            }
                            or not (
                                {
                                    keyword.casefold() for keyword in unit.faction_keywords
                                } & available_subfactions
                            )
                        )
                    )
                    or (
                        selected_subfaction_id
                        and unit.faction_id == selected_subfaction_id
                    )
                ]
        else:
            main_id = faction_id.strip()
            results = [
                unit for unit in results
                if unit.faction_id.casefold() == main_id.casefold()
            ]
    if q:
        results = [u for u in results if q.lower() in u.name.lower()]
    results = results[:limit]

    grouped = {
        "Epic Heroes": [],
        "Characters": [],
        "Battleline": [],
        "Dedicated Transports": [],
        "Allied Units": [],
        "Vehicles": [],
        "Monsters": [],
        "Infantry": [],
        "Mounted": [],
        "Aircraft": [],
        "Fortifications": [],
    }

    for u in results:
        unit_data = {"id": u.id, "name": u.name, "points": u.points[0]["cost"] if u.points else 0}
        role = getattr(u, 'role', None)
        keywords = {keyword.upper() for keyword in u.keywords}

        if role == "epic-hero":
            group = "Epic Heroes"
        elif role == "character":
            group = "Characters"
        elif role == "battleline":
            group = "Battleline"
        elif role == "dedicated-transport":
            group = "Dedicated Transports"
        elif role == "allied":
            group = "Allied Units"
        elif "VEHICLE" in keywords:
            group = "Vehicles"
        elif "MONSTER" in keywords:
            group = "Monsters"
        elif "MOUNTED" in keywords:
            group = "Mounted"
        elif "AIRCRAFT" in keywords:
            group = "Aircraft"
        elif "INFANTRY" in keywords:
            group = "Infantry"
        else:
            group = "Fortifications"

        grouped[group].append(unit_data)

    return grouped

@app.get("/api/units/{unit_id}")
def get_unit_details(unit_id: str, detachment_id: str = ""):
    unit = ds.units.find(unit_id)
    if not unit:
        raise HTTPException(status_code=404, detail="Unit not found")
    
    profile = unit.profile_at(0) if unit.profile_count > 0 else {}

    abilities_data = []
    if hasattr(unit, 'abilities'):
        for a in unit.abilities:
            a_name = getattr(a, 'name', a.get('name') if isinstance(a, dict) else 'Unknown')
            a_raw = getattr(a, 'raw', a)
            a_text = describe_ability(a_raw) if isinstance(a_raw, dict) else ""
            abilities_data.append({
                "name": a_name,
                "text": a_text or "Structured ability effect needs review.",
            })

    # Ultra-defensive weapon stat extraction (handles multiple profiles)
    weapons_data = []
    for w in unit.weapons:
        raw_stats = getattr(w, 'raw', {})
        profiles = raw_stats.get('profiles', [raw_stats]) if isinstance(raw_stats, dict) else [raw_stats]

        for profile_index, p in enumerate(profiles):
            if not isinstance(p, dict) or not p:
                continue

            def get_stat(keys):
                for key in keys:
                    if key in p and p[key] is not None:
                        return p[key]
                nested_stats = p.get("stats", {})
                if isinstance(nested_stats, dict):
                    for key in keys:
                        if key in nested_stats and nested_stats[key] is not None:
                            return nested_stats[key]
                return "-"

            range_val = get_stat(["range", "Range"])
            profile_name = str(p.get("name", "")).lower()
            is_melee = "melee" in profile_name or str(range_val).lower() == "melee"

            bs_keys = ["bs", "BS", "ballistic_skill"]
            ws_keys = ["ws", "WS", "weapon_skill"]
            if is_melee:
                ws_keys += ["skill", "Skill"]
            else:
                bs_keys += ["skill", "Skill"]

            stats = {
                "Range": range_val,
                "A": get_stat(["a", "A", "attacks", "Attacks"]),
                "BS": get_stat(bs_keys),
                "WS": get_stat(ws_keys),
                "S": get_stat(["s", "S", "strength", "Strength"]),
                "AP": get_stat(["ap", "AP", "armor_penetration", "Armor Penetration"]),
                "D": get_stat(["d", "D", "damage", "Damage"]),
            }

            raw_keywords = p.get("keywords", []) or p.get("Keywords", [])
            if isinstance(raw_keywords, (str, dict)):
                raw_keywords = [raw_keywords]
            elif not isinstance(raw_keywords, (list, tuple)):
                raw_keywords = []
            clean_keywords = []
            for keyword in raw_keywords:
                if isinstance(keyword, str):
                    clean_keywords.append(keyword)
                elif isinstance(keyword, dict):
                    keyword_id = keyword.get("keyword_id")
                    if isinstance(keyword_id, str):
                        clean_keywords.append(keyword_id.replace('-', ' ').title())
                    elif "name" in keyword:
                        clean_keywords.append(keyword["name"])

            weapons_data.append({
                "id": w.id,
                "profile_index": profile_index,
                "name": w.name,
                "stats": stats,
                "keywords": clean_keywords,
                "is_melee": is_melee,
            })

    # Extract and resolve wargear options using the catalogue's model composition.
    valid_model_sizes = {
        size
        for tier in unit.points
        for size in range(tier["models"], (tier.get("models_max") or tier["models"]) + 1)
    }
    composition = ds.unit_composition_of(unit.raw)
    composition_models = composition.get("models") if composition else None
    wargear_data = []
    for w in getattr(unit, 'wargear_options', []):
        raw = getattr(w, 'raw', w)

        replaces_ids = raw.get('replaces', []) or []
        choice_options = raw.get('replacement', raw.get('replacement_choice', [])) or []

        replaces_names = [get_weapon_name(weapon_id) for weapon_id in replaces_ids]
        choice_names = [
            " + ".join(get_weapon_name(weapon_id) for weapon_id in choice)
            if isinstance(choice, list)
            else get_weapon_name(choice)
            for choice in choice_options
        ]

        quantity_limit_by_size = {}
        for size in sorted(valid_model_sizes):
            try:
                quantity_limit_by_size[str(size)] = option_cap(raw, size, composition_models)
            except (KeyError, TypeError, ValueError):
                continue

        wargear_data.append({
            "replaces": replaces_names,
            "choices": choice_names,
            "is_free": raw.get('is_free', True),
            "model_constraint": raw.get("model_constraint", {}) or {},
            "quantity_limit_by_size": quantity_limit_by_size,
        })

    available_enhancements = []
    if detachment_id:
        detachment = next(
            (d for d in ds.detachments if d.get('id') == detachment_id),
            None
        )
        if detachment:
            for enhancement_id in detachment.get('enhancement_ids', []):
                enhancement = ds.enhancements.find(enhancement_id)
                if enhancement:
                    ability_id = (
                        enhancement.get('ability_id')
                        if isinstance(enhancement, dict)
                        else getattr(enhancement, 'ability_id', None)
                    )
                    ability = ds.abilities.find(ability_id) if ability_id else None
                    available_enhancements.append({
                        "id": (
                            enhancement.get('id')
                            if isinstance(enhancement, dict)
                            else getattr(enhancement, 'id', enhancement_id)
                        ),
                        "name": (
                            enhancement.get('name', enhancement_id)
                            if isinstance(enhancement, dict)
                            else getattr(enhancement, 'name', enhancement_id)
                        ),
                        "cost": (
                            enhancement.get('cost', "?")
                            if isinstance(enhancement, dict)
                            else getattr(enhancement, 'cost', "?")
                        ),
                        "description": (
                            describe_ability(getattr(ability, 'raw', ability))
                            if ability else "Structured rule effect needs review."
                        )
                    })

    # Build exactly the squad sizes allowed by the rules
    points_options = []
    seen_tiers = set()

    for tier in unit.points:
        minimum_size = tier["models"]
        maximum_size = tier.get("models_max") or minimum_size
        for size in range(minimum_size, maximum_size + 1):
            option = {"models": size, "cost": tier["cost"]}
            for count_key in ("unit_count_min", "unit_count_max"):
                if count_key in tier:
                    option[count_key] = tier[count_key]
            signature = tuple(sorted(option.items()))
            if signature not in seen_tiers:
                points_options.append(option)
                seen_tiers.add(signature)

    points_options.sort(key=lambda option: (
        option["models"],
        option.get("unit_count_min", 1),
        option.get("cost", 0),
    ))

    return {
        "id": unit.id,
        "name": unit.name,
        "game_version": unit.raw.get("game_version", {}) or {},
        "keywords": unit.keywords,
        "stats": {
            "M": profile.get("M", "-"), "T": profile.get("T", "-"),
            "SV": profile.get("Sv", "-"), "INV": profile.get("invuln_sv"),
            "W": profile.get("W", "-"),
            "LD": profile.get("Ld", "-"), "OC": profile.get("OC", "-"),
        },
        "weapons": weapons_data,
        "wargear_options": wargear_data,
        "abilities": abilities_data,
        "points_options": points_options,
        "available_enhancements": available_enhancements
    }


@app.get("/api/legal-bodyguards/{unit_id}")
def get_legal_bodyguards(unit_id: str) -> list[str]:
    unit = ds.units.find(unit_id)
    if not unit:
        raise HTTPException(status_code=404, detail="Unit not found")
    return [
        bodyguard.id
        for bodyguard in ds.bodyguards_attachable_from(unit.id if hasattr(unit, 'id') else unit.get('id', unit_id))
    ]


@app.get("/api/codex/detachment/{detachment_name}")
async def get_codex_detachment(detachment_name: str, faction: str = ""):
    faction_id = faction.split("|", 1)[0].casefold()
    subfaction = faction.split("|", 1)[1] if "|" in faction else ""
    chapter = subfaction_faction(ds, faction_id, subfaction)
    subfaction_id = chapter.id.casefold() if chapter else ""
    detachment = next(
        (
            item
            for item in ds.detachments
            if normalize_rule_name(item.get("name", ""))
            == normalize_rule_name(detachment_name)
            and (
                not faction
                or item.get("faction_id", "").casefold() == faction_id
                or (
                    subfaction_id
                    and item.get("faction_id", "").casefold() == subfaction_id
                )
            )
        ),
        None,
    )
    if not detachment:
        raise HTTPException(status_code=404, detail="Detachment not found")
    details = await get_detachment_details(detachment["id"])
    return {"id": detachment_name, "text": json.dumps(details, ensure_ascii=False)}

@app.get("/api/codex/unit/{unit_name}")
async def get_codex_unit(unit_name: str, faction: str = ""):
    unit = find_unit_by_name(unit_name, faction)
    if not unit:
        raise HTTPException(status_code=404, detail="Datasheet not found")

    raw_text = await call_40k_tool(
        "get_unit",
        {"faction": mcp_faction_id(unit.faction_id), "name": unit.name},
    )
    # Extract ONLY the Abilities section
    abilities_match = re.search(r'##\s*Abilities\s*(.*?)(?=##|$)', raw_text, re.DOTALL | re.IGNORECASE)

    if abilities_match:
        abilities_text = abilities_match.group(1)
        parsed = parse_abilities_text(abilities_text)
    else:
        parsed = []

    return {
        "name": unit.name,
        "abilities": parsed,
    }

@app.get("/api/codex/enhancement/{enhancement_name}")
async def get_codex_enhancement(enhancement_name: str, faction: str = ""):
    faction_id = mcp_faction_id(faction)
    matches = [
        enhancement
        for enhancement in load_mcp_faction_file(faction_id, "enhancements.json")
        if normalize_rule_name(enhancement.get("name", ""))
        == normalize_rule_name(enhancement_name)
    ]
    return {"id": enhancement_name, "text": json.dumps(matches, ensure_ascii=False)}

@app.get("/api/codex/stratagem/{stratagem_name}")
async def get_codex_stratagem(stratagem_name: str, faction: str = ""):
    result = await call_40k_tool(
        "list_stratagems",
        {
            "keyword": stratagem_name,
            "faction": mcp_faction_id(faction) if faction else "",
        },
    )
    return {"id": stratagem_name, "text": result}

@app.get("/api/codex/rule")
async def get_codex_rule(type: str, name: str, faction: str = "", detachment: str = ""):
    if type == "detachment":
        return await get_codex_detachment(name, faction)
    elif type == "stratagem":
        result = await call_40k_tool(
            "list_stratagems",
            {
                "keyword": name,
                "faction": mcp_faction_id(faction) if faction else "",
                "detachment": detachment.replace("’", "'") if detachment else "",
            },
        )
        text = result
    elif type == "enhancement":
        faction_id = mcp_faction_id(faction)
        results = [
            item
            for item in load_mcp_faction_file(faction_id, "enhancements.json")
            if name.casefold() in item.get("name", "").casefold()
            and (
                not detachment
                or normalize_rule_name(item.get("detachment", ""))
                == normalize_rule_name(detachment)
            )
        ]
        text = json.dumps(results, ensure_ascii=False)
    elif type == "ability":
        unit = find_unit_by_name(name, faction)
        if not unit:
            raise HTTPException(status_code=404, detail="Datasheet not found")
        text = await call_40k_tool(
            "get_unit",
            {
                "faction": mcp_faction_id(unit.faction_id),
                "name": unit.name,
            },
        )
    else:
        raise HTTPException(status_code=400, detail="Invalid rule type")

    return {"type": type, "name": name, "text": text}

@app.get("/api/keywords/{keyword_name}")
async def get_keyword_definition(keyword_name: str):
    normalized_keyword = keyword_name.strip()
    matching_keyword = next(
        (
            keyword
            for keyword in sorted(WEAPON_ABILITIES, key=len, reverse=True)
            if normalized_keyword.casefold() == keyword.casefold()
            or normalized_keyword.casefold().startswith(keyword.casefold() + " ")
            or normalized_keyword.casefold().startswith(keyword.casefold() + "-")
        ),
        None,
    )

    if matching_keyword:
        return {
            "keyword": matching_keyword,
            "definition": WEAPON_ABILITIES[matching_keyword],
        }

    return {
        "keyword": normalized_keyword,
        "definition": "No definition found for this keyword.",
    }


@app.post("/api/mathhammer")
def calculate_mathhammer(request: MathhammerRequest):
    # Only the wh40kdc dataset (11th edition) is authoritative. The MCP
    # units.json entries carry 10th-edition stats and are plain dicts with no
    # weapon objects, so they must never feed the damage calculator.
    attacker = ds.units.find(request.attacker_id)
    if not attacker:
        raise HTTPException(status_code=404, detail="Attacker datasheet not found")
    
    weapon = next(
        (item for item in attacker.weapons if item.id == request.weapon_id),
        None,
    )
    if weapon is None:
        raise HTTPException(
            status_code=404,
            detail=f"Weapon '{request.weapon_id}' not found on {attacker.name}",
        )

    profiles = weapon.raw.get("profiles", [])
    if request.profile_index >= len(profiles):
        raise HTTPException(
            status_code=404,
            detail=f"Weapon profile {request.profile_index} not found",
        )

    profile = profile_from_dataset(weapon.raw, profiles[request.profile_index])
    target = Target(
        toughness=request.defender_toughness,
        save=request.defender_save,
        wounds=request.defender_wounds,
        invuln=request.defender_invuln,
        fnp=request.defender_fnp,
        keywords=frozenset(keyword.upper() for keyword in request.defender_keywords),
    )
    result = expected_damage(
        profile,
        target,
        Context(**request.context.model_dump()),
    )
    return {
        "attacker_id": attacker.id,
        "attacker_name": attacker.name,
        "weapon_id": weapon.id,
        "weapon_name": weapon.name,
        "profile_index": request.profile_index,
        "profile_name": profiles[request.profile_index].get("name", ""),
        "result": asdict(result),
    }


@app.post("/api/validate")
def validate_roster(roster_data: RosterData):
    roster = roster_from_data(roster_data)
    points_by_entry = compute_points_by_entry(roster, ds)
    violations = validate(roster, ds)
    return {
        "points_total": sum(points_by_entry.values()),
        "points_by_entry": points_by_entry,
        "violations": [v.__dict__ for v in violations],
    }


def start_engine_game(request: EngineStartGameRequest):
    player_1_disposition = (
        request.roster_1.get("force_disposition") or DEFAULT_PLAYER_1_DISPOSITION
    )
    player_2_disposition = (
        request.roster_2.get("force_disposition") or DEFAULT_PLAYER_2_DISPOSITION
    )
    primary_missions = resolve_primary_missions(
        request.mission_mode,
        player_1_disposition,
        player_2_disposition,
        request.primary_mission if request.mission_mode == "Open Play" else None,
    )
    valid_secondaries = {
        mission["name"] for mission in MISSION_DATA["secondary"].values()
    } | {card["name"] for card in SECONDARY_MISSION_DECK}
    if any(secondary not in valid_secondaries for secondary in request.player_1_secondaries):
        raise HTTPException(status_code=422, detail="Unknown secondary mission.")
    try:
        roster_1 = prepare_roster_enhancements(request.roster_1)
        roster_2 = prepare_roster_enhancements(request.roster_2)
        game_state = create_game_from_rosters(
            roster_1,
            roster_2,
            deployment_map=request.deployment_map,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    game_state.primary_mission, game_state.player_2_primary_mission = primary_missions
    game_state.mission_mode = request.mission_mode
    game_state.player_1_force_disposition = player_1_disposition
    game_state.player_2_force_disposition = player_2_disposition
    game_state.player_1_secondaries = request.player_1_secondaries
    game_state.secondary_deck = [card.copy() for card in SECONDARY_MISSION_DECK]
    random.shuffle(game_state.secondary_deck)
    game_state.secondary_hand = []
    game_state.player_1_secondary_hand = []
    game_state.player_2_secondary_hand = []
    game_state.player_1_secondary_drawn_turn = 0
    game_state.player_2_secondary_drawn_turn = 0
    game_state.secondary_discard_pile = []
    return asdict(game_state)


def resolve_primary_mission(
    mission_mode: str,
    player_1_disposition: str,
    player_2_disposition: str,
    open_play_mission: str | None = None,
) -> str:
    return resolve_primary_missions(
        mission_mode,
        player_1_disposition,
        player_2_disposition,
        open_play_mission,
    )[0]


def resolve_primary_missions(
    mission_mode: str,
    player_1_disposition: str,
    player_2_disposition: str,
    open_play_mission: str | None = None,
) -> tuple[str, str]:
    if player_1_disposition not in FORCE_DISPOSITIONS:
        raise HTTPException(status_code=422, detail="Unknown Player 1 force disposition.")
    if player_2_disposition not in FORCE_DISPOSITIONS:
        raise HTTPException(status_code=422, detail="Unknown Player 2 force disposition.")
    if mission_mode == "Matched Play":
        try:
            return (
                MISSION_MATRIX[(player_1_disposition, player_2_disposition)],
                MISSION_MATRIX[(player_2_disposition, player_1_disposition)],
            )
        except KeyError as error:
            raise HTTPException(
                status_code=500,
                detail="The mission dataset is missing a matched-play disposition pairing.",
            ) from error
    if mission_mode != "Open Play":
        raise HTTPException(status_code=422, detail="Unknown mission mode.")
    if open_play_mission is not None:
        if open_play_mission not in PRIMARY_MISSION_NAMES:
            raise HTTPException(status_code=422, detail="Unknown primary mission.")
        return open_play_mission, open_play_mission
    mission = random.choice(PRIMARY_MISSION_NAMES)
    return mission, mission


def prepare_roster_enhancements(roster_data: dict[str, Any]) -> dict[str, Any]:
    """Resolve legacy name-only enhancement selections against the pinned 11e data."""
    roster = dict(roster_data)
    entries = roster.get("entries", [])
    if not isinstance(entries, list):
        return roster

    enriched_entries = [dict(entry) if isinstance(entry, dict) else entry for entry in entries]
    for entry in enriched_entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("enhancement"), str):
            continue
        if isinstance(entry.get("enhancement_id"), str) and entry["enhancement_id"]:
            continue
        name_key = normalize_rule_name(entry["enhancement"])
        detachment_id = entry.get("assigned_detachment") or roster.get("detachment_id")
        candidates = [
            item for item in ds.enhancements
            if normalize_rule_name(item.get("name", "")) == name_key
            and item.get("game_version", {}).get("edition") == "11th"
            and (not detachment_id or item.get("detachment_id") == detachment_id)
        ]
        if len(candidates) == 1:
            entry["enhancement_id"] = candidates[0]["id"]

    roster["entries"] = enriched_entries
    return roster


@app.get("/api/engine/mission-data")
def get_engine_mission_data():
    return MISSION_DATA


@app.get("/api/engine/force-dispositions")
def get_force_dispositions():
    return {"force_dispositions": FORCE_DISPOSITIONS}


@app.post("/api/engine/primary-mission")
def draw_primary_mission(request: PrimaryMissionRequest):
    player_1_mission, player_2_mission = resolve_primary_missions(
        request.mission_mode,
        request.player_1_force_disposition,
        request.player_2_force_disposition,
    )
    mission = next(
        mission
        for mission in MISSION_DATA["primary"].values()
        if mission["name"] == player_1_mission
    )
    player_2_mission_data = next(
        mission
        for mission in MISSION_DATA["primary"].values()
        if mission["name"] == player_2_mission
    )
    return {
        "primary_mission": player_1_mission,
        "player_2_primary_mission": player_2_mission,
        "mission": mission,
        "player_2_mission": player_2_mission_data,
    }


@app.get("/api/engine/faction-rules")
def get_engine_faction_rules():
    return FACTION_RULES


def deploy_engine_unit(request: EngineDeployUnitRequest):
    if request.active_player not in (1, 2):
        raise HTTPException(status_code=422, detail="Invalid active player.")
    is_reserve_arrival = request.phase == "Movement"
    if request.phase != "Deployment" and not is_reserve_arrival:
        raise HTTPException(status_code=409, detail="Units can only be deployed during Deployment or a Movement phase reserve arrival.")
    if is_reserve_arrival and request.turn < 2:
        raise HTTPException(status_code=409, detail="Reserves can only arrive from turn 2 onward.")

    try:
        player_one_zone, player_two_zone = get_deployment_zones(request.deployment_map)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    units_field = f"player_{request.active_player}_units"
    units = getattr(request, units_field)
    selected_unit = next(
        (unit for unit in units if unit.get("instance_id") == request.unit_id),
        None,
    )
    if selected_unit is None:
        raise HTTPException(status_code=404, detail="Unit not found for the active player.")
    if selected_unit.get("team") != request.active_player:
        raise HTTPException(status_code=422, detail="Unit does not belong to the active player.")
    if selected_unit.get("is_deployed", False):
        raise HTTPException(status_code=409, detail="Unit is already deployed.")
    if is_reserve_arrival and not selected_unit.get("is_in_reserves", False):
        raise HTTPException(status_code=409, detail="Unit is not in reserves.")
    if not is_reserve_arrival and selected_unit.get("is_in_reserves", False):
        raise HTTPException(status_code=409, detail="Reserve units can only arrive during the Movement phase from turn 2 onward.")

    zone = player_one_zone if request.active_player == 1 else player_two_zone
    enemy_zone = player_two_zone if request.active_player == 1 else player_one_zone
    left = request.x * 10
    top = request.y * 10
    center_x = left + 40
    center_y = top + 40
    if not (0 <= center_x <= 900 and 0 <= center_y <= 660):
        raise HTTPException(
            status_code=422,
            detail="Unit center must be on the battlefield.",
        )
    keywords = selected_unit.get("keywords", [])
    is_infiltrator = isinstance(keywords, list) and has_infiltrators_keyword(
        [keyword for keyword in keywords if isinstance(keyword, str)]
    )
    if is_reserve_arrival:
        enemy_units = request.player_2_units if request.active_player == 1 else request.player_1_units
        closest_enemy_distance = min(
            (
                math.hypot(
                    center_x - (enemy.get("x", 0) * 10 + 40),
                    center_y - (enemy.get("y", 0) * 10 + 40),
                )
                for enemy in enemy_units
                if enemy.get("is_deployed", False)
                and not enemy.get("is_in_reserves", False)
                and enemy.get("current_wounds", 0) > 0
            ),
            default=float("inf"),
        )
        if closest_enemy_distance < 90:
            raise HTTPException(
                status_code=422,
                detail="Cannot deploy within 9 inches of an enemy model.",
            )
    elif is_infiltrator:
        if is_within_infiltrator_exclusion_zone(center_x, center_y, enemy_zone):
            raise HTTPException(
                status_code=422,
                detail="Infiltrators must be placed more than 9 inches from the enemy deployment zone.",
            )
    elif not (
        zone["x"] <= center_x <= zone["x"] + zone["width"]
        and zone["y"] <= center_y <= zone["y"] + zone["height"]
    ):
        raise HTTPException(status_code=422, detail="Unit must be deployed within its deployment zone.")

    state_data = request.model_dump(exclude={"unit_id", "x", "y"})
    state_data["player_1_units"] = [
        BoardUnit(**unit) for unit in state_data["player_1_units"]
    ]
    state_data["player_2_units"] = [
        BoardUnit(**unit) for unit in state_data["player_2_units"]
    ]
    state_data["terrain"] = [
        Terrain(**terrain) for terrain in state_data["terrain"]
    ]
    game_state = GameState(**state_data)
    deployed_units = (
        game_state.player_1_units
        if request.active_player == 1
        else game_state.player_2_units
    )
    deployed_unit = next(
        unit for unit in deployed_units if unit.instance_id == request.unit_id
    )
    translate_unit_models(
        deployed_unit,
        request.x - deployed_unit.x,
        request.y - deployed_unit.y,
    )
    deployed_unit.is_deployed = True
    deployed_unit.is_in_reserves = False
    deployed_unit.has_moved = False
    if is_reserve_arrival:
        deployed_unit.has_moved = True
    game_state.player_1_zone = player_one_zone
    game_state.player_2_zone = player_two_zone
    return asdict(game_state)


def move_engine_unit(request: EngineMoveUnitRequest):
    if request.phase != "Movement":
        raise HTTPException(status_code=409, detail="Units can only move during the Movement phase.")
    if request.advance_move and request.fall_back:
        raise HTTPException(
            status_code=422,
            detail="A unit cannot Advance and Fall Back in the same move.",
        )

    units = request.player_1_units if request.active_player == 1 else request.player_2_units
    selected_unit = next(
        (unit for unit in units if unit.get("instance_id") == request.unit_id),
        None,
    )
    if selected_unit is None:
        raise HTTPException(status_code=404, detail="Unit not found for the active player.")
    if selected_unit.get("team") != request.active_player:
        raise HTTPException(status_code=422, detail="Unit does not belong to the active player.")
    if not selected_unit.get("is_deployed", False):
        raise HTTPException(status_code=409, detail="Unit must be deployed before it can move.")
    if selected_unit.get("has_moved", False):
        raise HTTPException(
            status_code=409,
            detail="This unit has already moved this turn.",
        )
    if selected_unit.get("has_advanced", False) and not request.advance_move:
        raise HTTPException(
            status_code=409,
            detail="This unit has already chosen to Advance this turn.",
        )
    if not (0 <= request.x <= 82 and 0 <= request.y <= 58):
        raise HTTPException(status_code=422, detail="Unit must remain fully on the battlefield.")

    movement_allowance = float(selected_unit.get("movement", 6.0))
    # Solar Watch + Calistus (Favoured Ka'tah): the unit has +2" M.
    movement_allowance += katah_move_bonus(
        selected_unit.get("katah_active"),
        request.player_1_detachment_id if request.active_player == 1 else request.player_2_detachment_id,
    )
    turn_buffs = selected_unit.get("turn_buffs", [])
    if request.advance_move:
        # Move! Move! Move! replaces the Advance roll with a flat bonus.
        movement_allowance += (
            ORDER_ADVANCE_BONUS
            if ORDER_BUFFS["Move! Move! Move!"] in turn_buffs
            else float(request.movement_bonus or 0.0)
        )
        if EMPOWER_ADVANCE_CHARGE_BUFF in turn_buffs:
            movement_allowance += 1.0
    if ((request.x - selected_unit.get("x", 0)) ** 2 + (
        request.y - selected_unit.get("y", 0)
    ) ** 2) ** 0.5 > movement_allowance:
        raise HTTPException(status_code=422, detail="Cannot move there. Out of movement range.")

    placed_unit = unit_moved_by(
        selected_unit,
        request.x - float(selected_unit.get("x", 0)),
        request.y - float(selected_unit.get("y", 0)),
    )
    enemy_units = request.player_2_units if request.active_player == 1 else request.player_1_units
    if any(
        enemy.get("current_wounds", 0) > 0
        and enemy.get("is_deployed", False)
        and not enemy.get("is_embarked", False)
        and units_engaged(placed_unit, enemy)
        for enemy in enemy_units
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                f"A unit Falling Back must end more than {ENGAGEMENT_RANGE_INCHES:g} inches from every enemy unit."
                if request.fall_back
                else "Cannot end a move within Engagement Range of an enemy model."
            ),
        )

    state_data = request.model_dump(exclude={
        "unit_id",
        "x",
        "y",
        "advance_move",
        "fall_back",
        "movement_bonus",
    })
    state_data["player_1_units"] = [
        BoardUnit(**unit) for unit in state_data["player_1_units"]
    ]
    state_data["player_2_units"] = [
        BoardUnit(**unit) for unit in state_data["player_2_units"]
    ]
    state_data["terrain"] = [
        Terrain(**terrain) for terrain in state_data["terrain"]
    ]
    game_state = GameState(**state_data)
    moving_units = (
        game_state.player_1_units
        if request.active_player == 1
        else game_state.player_2_units
    )
    moving_unit = next(
        unit for unit in moving_units if unit.instance_id == request.unit_id
    )
    blocking_terrain = get_movement_blocking_terrain(
        moving_unit,
        request.x,
        request.y,
        game_state.terrain,
    )
    if blocking_terrain is not None:
        detail = (
            "This unit cannot move through breachable terrain."
            if blocking_terrain.breachable
            else "Cannot move through a solid building."
            if blocking_terrain.type == "building"
            else "Cannot move through solid terrain."
        )
        raise HTTPException(
            status_code=422,
            detail=detail,
        )

    if not unit_is_coherent(moving_unit):
        raise HTTPException(
            status_code=422,
            detail="Invalid move: Model would break Unit Coherency.",
        )
    translate_unit_models(
        moving_unit,
        request.x - moving_unit.x,
        request.y - moving_unit.y,
    )
    moving_unit.has_moved = True
    moving_unit.has_advanced = bool(request.advance_move)
    moving_unit.advance_movement = movement_allowance if request.advance_move else 0.0
    moving_unit.has_fallen_back = bool(request.fall_back)
    return asdict(game_state)


def move_engine_fight_unit(request: EngineFightMoveRequest):
    if request.phase != "Fight":
        raise HTTPException(
            status_code=409,
            detail="Pile-In and Consolidation moves are only available during the Fight phase.",
        )
    is_pile_in = request.move_type == "pile-in"
    eligible_ids = (
        request.fight_pile_in_unit_ids
        if is_pile_in
        else request.fight_available_unit_ids
    )
    expected_player = (
        request.fight_pile_in_player if is_pile_in else request.fight_active_player
    )
    if is_pile_in and request.fight_pile_in_player is None:
        raise HTTPException(status_code=409, detail="Pile-In moves are already complete.")
    if request.unit_id not in eligible_ids:
        raise HTTPException(status_code=409, detail="Unit is not eligible to fight right now.")
    if not (0 <= request.x <= 82 and 0 <= request.y <= 58):
        raise HTTPException(status_code=422, detail="Unit must remain fully on the battlefield.")

    units = request.player_1_units + request.player_2_units
    moving_data = next(
        (unit for unit in units if unit.get("instance_id") == request.unit_id),
        None,
    )
    if moving_data is None:
        raise HTTPException(status_code=404, detail="Unit not found.")
    if moving_data.get("team") != expected_player:
        raise HTTPException(status_code=422, detail="Unit does not belong to the active fight player.")
    if not moving_data.get("is_deployed", False) or moving_data.get("current_wounds", 0) <= 0:
        raise HTTPException(status_code=409, detail="Unit must be deployed and alive to move.")

    enemies = [
        unit for unit in units
        if unit.get("team") != expected_player
        and unit.get("is_deployed", False)
        and unit.get("current_wounds", 0) > 0
        and not unit.get("is_in_reserves", False)
    ]
    if not enemies:
        raise HTTPException(status_code=422, detail="No living enemy unit is available to move toward.")

    distance_moved = math.hypot(
        request.x - moving_data.get("x", 0),
        request.y - moving_data.get("y", 0),
    )
    # Dread Host + Dacatarai (Favoured Ka'tah): when an enemy unit engaged with the ka'tah unit makes a
    # pile-in / consolidation move, -2" from that move.
    detachment_by_team = {1: request.player_1_detachment_id, 2: request.player_2_detachment_id}
    move_limit = 3.0 - max(
        (
            katah_pile_in_penalty(enemy_data.get("katah_active"), detachment_by_team.get(int(enemy_data.get("team", 0)), "none"))
            for enemy_data in enemies
            if units_engaged(moving_data, enemy_data)
        ),
        default=0.0,
    )
    if distance_moved > move_limit:
        raise HTTPException(status_code=422, detail=f"Pile-In and Consolidation moves are limited to {move_limit:g} inches.")

    # Measured between the closest models, like Engagement Range.
    def nearest_enemy_distance(unit: dict[str, Any]) -> float:
        placed = BoardUnit(**unit)
        return min(get_closest_model_distance(placed, BoardUnit(**enemy)) for enemy in enemies)

    if nearest_enemy_distance(unit_moved_by(
        moving_data,
        request.x - float(moving_data.get("x", 0)),
        request.y - float(moving_data.get("y", 0)),
    )) >= nearest_enemy_distance(moving_data) - 1e-6:
        raise HTTPException(
            status_code=422,
            detail="The move must end closer to an enemy unit.",
        )

    state_data = request.model_dump(exclude={"unit_id", "x", "y", "move_type"})
    state_data["player_1_units"] = [
        BoardUnit(**unit) for unit in state_data["player_1_units"]
    ]
    state_data["player_2_units"] = [
        BoardUnit(**unit) for unit in state_data["player_2_units"]
    ]
    state_data["terrain"] = [
        Terrain(**terrain) for terrain in state_data["terrain"]
    ]
    game_state = GameState(**state_data)
    moving_unit = next(
        unit for unit in [*game_state.player_1_units, *game_state.player_2_units]
        if unit.instance_id == request.unit_id
    )
    blocking_terrain = get_movement_blocking_terrain(
        moving_unit,
        request.x,
        request.y,
        game_state.terrain,
    )
    if blocking_terrain is not None:
        raise HTTPException(status_code=422, detail="Cannot move through solid terrain.")

    if not unit_is_coherent(moving_unit):
        raise HTTPException(
            status_code=422,
            detail="Invalid move: Model would break Unit Coherency.",
        )
    translate_unit_models(
        moving_unit,
        request.x - moving_unit.x,
        request.y - moving_unit.y,
    )
    if is_pile_in:
        game_state.fight_pile_in_unit_ids = [
            unit_id for unit_id in game_state.fight_pile_in_unit_ids
            if unit_id != request.unit_id
        ]
        advance_fight_pile_in(game_state)
    return asdict(game_state)


def build_engine_game_state(state_data: dict[str, Any]) -> GameState:
    state_data["player_1_units"] = [
        BoardUnit(**unit) for unit in state_data["player_1_units"]
    ]
    state_data["player_2_units"] = [
        BoardUnit(**unit) for unit in state_data["player_2_units"]
    ]
    state_data["terrain"] = [
        Terrain(**terrain) for terrain in state_data["terrain"]
    ]
    hydrated_rules: list[ArmyRule] = []
    for rule in state_data.get("active_army_rules", []):
        if isinstance(rule, ArmyRule):
            hydrated_rules.append(rule)
            continue
        if not isinstance(rule, dict):
            continue
        faction_id = str(rule.get("faction_id", ""))
        definition = army_rule_for_faction(faction_id)
        if isinstance(definition, ChoiceArmyRule):
            hydrated_rules.append(ChoiceArmyRule(
                faction_id,
                str(rule.get("name", definition.name)),
                str(rule.get("description", definition.description)),
                int(rule.get("owner_player_id", 1)),
                str(rule.get("choice_key", definition.choice_key)),
                tuple(rule.get("choices", definition.choices)),
            ))
        elif definition is not None:
            hydrated_rules.append(ArmyRule(
                faction_id,
                str(rule.get("name", definition.name)),
                str(rule.get("description", definition.description)),
                int(rule.get("owner_player_id", 1)),
            ))
    state_data["active_army_rules"] = hydrated_rules
    return GameState(**state_data)


def finish_engine_deployment(request: EngineEndTurnRequest):
    if request.phase != "Deployment":
        raise HTTPException(
            status_code=409,
            detail="Deployment can only be finished during the Deployment phase.",
        )
    if request.attacker_id == request.defender_id:
        raise HTTPException(status_code=422, detail="Attacker and defender must be different players.")

    game_state = build_engine_game_state(request.model_dump())
    deploying_units = (
        game_state.player_1_units
        if game_state.active_player == 1
        else game_state.player_2_units
    )
    for unit in deploying_units:
        if not unit.is_deployed:
            unit.is_in_reserves = True

    if game_state.active_player == game_state.attacker_id:
        game_state.active_player = game_state.defender_id
    else:
        # The roll-off only sets the deployment order: Player 1 always takes Turn 1.
        game_state.phase = "Command"
        game_state.active_player = FIRST_PLAYER
        game_state.gain_cp(1)
        game_state.gain_cp(2)
        game_state.aura_log = get_active_auras(game_state, game_state.active_player, "Command")
        grant_miracle_die(game_state)
        game_state.trigger_army_rules(game_state.active_player)

    return asdict(game_state)


def activate_engine_army_rule(request: EngineActivateArmyRuleRequest):
    if request.phase != "Command":
        raise HTTPException(
            status_code=409,
            detail="Army rules can only be activated during the Command phase.",
        )
    game_state = build_engine_game_state(
        request.model_dump(exclude={"army_rule", "doctrine", "choice"})
    )
    active_units = (
        game_state.player_1_units
        if game_state.active_player == 1
        else game_state.player_2_units
    )
    faction_by_rule = {
        "combat-doctrine": "adeptus-astartes",
        "doctrina-imperatives": "adeptus-mechanicus",
        "synaptic-imperatives": "tyranids",
        "waaagh": "orks",
    }
    expected_faction = faction_by_rule[request.army_rule]
    if not any(
        rule.owner_player_id == game_state.active_player
        and rule.faction_id == expected_faction
        for rule in game_state.active_army_rules
    ) and game_state.active_army_rules and request.army_rule != "waaagh":
        raise HTTPException(status_code=422, detail="This army does not have that Army Rule.")
    if request.army_rule == "waaagh":
        if not any(is_ork_unit(unit) for unit in active_units):
            raise HTTPException(
                status_code=422,
                detail="WAAAGH! can only be activated by an Ork army.",
            )
        if game_state.waaagh_active:
            raise HTTPException(
                status_code=409,
                detail="WAAAGH! has already been activated this game.",
            )
        game_state.waaagh_active = True
        for unit in [*game_state.player_1_units, *game_state.player_2_units]:
            if is_ork_unit(unit) and unit.invulnerable_save is None:
                unit.invulnerable_save = 5
    else:
        choice = request.doctrine if request.army_rule == "combat-doctrine" else request.choice
        valid_choices = {
            "combat-doctrine": {"Assault", "Devastator", "Tactical"},
            "doctrina-imperatives": {"Protector", "Conqueror"},
            "synaptic-imperatives": set(SYNAPTIC_IMPERATIVES),
        }[request.army_rule]
        if choice not in valid_choices:
            raise HTTPException(
                status_code=422,
                detail="Select a valid Army Rule choice.",
            )
        selected_already = (
            game_state.active_doctrine if request.army_rule == "combat-doctrine"
            else game_state.synaptic_imperative if request.army_rule == "synaptic-imperatives"
            else game_state.doctrina_imperative
        )
        if selected_already is not None:
            raise HTTPException(
                status_code=409,
                detail="An Army Rule choice is already active this Command phase.",
            )
        if request.army_rule == "combat-doctrine":
            game_state.active_doctrine = choice
        elif request.army_rule == "synaptic-imperatives":
            game_state.synaptic_imperative = choice
            # Refresh only: Command-phase healing already ran when the phase began.
            get_active_auras(game_state, game_state.active_player, "Imperative")
        else:
            game_state.doctrina_imperative = choice
        game_state.pending_army_rule_choices = [
            pending for pending in game_state.pending_army_rule_choices
            if not (
                pending.get("player_id") == game_state.active_player
                and pending.get("faction_id") == expected_faction
            )
        ]

    return asdict(game_state)


def overwatch_target_ok(game_state: GameState, shooter: BoardUnit, target: BoardUnit) -> bool:
    """SNAP SHOOTING (15.09): one visible, eligible enemy unit within 24"."""
    return (
        target.team != shooter.team
        and target.current_wounds > 0
        and target.is_deployed
        and not target.is_in_reserves
        and not target.is_embarked
        and not unit_is_engaged(game_state, target)
        and get_closest_model_distance(shooter, target) <= 24
        and check_line_of_sight(shooter, target, game_state.terrain)
    )


def overwatch_shooter_ok(game_state: GameState, shooter: BoardUnit) -> bool:
    """FIRE OVERWATCH (15.08): one friendly unengaged unit, excluding TITANIC units."""
    return (
        shooter.current_wounds > 0
        and shooter.is_deployed
        and not shooter.is_in_reserves
        and not shooter.is_embarked
        and not shooter.is_battle_shocked
        and not unit_has_keyword(shooter, "TITANIC")
        and not unit_is_engaged(game_state, shooter)
    )


def movement_overwatch_options(game_state: GameState) -> list[dict[str, str]]:
    moved_units = [
        unit
        for unit in (*game_state.player_1_units, *game_state.player_2_units)
        if unit.team == game_state.active_player
    ]
    defending_player = 3 - game_state.active_player
    defending_units = (
        game_state.player_1_units if defending_player == 1 else game_state.player_2_units
    )
    options: list[dict[str, str]] = []
    for shooter in defending_units:
        if not overwatch_shooter_ok(game_state, shooter):
            continue
        weapons = select_shooting_weapons(shooter, shooter.weapons, in_engagement_range=False)
        for target in moved_units:
            if not overwatch_target_ok(game_state, shooter, target):
                continue
            distance = get_closest_model_distance(shooter, target)
            if any(
                (weapon_range := get_weapon_range(weapon)) is None
                or distance <= weapon_range
                for weapon in weapons
            ):
                options.append({
                    "shooter_id": shooter.instance_id,
                    "shooter_name": shooter.name,
                    "target_id": target.instance_id,
                    "target_name": target.name,
                })
    return options


def enter_engine_shooting_phase(game_state: GameState) -> dict[str, Any]:
    game_state.phase = "Shooting"
    get_active_auras(game_state, game_state.active_player, "Shooting")
    return asdict(game_state)


def start_engine_shooting(request: EngineEndTurnRequest):
    if request.phase != "Movement":
        raise HTTPException(
            status_code=409,
            detail="The Shooting phase can only begin after the Movement phase.",
        )
    game_state = build_engine_game_state(request.model_dump())
    defending_cp = (
        game_state.player_1_cp if game_state.active_player == 2 else game_state.player_2_cp
    )
    options = movement_overwatch_options(game_state)
    if defending_cp >= 1 and options:
        game_state.phase = "Overwatch"
        return {
            "game_state": asdict(game_state),
            "overwatch_prompt": True,
            "overwatch_options": options,
        }
    return enter_engine_shooting_phase(game_state)


def resolve_engine_movement_overwatch(request: EngineMovementOverwatchRequest):
    if request.phase != "Overwatch":
        raise HTTPException(
            status_code=409,
            detail="Movement Overwatch can only be resolved at the end of the Movement phase.",
        )
    game_state = build_engine_game_state(request.model_dump(
        exclude={"decision", "shooter_id", "target_id"}
    ))
    if request.decision == "no":
        return {
            "overwatch_prompt": False,
            "overwatch_result": None,
            "game_state": enter_engine_shooting_phase(game_state),
            "secondary_objectives_completed": [],
        }

    units = [*game_state.player_1_units, *game_state.player_2_units]
    shooter = next(
        (unit for unit in units if unit.instance_id == request.shooter_id),
        None,
    )
    target = next(
        (unit for unit in units if unit.instance_id == request.target_id),
        None,
    )
    defending_player = 3 - game_state.active_player
    if (
        shooter is None
        or target is None
        or shooter.team != defending_player
        or target.team != game_state.active_player
    ):
        raise HTTPException(status_code=422, detail="Choose one of your units and an enemy unit.")
    if shooter.is_battle_shocked:
        raise HTTPException(
            status_code=409,
            detail="Battle-shocked units cannot use Stratagems.",
        )
    if not overwatch_shooter_ok(game_state, shooter):
        raise HTTPException(
            status_code=422,
            detail="Fire Overwatch targets an unengaged unit on the battlefield (not TITANIC).",
        )
    if not overwatch_target_ok(game_state, shooter, target):
        raise HTTPException(
            status_code=422,
            detail="Snap shooting can only target a visible, unengaged enemy unit within 24\".",
        )

    distance = get_closest_model_distance(shooter, target)
    weapons = [
        weapon
        for weapon in select_shooting_weapons(
            shooter,
            shooter.weapons,
            in_engagement_range=False,
        )
        if (weapon_range := get_weapon_range(weapon)) is None
        or distance <= weapon_range
    ]
    if not weapons:
        raise HTTPException(status_code=422, detail="The selected unit has no ranged weapon in range for Overwatch.")

    try:
        use_stratagem(game_state, defending_player, "fire-overwatch", shooter)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    target = game_state.attack_target(target)
    try:
        overwatch_result = calculate_shooting_volley(
            shooter,
            target,
            weapons,
            distance=distance,
            overwatch=True,
            waaagh_active=game_state.waaagh_active,
            terrain_list=game_state.terrain,
            attached_characters=game_state.get_attached_leaders(target.instance_id),
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    _, _, secondary_objectives_completed = apply_damage_to_units(
        game_state,
        overwatch_result.get("damage_by_unit") or {target.instance_id: int(overwatch_result["damage"])},
        shooter.team,
        shooter.instance_id,
    )
    return {
        "overwatch_prompt": False,
        "overwatch_result": overwatch_result,
        "game_state": enter_engine_shooting_phase(game_state),
        "secondary_objectives_completed": secondary_objectives_completed,
    }


def start_engine_fight(request: EngineEndTurnRequest):
    state_data = request.model_dump()
    state_data["phase"] = "Fight"
    game_state = build_engine_game_state(state_data)
    for unit in [*game_state.player_1_units, *game_state.player_2_units]:
        unit.has_fought = False
    game_state.counteroffensive_unit_id = None
    game_state.fight_last_unit_team = None
    units = [*game_state.player_1_units, *game_state.player_2_units]
    game_state.fight_pile_in_unit_ids = [
        unit.instance_id
        for unit in units
        if unit.is_deployed
        and unit.current_wounds > 0
        and not unit.has_fought
        and any(
            enemy.team != unit.team
            and enemy.is_deployed
            and enemy.current_wounds > 0
            and within_engagement_range(unit, enemy)
            for enemy in units
        )
    ]
    game_state.fight_pile_in_player = request.active_player
    game_state.fight_active_player = request.active_player
    game_state.fight_available_unit_ids = []
    advance_fight_pile_in(game_state)
    return asdict(game_state)


def skip_engine_fight_pile_in(request: EngineFightPileInRequest):
    game_state = build_engine_game_state(request.model_dump(exclude={"finish_player"}))
    try:
        advance_fight_pile_in(game_state, finish_player=request.finish_player)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return asdict(game_state)


def score_engine_primary(request: EngineEndTurnRequest):
    if request.phase != "Command":
        raise HTTPException(
            status_code=409,
            detail="Primary objectives can only be scored at the end of the Command phase.",
        )
    game_state = build_engine_game_state(request.model_dump())
    battle_shock_results = (
        resolve_battle_shock_tests(game_state) if game_state.battle_shock_pending_unit_ids else []
    )
    calculate_primary_score(game_state, request.active_player)
    game_state.phase = "Movement"
    game_state.teleport_assault_available = False
    return {"game_state": asdict(game_state), "battle_shock_results": battle_shock_results}


def activate_engine_fight_unit(request: EngineFightActivationRequest):
    game_state = build_engine_game_state(
        request.model_dump(exclude={"unit_id"})
    )
    try:
        complete_fight_activation(game_state, request.unit_id)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return asdict(game_state)


def end_engine_turn(request: EngineEndTurnRequest):
    if request.phase == "Fight" and request.fight_pile_in_player is not None:
        raise HTTPException(
            status_code=409,
            detail="Complete both players' Pile-In moves before ending the turn.",
        )
    if request.phase == "Fight" and request.fight_available_unit_ids:
        raise HTTPException(
            status_code=409,
            detail="Complete all eligible Fight activations before ending the turn.",
        )
    state_data = request.model_dump()
    game_state = build_engine_game_state(state_data)
    coherency_log: list[str] = []
    for unit in [*game_state.player_1_units, *game_state.player_2_units]:
        while not check_unit_coherency(unit)[0]:
            living_models = [model for model in unit.models if model.wounds > 0]
            if not living_models:
                break

            def isolation_score(model: Model) -> float:
                distances = [
                    math.hypot(model.x - other.x, model.y - other.y)
                    for other in living_models
                    if other.model_id != model.model_id
                    and abs(model.z - other.z) <= 5
                ]
                return min(distances, default=math.inf)

            casualty = max(living_models, key=isolation_score)
            unit.models.remove(casualty)
            unit.current_wounds = max(0, unit.current_wounds - casualty.wounds)
            if unit.models:
                unit.x, unit.y = unit_model_center(unit)
                unit.z = sum(model.z for model in unit.models) / len(unit.models)
            coherency_log.append(
                f"{unit.name} lost model {casualty.model_id} to regain Unit Coherency."
            )
    calculate_primary_score(game_state, request.active_player)
    if request.active_player == 2:
        for unit in [*game_state.player_1_units, *game_state.player_2_units]:
            unit.has_fought = False
            unit.has_moved = False
            unit.has_advanced = False
            unit.advance_movement = 0.0
            unit.has_fallen_back = False
            unit.cannot_charge_this_turn = False
            unit.remained_stationary = False
        game_state.fight_available_unit_ids = []
        game_state.fight_active_player = 1
        game_state.fight_pile_in_player = None
        game_state.fight_pile_in_unit_ids = []

    next_active_player = 3 - request.active_player
    incoming_units = (
        game_state.player_1_units
        if next_active_player == 1
        else game_state.player_2_units
    )
    # Auras come first: Shadow of Chaos healing and its Battle-shock bonus both
    # apply to this Command phase's tests.
    game_state.synaptic_imperative = None
    game_state.aura_log = get_active_auras(game_state, next_active_player, "Command")
    # Battle-shock step: tests wait for the incoming player, who may use INSANE
    # BRAVERY (15.04) before rolling. Scoring resolves any tests left untaken.
    queue_battle_shock_tests(game_state, next_active_player)
    for unit in [*game_state.player_1_units, *game_state.player_2_units]:
        if EPIC_CHALLENGE_BUFF in unit.turn_buffs:
            unit.turn_buffs.remove(EPIC_CHALLENGE_BUFF)
    game_state.counteroffensive_unit_id = None
    game_state.fight_last_unit_team = None
    outgoing_units = (
        game_state.player_1_units
        if request.active_player == 1
        else game_state.player_2_units
    )
    for unit in outgoing_units:
        unit.turn_buffs = []
    game_state.orders_issued = []
    # A reserved charge die does not carry over into the next turn.
    game_state.fate_die_value = None
    game_state.fate_die_roll_type = None
    game_state.miracle_die_unit_id = None
    if request.active_player == 2 and request.turn < 5:
        grant_miracle_die(game_state)
    for unit in incoming_units:
        unit.has_charged = False
        unit.has_shot = False

    game_state.waaagh_active = False
    game_state.active_doctrine = None
    clear_katah_effects(game_state)      # ka'tah effects last until the end of the turn
    game_state.doctrina_imperative = None
    game_state.reanimation_used = False
    game_state.trigger_army_rules(next_active_player)
    game_state.teleport_assault_available = player_has_army_rule(
        game_state, next_active_player, "grey-knights"
    )
    updated_state = asdict(game_state)

    command_state = GameState(
        player_1_cp=game_state.player_1_cp,
        player_2_cp=game_state.player_2_cp,
    )
    command_state.gain_cp(1)
    command_state.gain_cp(2)
    updated_state["player_1_cp"] = command_state.player_1_cp
    updated_state["player_2_cp"] = command_state.player_2_cp
    if request.active_player == 2:
        updated_state["turn"] += 1
    updated_state["active_player"] = next_active_player
    updated_state["phase"] = "Command"
    updated_state["secondary_hand"] = updated_state[
        f"player_{next_active_player}_secondary_hand"
    ].copy()
    if request.active_player == 2 and request.turn >= 5:
        if game_state.player_1_vp > game_state.player_2_vp:
            updated_state["winner"] = "Player 1"
        elif game_state.player_2_vp > game_state.player_1_vp:
            updated_state["winner"] = "Player 2"
        else:
            updated_state["winner"] = "Draw"
    updated_state["coherency_log"] = coherency_log
    return updated_state


def use_engine_teleport_assault(request: EngineTeleportAssaultRequest):
    if request.phase != "Command" or not request.teleport_assault_available:
        raise HTTPException(
            status_code=409,
            detail="Teleport Assault is only available as the turn passes to the Grey Knights player.",
        )
    game_state = build_engine_game_state(request.model_dump(exclude={"instance_ids"}))
    try:
        teleport_assault(game_state, request.active_player, request.instance_ids)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return asdict(game_state)


def trigger_engine_reanimation(request: EngineReanimationRequest):
    if request.phase != "Command":
        raise HTTPException(
            status_code=409,
            detail="Reanimation Protocols can only be triggered during the Command phase.",
        )
    if request.reanimation_used:
        raise HTTPException(
            status_code=409,
            detail="Reanimation Protocols have already been triggered this phase.",
        )
    state_data = request.model_dump()
    state_data["player_1_units"] = [
        BoardUnit(**unit) for unit in state_data["player_1_units"]
    ]
    state_data["player_2_units"] = [
        BoardUnit(**unit) for unit in state_data["player_2_units"]
    ]
    state_data["terrain"] = [
        Terrain(**terrain) for terrain in state_data["terrain"]
    ]
    game_state = GameState(**state_data)
    reanimation_log = game_state.trigger_reanimation()
    game_state.reanimation_used = True
    return {
        "game_state": asdict(game_state),
        "reanimation_log": reanimation_log,
    }


def shoot_engine_attack(request: EngineShootRequest):
    weapons = list(request.weapons) or ([request.weapon] if request.weapon is not None else [])
    if not weapons:
        raise HTTPException(status_code=422, detail="Choose a weapon to attack with.")
    melee_weapons = [weapon for weapon in weapons if not is_ranged_weapon(weapon)]
    is_melee = bool(melee_weapons)
    if is_melee and len(weapons) > 1:
        raise HTTPException(status_code=422, detail="A melee attack uses one weapon at a time.")
    if not is_melee:
        # Aquilan Shield + Salvus (Favoured Ka'tah): the unit's ranged attacks have +6" R.
        range_bonus = katah_range_bonus(request.kata_stance, request.attacker_detachment_id)
        weapons = [weapon_with_range_bonus(weapon, range_bonus) for weapon in weapons]
    if not is_melee and request.attacker_has_shot:
        raise HTTPException(
            status_code=409,
            detail="This unit has already shot this turn.",
        )
    if (
        not is_melee
        and request.attacker_has_advanced
        and request.active_doctrine != "Devastator"
    ):
        raise HTTPException(
            status_code=409,
            detail="This unit cannot shoot after Advancing without Devastator Doctrine.",
        )
    if not is_melee and request.target_lone_operative_range is not None:
        distance_to_target = math.hypot(
            request.attacker_x - request.target_x,
            request.attacker_y - request.target_y,
        )
        if distance_to_target > request.target_lone_operative_range:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Lone Operative: this unit is not visible unless the attacker is within "
                    f"{request.target_lone_operative_range:g}\"."
                ),
            )

    attacker = BoardUnit(
        instance_id=request.attacker_id,
        name=request.attacker_name,
        team=1,
        faction_id=request.attacker_faction_id,
        active_auras=request.attacker_active_auras,
        turn_buffs=request.attacker_turn_buffs,
        current_wounds=request.attacker_current_wounds,
        max_wounds=request.attacker_max_wounds,
        model_count=request.attacker_model_count,
        base_size=request.attacker_base_size,
        models=request.attacker_models,
        leadership=request.attacker_leadership,
        x=request.attacker_x,
        y=request.attacker_y,
        z=request.attacker_z,
        keywords=request.attacker_keywords,
        enhancement=request.attacker_enhancement,
        attacks_bonus=request.attacker_attacks_bonus,
        has_shot=request.attacker_has_shot,
        katah_active=request.kata_stance,
    )
    print(f"Attacker Model Count: {get_model_count(attacker)}")
    attached_leader = (
        BoardUnit(
            instance_id=f"{request.attacker_id}-leader",
            name=request.attacker_leader_name,
            team=1,
            current_wounds=1,
            max_wounds=1,
            keywords=request.attacker_leader_keywords,
        )
        if request.attacker_leader_name is not None
        else None
    )
    target = BoardUnit(
        instance_id=request.target_id,
        name=request.target_name,
        team=2,
        is_attached_leader=request.target_is_attached_leader,
        active_auras=request.target_active_auras,
        judgement_tokens=request.target_judgement_tokens,
        current_wounds=request.target_current_wounds,
        max_wounds=request.target_max_wounds,
        model_count=request.target_model_count,
        base_size=request.target_base_size,
        models=request.target_models,
        toughness=request.target_toughness,
        save=request.target_save,
        invulnerable_save=request.target_invulnerable_save,
        feel_no_pain=request.target_feel_no_pain,
        keywords=request.target_keywords,
        enhancement=request.target_enhancement,
        wounds_per_model=request.target_wounds_per_model,
        x=request.target_x,
        y=request.target_y,
        z=request.target_z,
        katah_active=request.target_katah,
    )
    try:
        # A weapon is in range when the closest models are within its range.
        # Weapons that cannot reach the target do not fire; the rest still do.
        distance = get_closest_model_distance(attacker, target)
        weapons = [
            weapon for weapon in weapons
            if (weapon_range := get_weapon_range(weapon)) is None or distance <= weapon_range
        ]
        if not weapons:
            raise HTTPException(
                status_code=422,
                detail="Target is out of weapon range.",
            )
        terrain = [Terrain(**piece) for piece in request.terrain]
        if (
            not is_melee
            and not check_line_of_sight(attacker, target, terrain)
        ):
            raise HTTPException(
                status_code=422,
                detail="Line of Sight blocked by terrain.",
            )
        faction_id = normalize_army_rule_faction(request.attacker_faction_id)
        if faction_id == "chaos-space-marines" and request.dark_pact_choice is None:
            raise HTTPException(
                status_code=409,
                detail="Choose a Dark Pact before this unit attacks.",
            )
        if faction_id != "chaos-space-marines" and request.dark_pact_choice is not None:
            raise HTTPException(status_code=422, detail="Dark Pacts are only available to Chaos Space Marines.")
        dark_pact_result = None
        attack_weapons = [dict(weapon) for weapon in weapons]
        if faction_id == "chaos-space-marines":
            pact_rolls = [random.randint(1, 6), random.randint(1, 6)]
            pact_passed = sum(pact_rolls) >= attacker.leadership
            pact_damage = 0
            if pact_passed:
                # The Pact is made once for the unit and applies to every weapon it attacks with.
                for attack_weapon in attack_weapons:
                    attack_weapon["keywords"] = [
                        *attack_weapon.get("keywords", []),
                        "Lethal Hits" if request.dark_pact_choice == "Lethal Hits" else "Sustained Hits 1",
                    ]
            else:
                pact_damage = calculate_mortal_wounds(
                    attacker,
                    random.randint(1, 3),
                )["damage"]
            dark_pact_result = {
                "choice": request.dark_pact_choice,
                "leadership": attacker.leadership,
                "rolls": pact_rolls,
                "passed": pact_passed,
                "mortal_damage": pact_damage,
                "attacker_current_wounds": attacker.current_wounds,
            }
        target_characters = [
            BoardUnit(**{**unit, "team": 2}) for unit in request.target_attached_characters
        ]
        if is_melee:
            melee_result = resolve_melee(
                attacker,
                target,
                attack_weapons[0],
                attached_leader,
                attached_characters=target_characters,
                precision_character_id=request.precision_character_id,
                detachment_id=request.attacker_detachment_id,
                has_attached_character=request.attacker_has_attached_character,
                waaagh_active=request.waaagh_active,
                kata_stance=request.kata_stance,
                doctrina_imperative=request.doctrina_imperative,
            )
            melee_result["weapon_name"] = str(attack_weapons[0].get("name", "Weapon"))
            result = combine_weapon_results([melee_result])
            result["dark_pact"] = dark_pact_result
            result["attacker_current_wounds"] = attacker.current_wounds
            return result
        result = calculate_shooting_volley(
            attacker,
            target,
            attack_weapons,
            distance=distance,
            attached_leader=attached_leader,
            detachment_id=request.attacker_detachment_id,
            has_attached_character=request.attacker_has_attached_character,
            waaagh_active=request.waaagh_active,
            terrain_list=terrain,
            kata_stance=request.kata_stance,
            doctrina_imperative=request.doctrina_imperative,
            target_smokescreen=request.target_smokescreen,
            attached_characters=target_characters,
            precision_character_id=request.precision_character_id,
        )
        attacker.has_shot = True
        result["has_shot"] = attacker.has_shot
        result["dark_pact"] = dark_pact_result
        result["attacker_current_wounds"] = attacker.current_wounds
        return result
    except TypeError as error:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid terrain data: {error}",
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def validate_combat_dice(request: EngineCombatRerollRequest) -> None:
    combat_dice = (
        (request.hit_rolls, request.hit_results),
        (request.wound_rolls, request.wound_results),
        (request.save_rolls, request.save_results),
    )
    if any(len(rolls) != len(results) for rolls, results in combat_dice):
        raise HTTPException(
            status_code=422,
            detail="Combat roll and result counts must match.",
        )
    if request.damage_rolls and len(request.damage_rolls) != len(request.save_results):
        raise HTTPException(
            status_code=422,
            detail="Damage rolls must correspond to the save rolls.",
        )
    if request.damage_values and len(request.damage_values) != len(request.save_results):
        raise HTTPException(
            status_code=422,
            detail="Damage values must correspond to the save rolls.",
        )


def reroll_one(index: int) -> Callable[[list[int], list[bool], int], tuple[list[int], list[bool]]]:
    """Command Re-roll (15.02): re-roll the single die at `index`. Results are
    recomputed by recalculate_combat with the stage's own success rule."""
    def update(rolls: list[int], results: list[bool], target: int) -> tuple[list[int], list[bool]]:
        updated_rolls = list(rolls)
        updated_rolls[index] = random.randint(1, 6)
        return updated_rolls, list(results)
    return update


def command_reroll_index(request: EngineCombatRerollRequest) -> int:
    """Which die a Command Re-roll re-rolls, after checking the re-roll is legal.

    Rules: 15.02 (one die, chosen by the player; the first failed die if none is
    chosen) and 01.05.02 (a dice can never be re-rolled more than once).
    """
    rolls, results = {
        "hit": (request.hit_rolls, request.hit_results),
        "wound": (request.wound_rolls, request.wound_results),
        "save": (request.save_rolls, request.save_results),
    }[request.stage]
    if request.roll_index is None:
        index = next((i for i, succeeded in enumerate(results) if not succeeded), None)
        if index is None:
            raise HTTPException(
                status_code=422,
                detail=f"There are no failed {request.stage} rolls to re-roll.",
            )
    else:
        index = request.roll_index
        if index >= len(rolls):
            raise HTTPException(status_code=422, detail=f"There is no {request.stage} roll at that position.")
    _, _, _, twin_linked, _ = weapon_keyword_rules({"keywords": request.weapon_keywords})
    if request.stage == "wound" and twin_linked and not results[index]:
        raise HTTPException(
            status_code=409,
            detail="That wound roll was already re-rolled by Twin-linked; a dice can never be re-rolled more than once.",
        )
    return index


def reroll_engine_combat_dice(request: EngineCombatRerollRequest):
    cp_field = f"player_{request.rerolling_player}_cp"
    command_points = getattr(request, cp_field)
    if command_points < 1:
        raise HTTPException(
            status_code=409,
            detail="The player using Command Re-roll has no CP.",
        )
    validate_combat_dice(request)
    index = command_reroll_index(request)

    result = recalculate_combat(request, reroll_one(index))
    result["player_1_cp"] = request.player_1_cp - (
        1 if request.rerolling_player == 1 else 0
    )
    result["player_2_cp"] = request.player_2_cp - (
        1 if request.rerolling_player == 2 else 0
    )
    return result


def substitute_engine_miracle_combat_roll(request: EngineMiracleCombatRequest):
    combat = request.combat
    validate_combat_dice(combat)
    stage_rolls = {
        "hit": combat.hit_rolls,
        "wound": combat.wound_rolls,
        "save": combat.save_rolls,
    }[combat.stage]
    if request.roll_index >= len(stage_rolls):
        raise HTTPException(status_code=422, detail=f"There is no {combat.stage} roll at that position.")

    game_state = build_engine_game_state(request.game_state.model_dump())
    try:
        value = spend_miracle_die(
            game_state,
            combat.rerolling_player,
            request.die_index,
            request.unit_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    def substitute_die(rolls: list[int], results: list[bool], target: int) -> tuple[list[int], list[bool]]:
        updated_rolls = list(rolls)
        updated_rolls[request.roll_index] = value
        return updated_rolls, [roll >= target for roll in updated_rolls]

    return {
        "game_state": asdict(game_state),
        "combat_result": recalculate_combat(combat, substitute_die),
        "value": value,
    }


def recalculate_combat(
    request: EngineCombatRerollRequest,
    update_stage_dice: Callable[[list[int], list[bool], int], tuple[list[int], list[bool]]],
) -> dict[str, Any]:
    """Change one stage's dice, then re-resolve everything after that stage.

    Uses the same 11th-edition rules as engine.state.calculate_shooting:
    05.01 (unmodified 1 fails / 6 is a Critical Hit), 24.03 Anti critical wounds,
    24.10 Devastating Wounds (after normal damage, one model per critical wound).
    Attacks in progress are never snap shooting, so every unmodified 6 is critical.
    """
    hit_rolls = list(request.hit_rolls)
    hit_results = list(request.hit_results)
    wound_rolls = list(request.wound_rolls)
    wound_results = list(request.wound_results)
    save_rolls = list(request.save_rolls)
    save_results = list(request.save_results)
    lethal_hits, sustained_hits, _, twin_linked, devastating_wounds = weapon_keyword_rules(
        {"keywords": request.weapon_keywords}
    )
    critical_wound_on = request.critical_wound_on

    def hit_succeeds(roll: int) -> bool:
        return roll == 6 or (roll != 1 and roll >= request.hit_target)

    def wound_succeeds(roll: int) -> bool:
        return roll >= critical_wound_on or (roll != 1 and roll >= request.wound_target)

    def save_succeeds(roll: int) -> bool:
        return roll != 1 and roll >= request.save_target

    attached = [BoardUnit(**{**unit, "team": 2}) for unit in request.attached_units]

    def roll_saves(count: int) -> tuple[list[int], list[bool]]:
        rolls = [random.randint(1, 6) for _ in range(max(0, count))]
        return rolls, [save_succeeds(roll) for roll in rolls]

    def count_devastating(rolls: list[int]) -> int:
        return sum(roll >= critical_wound_on for roll in rolls) if devastating_wounds else 0

    lethal_wounds = request.lethal_wounds
    additional_hits = sum(roll == 6 for roll in hit_rolls) * sustained_hits

    if request.stage == "hit":
        hit_rolls, _ = update_stage_dice(hit_rolls, hit_results, request.hit_target)
        hit_results = [hit_succeeds(roll) for roll in hit_rolls]
        critical_hits = sum(roll == 6 for roll in hit_rolls)
        additional_hits = critical_hits * sustained_hits
        lethal_wounds = critical_hits if lethal_hits else 0
        wound_rolls = [
            random.randint(1, 6)
            for _ in range(sum(hit_results) + additional_hits - lethal_wounds)
        ]
        if twin_linked:
            wound_rolls = [
                roll if wound_succeeds(roll) else random.randint(1, 6)
                for roll in wound_rolls
            ]
        wound_results = [wound_succeeds(roll) for roll in wound_rolls]
        devastating_wound_count = count_devastating(wound_rolls)
        save_rolls, save_results = roll_saves(sum(wound_results) + lethal_wounds - devastating_wound_count)
    elif request.stage == "wound":
        wound_rolls, _ = update_stage_dice(wound_rolls, wound_results, request.wound_target)
        wound_results = [wound_succeeds(roll) for roll in wound_rolls]
        devastating_wound_count = count_devastating(wound_rolls)
        save_rolls, save_results = roll_saves(sum(wound_results) + lethal_wounds - devastating_wound_count)
    else:
        devastating_wound_count = count_devastating(wound_rolls)
        save_rolls, _ = update_stage_dice(save_rolls, save_results, request.save_target)
        save_results = [save_succeeds(roll) for roll in save_rolls]

    hits = sum(hit_results) + additional_hits
    wounds = sum(wound_results) + lethal_wounds
    damage_expression = request.damage_characteristic or str(request.damage_per_wound)
    if attached:
        return recalculate_attached_unit_damage(
            request, attached, damage_expression,
            {
                "attack_rolls": request.attack_rolls,
                "hit_rolls": hit_rolls,
                "hit_results": hit_results,
                "hits": hits,
                "additional_hits": additional_hits,
                "hit_target": request.hit_target,
                "wound_rolls": wound_rolls,
                "wound_results": wound_results,
                "wounds": wounds,
                "lethal_wounds": lethal_wounds,
                "devastating_wounds": devastating_wound_count,
                "wound_target": request.wound_target,
                "critical_wound_on": critical_wound_on,
                "damage_per_wound": request.damage_per_wound,
                "damage_characteristic": damage_expression,
                "modifiers": request.modifiers,
            },
            save_rolls,
        )
    failed_saves = sum(not saved for saved in save_results)

    # Devastating Wounds: keep the mortal wounds already rolled when only saves change.
    if request.stage == "save":
        mortal_wound_dice = list(request.mortal_wound_dice)
        mortal_damage_values = list(request.mortal_damage_values) or (
            [request.mortal_wounds] if request.mortal_wounds else []
        )
        preset_mortal_fnp = list(request.mortal_fnp_rolls)
    else:
        mortal_wound_dice = []
        mortal_damage_values = []
        for _ in range(devastating_wound_count):
            individual_rolls: list[int] = []
            mortal_damage_values.append(roll_damage(damage_expression, individual_rolls))
            mortal_wound_dice.extend(individual_rolls)
        preset_mortal_fnp = []
    mortal_wounds = sum(mortal_damage_values)

    if request.stage == "save" and request.damage_values:
        damage_rolls = list(request.damage_rolls) or [None] * len(save_results)
        damage_values = list(request.damage_values)
        for index, saved in enumerate(save_results):
            if saved:
                damage_rolls[index] = None
                damage_values[index] = 0
            elif damage_values[index] == 0:
                individual_rolls = []
                damage_values[index] = roll_damage(damage_expression, individual_rolls)
                damage_rolls[index] = sum(individual_rolls) if individual_rolls else None
    else:
        damage_rolls = []
        damage_values = []
        for saved in save_results:
            if saved:
                damage_rolls.append(None)
                damage_values.append(0)
                continue
            individual_rolls = []
            damage_values.append(roll_damage(damage_expression, individual_rolls))
            damage_rolls.append(sum(individual_rolls) if individual_rolls else None)

    damage_target = BoardUnit(
        instance_id="reroll-target",
        name=request.target_name,
        team=2,
        current_wounds=max(0, request.target_current_wounds),
        max_wounds=max(0, request.target_current_wounds),
        model_count=request.target_model_count,
        wounds_per_model=request.target_wounds_per_model,
        feel_no_pain=request.target_feel_no_pain,
    )
    set_model_count(
        damage_target,
        math.ceil(damage_target.current_wounds / max(1, damage_target.wounds_per_model)),
    )
    (
        normal_damage,
        applied_damage_values,
        normal_fnp_rolls,
        normal_fnp_results,
    ) = apply_damage_by_model_with_fnp(damage_target, damage_values)
    mortal_damage, mortal_fnp_rolls, mortal_fnp_results = apply_devastating_mortal_wounds(
        damage_target,
        damage_target.current_wounds - normal_damage,
        mortal_damage_values,
        preset_fnp_rolls=preset_mortal_fnp,
    )
    fnp_rolls = normal_fnp_rolls + mortal_fnp_rolls
    fnp_results = normal_fnp_results + mortal_fnp_results
    damage = mortal_damage + normal_damage
    wound_label = "wound" if failed_saves == 1 else "wounds"
    result = {
        "attack_rolls": request.attack_rolls,
        "hit_rolls": hit_rolls,
        "hit_results": hit_results,
        "hits": hits,
        "additional_hits": additional_hits,
        "hit_target": request.hit_target,
        "wound_rolls": wound_rolls,
        "wound_results": wound_results,
        "wounds": wounds,
        "lethal_wounds": lethal_wounds,
        "devastating_wounds": devastating_wound_count,
        "wound_target": request.wound_target,
        "critical_wound_on": critical_wound_on,
        "save_rolls": save_rolls,
        "save_results": save_results,
        "save_target": request.save_target,
        "failed_saves": failed_saves,
        "damage_per_wound": request.damage_per_wound,
        "damage_characteristic": damage_expression,
        "damage_rolls": damage_rolls,
        "damage_values": damage_values,
        "applied_damage_values": applied_damage_values,
        "modifiers": request.modifiers,
        "damage": damage,
        "target_current_wounds": request.target_current_wounds - damage,
        "mortal_wounds": mortal_wounds,
        "mortal_damage": mortal_damage,
        "mortal_wound_dice": mortal_wound_dice,
        "mortal_damage_values": mortal_damage_values,
        "mortal_fnp_rolls": mortal_fnp_rolls,
        "fnp_rolls": fnp_rolls,
        "fnp_results": fnp_results,
        "fnp_target": request.target_feel_no_pain,
        "log": (
            f"{request.attacker_name} caused {failed_saves} unsaved {wound_label} "
            f"({damage} damage) to {request.target_name}."
        ),
    }
    return result


def recalculate_attached_unit_damage(
    request: EngineCombatRerollRequest,
    attached: list[BoardUnit],
    damage_expression: str,
    partial: dict[str, Any],
    save_rolls: list[int],
) -> dict[str, Any]:
    """Re-resolve saves and damage against an attached unit (05.03, 19) after a re-roll.
    Mortal wounds and damage already rolled are kept when only saves changed."""
    bodyguard, characters = attached[0], attached[1:]
    groups = attached_unit_groups(bodyguard, characters, request.precision_character_id)
    keep_rolled = request.stage == "save"
    if keep_rolled:
        mortal_wound_dice = list(request.mortal_wound_dice)
        mortal_damage_values = list(request.mortal_damage_values)
    else:
        mortal_wound_dice = []
        mortal_damage_values = []
        for _ in range(partial["devastating_wounds"]):
            individual_rolls: list[int] = []
            mortal_damage_values.append(roll_damage(damage_expression, individual_rolls))
            mortal_wound_dice.extend(individual_rolls)
    preset_damage: list[int | None] | None = None
    if keep_rolled and request.damage_values:
        preset_damage = [value or None for value in request.damage_values]
    allocation = resolve_attached_unit_allocation(
        groups,
        save_rolls,
        request.weapon_ap,
        damage_expression,
        mortal_damage_values,
        invulnerable_overrides={bodyguard.instance_id: request.bodyguard_invulnerable_save},
        preset_damage=preset_damage,
        preset_mortal_fnp=list(request.mortal_fnp_rolls) if keep_rolled else None,
    )
    damage_by_unit = allocation["damage_by_unit"]
    damage = sum(damage_by_unit.values())
    failed_saves = sum(not saved for saved in allocation["save_results"])
    wound_label = "wound" if failed_saves == 1 else "wounds"
    return {
        **partial,
        "save_rolls": save_rolls,
        "save_results": allocation["save_results"],
        "save_target": allocation["save_targets"][0] if allocation["save_targets"] else request.save_target,
        "save_targets": allocation["save_targets"],
        "save_allocation": allocation["save_allocation"],
        "failed_saves": failed_saves,
        "damage_rolls": allocation["damage_rolls"],
        "damage_values": allocation["damage_values"],
        "applied_damage_values": allocation["applied_damage_values"],
        "damage": damage,
        "damage_by_unit": damage_by_unit,
        "target_current_wounds": request.target_current_wounds - damage_by_unit.get(bodyguard.instance_id, 0),
        "mortal_wounds": sum(mortal_damage_values),
        "mortal_damage": allocation["mortal_damage"],
        "mortal_wound_dice": mortal_wound_dice,
        "mortal_damage_values": mortal_damage_values,
        "mortal_fnp_rolls": allocation["mortal_fnp_rolls"],
        "fnp_rolls": allocation["fnp_rolls"] + allocation["mortal_fnp_rolls"],
        "fnp_results": allocation["fnp_results"] + allocation["mortal_fnp_results"],
        "fnp_target": request.target_feel_no_pain,
        "log": (
            f"{request.attacker_name} caused {failed_saves} unsaved {wound_label} "
            f"({damage} damage) to {request.target_name}'s attached unit."
        ),
    }


def spend_engine_miracle_die(request: EngineSpendMiracleDieRequest):
    if request.phase != "Charge":
        raise HTTPException(status_code=409, detail="Miracle Dice are reserved here for Charge rolls only.")
    game_state = build_engine_game_state(request.model_dump(exclude={"die_index", "unit_id"}))
    if game_state.fate_die_value is not None:
        raise HTTPException(status_code=409, detail="A die is already reserved for a charge roll.")
    try:
        value = spend_miracle_die(game_state, request.active_player, request.die_index, request.unit_id)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    game_state.fate_die_value = value
    game_state.fate_die_roll_type = "charge"
    game_state.miracle_die_unit_id = request.unit_id
    return {"game_state": asdict(game_state), "value": value}


def spend_engine_pain_tokens(request: EngineSpendPainTokensRequest):
    game_state = build_engine_game_state(request.model_dump(exclude={"unit_id", "buff"}))
    try:
        spent = spend_pain_tokens(game_state, request.active_player, request.unit_id, request.buff)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"game_state": asdict(game_state), "spent": spent, "buff": request.buff}


def issue_engine_order(request: EngineIssueOrderRequest):
    if request.phase != "Command":
        raise HTTPException(status_code=409, detail="Orders can only be issued in the Command phase.")
    game_state = build_engine_game_state(
        request.model_dump(exclude={"officer_id", "target_id", "order"})
    )
    try:
        issue_order(
            game_state,
            request.active_player,
            request.officer_id,
            request.target_id,
            request.order,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return asdict(game_state)


def spend_engine_fate_die(request: EngineSpendFateDieRequest):
    game_state = build_engine_game_state(request.model_dump(exclude={"die_index", "roll_type"}))
    if game_state.fate_dice_player != request.active_player:
        raise HTTPException(status_code=409, detail="The active player has no Fate Dice pool.")
    if game_state.fate_die_value is not None:
        raise HTTPException(status_code=409, detail="A Fate Die is already reserved for a roll.")
    if request.die_index >= len(game_state.fate_dice_pool):
        raise HTTPException(status_code=422, detail="Fate Die index is outside the available pool.")
    value = game_state.fate_dice_pool.pop(request.die_index)
    game_state.fate_die_value = value
    game_state.fate_die_roll_type = request.roll_type
    return {
        "game_state": asdict(game_state),
        "value": value,
        "roll_type": request.roll_type,
    }


def spend_engine_blood_tithe(request: EngineSpendBloodTitheRequest):
    game_state = build_engine_game_state(request.model_dump(exclude={"buff"}))
    if game_state.blood_tithe_player != request.active_player:
        raise HTTPException(status_code=409, detail="The active player has no Blood Tithe pool.")
    cost = 1 if request.buff == "feel-no-pain" else 2
    if game_state.blood_tithe_points < cost:
        raise HTTPException(status_code=409, detail="Not enough Blood Tithe points for that buff.")
    game_state.blood_tithe_points -= cost
    if request.buff == "feel-no-pain":
        for unit in game_state.player_1_units if request.active_player == 1 else game_state.player_2_units:
            if unit.current_wounds > 0 and (unit.feel_no_pain is None or unit.feel_no_pain > 6):
                unit.feel_no_pain = 6
    else:
        game_state.blood_tithe_charge_bonus += 1
    return {"game_state": asdict(game_state), "spent": cost, "buff": request.buff}


def register_engine_unit_destruction(request: EngineUnitDestroyedRequest):
    game_state = build_engine_game_state(
        request.model_dump(exclude={"destroyed_unit_id", "destroyer_id"})
    )
    unit = next(
        (candidate for candidate in [*game_state.player_1_units, *game_state.player_2_units]
         if candidate.instance_id == request.destroyed_unit_id),
        None,
    )
    if (
        unit is None
        or unit.team == request.active_player
        or unit.current_wounds <= 0
        or unit.instance_id in game_state.blood_tithe_registered_destructions
    ):
        raise HTTPException(status_code=422, detail="Destruction event must identify a living enemy unit.")
    points = register_unit_destruction(
        game_state,
        request.active_player,
        unit.faction_id,
        unit.instance_id,
        destroyer_id=request.destroyer_id,
    )
    completed = score_secondary_missions(game_state, request.active_player, unit)
    return {
        "game_state": asdict(game_state),
        "blood_tithe_points": points,
        "secondary_objectives_completed": completed,
    }


def resolve_engine_charge(request: EngineChargeRequest):
    if request.phase != "Charge":
        raise HTTPException(
            status_code=409,
            detail="Charges can only be resolved during the Charge phase.",
        )
    game_state = build_engine_game_state(request.model_dump(
        exclude={"attacker_id", "attacker_name", "target_id", "target_name", "distance", "fate_die", "charge_rolls"}
    ))
    units = [*game_state.player_1_units, *game_state.player_2_units]
    attacker = next(
        (unit for unit in units if unit.instance_id == request.attacker_id),
        None,
    )
    target = next(
        (unit for unit in units if unit.instance_id == request.target_id),
        None,
    )
    if attacker is None or target is None:
        raise HTTPException(status_code=404, detail="Charging or target unit was not found.")
    if stratagem_used_this_phase(game_state, "heroic-intervention"):
        raise HTTPException(
            status_code=409,
            detail="Heroic Intervention is used at the end of the Charge phase; no more charges can be made.",
        )
    if request.fate_die is not None and (
        request.active_player not in (game_state.fate_dice_player, game_state.miracle_dice_player)
        or (
            game_state.miracle_dice_player == request.active_player
            and game_state.miracle_die_unit_id != request.attacker_id
        )
        or game_state.fate_die_value != request.fate_die
        or game_state.fate_die_roll_type != "charge"
    ):
        raise HTTPException(status_code=409, detail="That Fate Die is not available for a charge roll.")
    # Measured between the closest models; the 2D6 charge roll must reach this distance.
    actual_distance = get_closest_model_distance(attacker, target)
    if actual_distance > 12:
        raise HTTPException(status_code=422, detail="Charge target is more than 12 inches away.")
    if attacker.team != request.active_player or target.team == attacker.team:
        raise HTTPException(status_code=422, detail="Invalid charging unit or target.")
    if attacker.cannot_charge_this_turn:
        raise HTTPException(
            status_code=422,
            detail="This unit cannot declare a charge this turn after disembarking.",
        )
    if attacker.has_advanced and not (
        game_state.active_doctrine == "Assault"
        or (game_state.waaagh_active and is_ork_unit(attacker))
    ):
        raise HTTPException(
            status_code=409,
            detail="This unit cannot charge after Advancing without Assault Doctrine or WAAAGH!.",
        )
    if target.current_wounds <= 0 or attacker.current_wounds <= 0:
        raise HTTPException(status_code=409, detail="Destroyed units cannot declare or receive a charge.")

    if attacker.current_wounds <= 0 or attacker.is_in_reserves:
        charge_result = {"success": False, "rolls": [], "total": 0}
    else:
        try:
            charge_result = resolve_charge(
                attacker,
                target,
                actual_distance,
                fate_die=request.fate_die,
                dice_rolls=request.charge_rolls or None,
                charge_bonus=(
                    game_state.blood_tithe_charge_bonus
                    if game_state.blood_tithe_player == request.active_player
                    else 0
                ) + (1 if EMPOWER_ADVANCE_CHARGE_BUFF in attacker.turn_buffs else 0),
            )
            if (
                game_state.blood_tithe_player == request.active_player
                and game_state.blood_tithe_charge_bonus
            ):
                game_state.blood_tithe_charge_bonus = 0
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if charge_result["success"]:
            dx = attacker.x - target.x
            dy = attacker.y - target.y
            separation = math.hypot(dx, dy) or 1
            destination_x = target.x + dx / separation * 2
            destination_y = target.y + dy / separation * 2
            translate_unit_models(
                attacker,
                destination_x - attacker.x,
                destination_y - attacker.y,
            )
            attacker.has_charged = True
            attacker.is_in_melee = True
            target.is_in_melee = True
    if request.fate_die is not None:
        game_state.fate_die_value = None
        game_state.fate_die_roll_type = None
        game_state.miracle_die_unit_id = None

    return {
        "overwatch_prompt": False,
        "overwatch_result": None,
        "charge_result": charge_result,
        # HEROIC INTERVENTION (15.11): the defender's units that could intervene
        # at the end of this Charge phase, if they have the CP.
        "heroic_intervention_candidates": [
            {"instance_id": unit.instance_id, "name": unit.name}
            for unit in (
                heroic_intervention_candidates(game_state, 3 - request.active_player)
                if (game_state.player_1_cp if request.active_player == 2 else game_state.player_2_cp) >= 1
                else []
            )
        ],
        "game_state": asdict(game_state),
    }


@app.post("/api/advise")
def get_advice(roster_data: RosterData):
    roster = roster_from_data(roster_data)
    suggestions = get_suggestions(roster, "gunline", ds)
    return {"suggestions": [s.__dict__ for s in suggestions]}


# ---------------------------------------------------------------------------
# Server-authoritative game sessions
#
# The client sends {"game_id": ..., "action_data": {...}} and never game state.
# Each route loads the stored state, checks the action against it, applies it
# with the rules functions above, stores the result and returns it.
# ---------------------------------------------------------------------------

ACTIVE_GAMES_FILE = Path(__file__).resolve().parents[2] / "active_games.json"
# SESSION_BACKEND=json (default; saves to ACTIVE_GAMES_FILE) or redis (REDIS_URL).
ACTIVE_GAMES: SessionStore = create_session_store(json_path=ACTIVE_GAMES_FILE)

# These are the GameState fields that survive between requests. Anything else
# in a rules result (aura_log, cult_ambush_log) only describes that one action.
STATE_FIELDS = frozenset(EngineEndTurnRequest.model_fields)

# A roster may only choose units and options. Stats such as invulnerable_save or
# feel_no_pain come from the datasheets and enhancements on the server.
ROSTER_FIELDS = frozenset({
    "faction_id",
    "subfaction",
    "detachment_id",
    "detachments",
    "points_limit",
    "force_disposition",
    "entries",
})
ROSTER_ENTRY_FIELDS = frozenset({
    "instance_id",
    "datasheet_id",
    "size",
    "points",
    "is_warlord",
    "wargear",
    "enhancement",
    "attached_to",
    "assigned_detachment",
})

EMBARK_RANGE_INCHES = 3.0
BODYGUARD_SCREEN_INCHES = 3.0
BOARD_MAX_X = 82
BOARD_MAX_Y = 58


class EngineActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    game_id: str = Field(min_length=1, max_length=64)
    player_id: int = Field(ge=1, le=2)
    action_data: dict[str, Any] = Field(default_factory=dict)
    # The state_version the client was looking at when it acted. If the game has moved
    # on since, the action is refused with 409 and the current state. Leaving it out
    # skips the check (scripts and older clients).
    client_view_version: int | None = Field(default=None, ge=0)


class EngineActionData(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmptyActionData(EngineActionData):
    pass


class UnitActionData(EngineActionData):
    unit_id: str


class EmbarkActionData(EngineActionData):
    transport_id: str
    passenger_id: str


class DisembarkActionData(EmbarkActionData):
    x: float
    y: float


class DeploymentOrderActionData(EngineActionData):
    winner_role: Literal["attacker", "defender"]


class ShootActionData(EngineActionData):
    attacker_id: str
    target_id: str
    # Only melee attacks pick a weapon. A ranged attack fires every ranged weapon.
    weapon_index: int | None = Field(default=None, ge=0)
    dark_pact_choice: Literal["Lethal Hits", "Sustained Hits"] | None = None
    # [PRECISION] (24.28): which CHARACTER in the target unit takes those attacks first.
    precision_character_id: str | None = None


class CasualtyOrderActionData(EngineActionData):
    unit_id: str
    # The models to remove first, in order (05.04: the owning player selects them).
    model_ids: list[str] = Field(default_factory=list, max_length=100)


class CombatStageActionData(EngineActionData):
    stage: Literal["hit", "wound", "save"]


class CombatRerollActionData(CombatStageActionData):
    # Index into the stage's dice across every weapon, as shown on screen.
    # None re-rolls the first failed die (Command Re-roll re-rolls one die, 15.02).
    roll_index: int | None = Field(default=None, ge=0)


class MiracleCombatActionData(CombatStageActionData):
    die_index: int = Field(ge=0)
    roll_index: int = Field(ge=0)


class ChargeActionData(EngineActionData):
    attacker_id: str
    target_id: str
    use_reserved_die: bool = False


class DeclareChargeActionData(EngineActionData):
    attacker_id: str


def parse_model(model: type[BaseModel], data: dict[str, Any]) -> Any:
    try:
        return model(**data)
    except ValidationError as error:
        raise HTTPException(
            status_code=422,
            detail=error.errors(include_url=False, include_context=False, include_input=False),
        ) from error


def get_session(game_id: str) -> GameSession:
    try:
        return ACTIVE_GAMES.get(game_id)
    except GameNotFound as error:
        raise HTTPException(status_code=404, detail="Game not found. Start a new game.") from error


def token_from_authorization(authorization: str | None) -> str:
    if authorization is None:
        raise HTTPException(status_code=401, detail="A player token is required.")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.casefold() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="A valid Bearer player token is required.")
    return token.strip()


def name_player(session: GameSession, player_id: int, display_name: str | None) -> str:
    """Set a seat's display name, or its default if none is given; 409 on a clash."""
    try:
        return session.set_player_display_name(player_id, display_name)
    except DuplicateDisplayName as error:
        raise HTTPException(
            status_code=409,
            detail=f'The other player is already called "{error}". Choose a different display name.',
        ) from error


def with_display_names(session: GameSession, state: dict[str, Any]) -> dict[str, Any]:
    """Add both players' display names to a game_state sent to a client. They are not
    part of the stored rules state."""
    return {**state, "display_names": session.display_names()}


def authenticate_player_token(
    session: GameSession,
    token: str,
    player_id: int | None = None,
) -> int:
    with session.lock:
        authenticated_player = next(
            (
                candidate
                for candidate, expected in session.player_tokens.items()
                if hmac.compare_digest(token, expected)
            ),
            None,
        )
        if authenticated_player is None:
            logger.info("Rejected unknown player token %s for game %s", token_prefix(token), session.game_id)
            raise HTTPException(status_code=401, detail="Invalid or expired player token.")
        if player_id is not None and authenticated_player != player_id:
            logger.info(
                "Rejected player token %s for game %s: it belongs to player %s, not %s",
                token_prefix(token), session.game_id, authenticated_player, player_id,
            )
            raise HTTPException(status_code=403, detail="Player token does not match the requested player.")
        if authenticated_player == 2 and not session.player_2_joined:
            raise HTTPException(status_code=403, detail="Player 2 has not joined this game.")
        return authenticated_player


def authenticated_engine_action(
    request: EngineActionRequest,
    authorization: str | None = Header(default=None),
) -> EngineActionRequest:
    session = get_session(request.game_id)
    token = token_from_authorization(authorization)
    with session.lock:
        authenticate_player_token(session, token, request.player_id)
        actor_fields = (
            "unit_id",
            "attacker_id",
            "shooter_id",
            "officer_id",
            "transport_id",
            "passenger_id",
            "destroyer_id",
            "character_id",
            "insane_bravery_unit_id",
        )
        actor_ids = [
            request.action_data[field]
            for field in actor_fields
            if isinstance(request.action_data.get(field), str)
        ]
        for field in ("unit_ids", "instance_ids"):
            values = request.action_data.get(field)
            if isinstance(values, list):
                actor_ids.extend(value for value in values if isinstance(value, str))
        for actor_id in actor_ids:
            unit = next(
                (unit for unit in all_units(session.state) if unit.get("instance_id") == actor_id),
                None,
            )
            if unit is not None and unit.get("team") != request.player_id:
                raise HTTPException(status_code=403, detail="You can only act with your own units.")
    return request


def project_game_state(state: dict[str, Any], player_id: int) -> dict[str, Any]:
    projected = copy.deepcopy(state)
    opponent_id = 3 - player_id
    opponent_units_key = f"player_{opponent_id}_units"
    if isinstance(projected.get(opponent_units_key), list):
        projected[opponent_units_key] = [
            unit
            for unit in projected[opponent_units_key]
            if not unit.get("is_in_reserves", False)
        ]

    hidden_card = {
        "id": "hidden-secondary",
        "name": "[HIDDEN]",
        "description": "Hidden from opponent",
        "vp_value": 0,
        "condition_type": "hidden",
    }
    opponent_hand_key = f"player_{opponent_id}_secondary_hand"
    if projected.get(opponent_hand_key):
        projected[opponent_hand_key] = [hidden_card]
    else:
        projected[opponent_hand_key] = []
    opponent_selection_key = f"player_{opponent_id}_secondaries"
    if projected.get(opponent_selection_key):
        projected[opponent_selection_key] = ["[HIDDEN]"]
    projected["secondary_hand"] = copy.deepcopy(
        projected.get(f"player_{player_id}_secondary_hand", [])
    )
    projected["secondary_deck"] = []
    projected["secondary_discard_pile"] = []
    return projected


def store_state(session: GameSession, state: dict[str, Any]) -> None:
    session.state = copy.deepcopy({key: value for key, value in state.items() if key in STATE_FIELDS})


def respond(
    session: GameSession,
    state: dict[str, Any] | None = None,
    extras: dict[str, Any] | None = None,
    broadcast: bool = True,
    player_id: int = 1,
    private_fields: dict[str, int] | None = None,
) -> dict[str, Any]:
    authoritative_state = with_display_names(
        session,
        copy.deepcopy(state) if state is not None else session.state_copy(),
    )
    with session.lock:
        # A broadcast is a new version; a private reply reports the current one.
        state_version = session.next_state_version() if broadcast else session.state_version
    body: dict[str, Any] = {
        "game_id": session.game_id,
        "state_version": state_version,
        "game_state": project_game_state(authoritative_state, player_id),
        "player_2_joined": session.player_2_joined,
        "game_configured": session.game_configured,
        "player_names": dict(session.player_names),
        "player_id": player_id,
    }
    if extras:
        body.update(extras)
    private_owners = dict(private_fields or {})
    if extras:
        for field in ("drawn_secondaries", "secondary_objectives_completed"):
            if field in extras:
                private_owners.setdefault(field, player_id)
    if private_owners:
        for field, owner_id in private_owners.items():
            if owner_id != player_id:
                body.pop(field, None)
    if broadcast:
        ACTIVE_GAMES.persist(session.game_id)
        message: dict[str, Any] = {
            "type": "state_update",
            "game_id": session.game_id,
            "state_version": state_version,
            "game_state": authoritative_state,
            "player_2_joined": session.player_2_joined,
            "game_configured": session.game_configured,
            "player_names": dict(session.player_names),
        }
        if extras:
            message.update(extras)
        if private_owners:
            message["_private_fields"] = private_owners
        manager.broadcast_to_game(session.game_id, message)
    return body


def hydrate_state(session: GameSession) -> GameState:
    request = parse_model(EngineEndTurnRequest, session.state_copy())
    return build_engine_game_state(request.model_dump())


def split_rules_result(result: Any) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    if not isinstance(result, dict):
        return None, {}
    if "player_1_units" in result:
        return (
            {key: value for key, value in result.items() if key in STATE_FIELDS},
            {key: value for key, value in result.items() if key not in STATE_FIELDS},
        )
    if isinstance(result.get("game_state"), dict):
        return result["game_state"], {key: value for key, value in result.items() if key != "game_state"}
    return None, dict(result)


def state_action_fields(model: type[BaseModel]) -> tuple[set[str], set[str]]:
    """Return the fields a client may send for this rules model, and the state
    fields the model reuses under the same name with a different meaning."""
    shadowed = {
        name
        for name in STATE_FIELDS
        if name in model.model_fields
        and model.model_fields[name].annotation != EngineEndTurnRequest.model_fields[name].annotation
    }
    return (set(model.model_fields) - STATE_FIELDS) | shadowed, shadowed


def run_state_action(
    session: GameSession,
    model: type[BaseModel],
    handler: Callable[[Any], Any],
    action_data: dict[str, Any],
    server_values: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Run a rules function on the stored state plus the client's action fields."""
    server_values = server_values or {}
    allowed, shadowed = state_action_fields(model)
    unexpected = sorted(set(action_data) - (allowed - set(server_values)))
    if unexpected:
        raise HTTPException(
            status_code=422,
            detail=f"These fields cannot be sent with this action: {', '.join(unexpected)}.",
        )
    previous = session.state_copy()
    request = parse_model(model, {**previous, **action_data, **server_values})
    state, extras = split_rules_result(handler(request))
    if state is not None:
        for name in shadowed:
            state[name] = previous[name]
        store_state(session, state)
    return state, extras


STALE_STATE_MESSAGE = "The game changed before your action arrived. Your view has been refreshed; try again."


def require_current_view(session: GameSession, request: EngineActionRequest) -> None:
    """Refuse an action made against an old view of the game. Runs under the session
    lock, so no other action can change the version between this check and the action.

    The 409 carries the player's current state (filtered for that player, as in any
    reply) and its state_version, so the client can resync without another request."""
    seen = request.client_view_version
    if seen is None or seen == session.state_version:
        return
    logger.info(
        "Refused stale action for game %s player %s: client saw version %s, current is %s",
        session.game_id, request.player_id, seen, session.state_version,
    )
    current = respond(session, broadcast=False, player_id=request.player_id)
    raise HTTPException(
        status_code=409,
        detail={
            "detail": "stale",
            "game_state": current["game_state"],
            "state_version": current["state_version"],
            # Extra context for the client: the room may have changed too.
            "player_names": current["player_names"],
            "player_2_joined": current["player_2_joined"],
            "client_view_version": seen,
            "message": STALE_STATE_MESSAGE,
        },
    )


def begin_action(
    session: GameSession,
    request: EngineActionRequest,
    commit_combat: bool = True,
) -> None:
    require_current_view(session, request)
    if session.state.get("winner"):
        raise HTTPException(status_code=409, detail="The game is over.")
    if commit_combat:
        # An attack that was rolled but never confirmed still happened.
        commit_pending_combat(session)


def all_units(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [*state["player_1_units"], *state["player_2_units"]]


def find_unit(state: dict[str, Any], unit_id: str) -> dict[str, Any]:
    unit = next((unit for unit in all_units(state) if unit.get("instance_id") == unit_id), None)
    if unit is None:
        raise HTTPException(status_code=404, detail="Unit not found.")
    return unit


def attached_group_id(unit: dict[str, Any]) -> str:
    """The id an attached unit is known by: its bodyguard unit's id (19.01)."""
    if unit.get("is_attached_leader") and unit.get("attached_to"):
        return str(unit["attached_to"])
    return str(unit.get("instance_id"))


def attached_unit_parts(state: dict[str, Any], unit: dict[str, Any]) -> list[dict[str, Any]]:
    """Living component units of the attached unit `unit` belongs to (19). Leaders
    whose bodyguard was destroyed remain a single unit (19.01.01)."""
    group_id = attached_group_id(unit)
    parts = [
        candidate for candidate in all_units(state)
        if candidate.get("current_wounds", 0) > 0
        and (
            candidate.get("instance_id") == group_id
            or (candidate.get("is_attached_leader") and candidate.get("attached_to") == group_id)
        )
    ]
    return parts or [unit]


def attached_characters_of(state: dict[str, Any], unit_id: str) -> list[dict[str, Any]]:
    """The other living leader units in the attached unit represented by `unit_id`."""
    unit = find_unit(state, unit_id)
    return [
        part for part in attached_unit_parts(state, unit)
        if part.get("instance_id") != unit_id and part.get("is_attached_leader")
    ]


def attached_unit_ids(state: dict[str, Any], unit: dict[str, Any]) -> list[str]:
    return [str(part.get("instance_id")) for part in attached_unit_parts(state, unit)]


def attack_target_id(state: dict[str, Any], target_id: str) -> str:
    """Attacks target units, not models (19.03): an attack on any part of an attached
    unit is made against the whole unit, stored under its bodyguard unit (or its
    first leader once the bodyguard is destroyed)."""
    target = find_unit(state, target_id)
    parts = attached_unit_parts(state, target)
    bodyguard = next((part for part in parts if not part.get("is_attached_leader")), None)
    return str((bodyguard or parts[0]).get("instance_id", target_id))


def lone_operative_range(unit: dict[str, Any]) -> float | None:
    """LONE OPERATIVE (24.24): 12", or X" for "Lone Operative X\"". None if absent."""
    for keyword in unit.get("keywords", []):
        if not isinstance(keyword, str):
            continue
        match = re.fullmatch(r"\s*lone operative(?:\s+(\d+(?:\.\d+)?)\s*(?:\"|”|inches)?)?\s*", keyword, re.IGNORECASE)
        if match:
            return float(match.group(1)) if match.group(1) else 12.0
    return None


def apply_damage_to_units(
    game_state: GameState,
    damage_by_unit: dict[str, int],
    attacker_team: int,
    attacker_id: str | None,
) -> tuple[int, list[str], list[dict[str, Any]]]:
    """Apply damage to each component unit of an attack's target (an attached unit
    has several). Returns (damage applied, destroyed unit ids, secondaries scored)."""
    applied = 0
    destroyed_ids: list[str] = []
    secondaries: list[dict[str, Any]] = []
    removed_parts: list[BoardUnit] = []
    for unit_id, amount in damage_by_unit.items():
        if int(amount or 0) <= 0:
            continue
        team_units = next(
            (
                units for units in (game_state.player_1_units, game_state.player_2_units)
                if any(unit.instance_id == unit_id for unit in units)
            ),
            None,
        )
        if team_units is None:
            continue
        unit = next(unit for unit in team_units if unit.instance_id == unit_id)
        if unit.current_wounds <= 0:
            continue
        damage = max(0, min(unit.current_wounds, int(amount or 0)))
        applied += damage
        remaining = unit.current_wounds - damage
        if remaining > 0:
            unit.current_wounds = remaining
            set_model_count(unit, math.ceil(remaining / max(1, unit.wounds_per_model)))
            unit.x, unit.y = unit_model_center(unit)
            continue
        # The models are removed, but 19.02: rules triggered when a unit is destroyed
        # only trigger when the last model of an attached unit is destroyed.
        unit.current_wounds = 0
        survivors = [part for part in game_state.attached_components(unit) if part is not unit]
        unit.current_wounds = remaining
        if survivors:
            team_units.remove(unit)
            game_state.fight_available_unit_ids = [
                fight_id for fight_id in game_state.fight_available_unit_ids if fight_id != unit.instance_id
            ]
            destroyed_ids.append(unit.instance_id)
            removed_parts.append(unit)
            continue
        register_unit_destruction(
            game_state,
            attacker_team,
            unit.faction_id,
            unit.instance_id,
            destroyer_id=attacker_id,
        )
        # Cult Ambush can send the unit to Reserves instead of destroying it.
        if not unit.is_in_reserves:
            team_units.remove(unit)
            game_state.fight_available_unit_ids = [
                fight_id for fight_id in game_state.fight_available_unit_ids if fight_id != unit.instance_id
            ]
            destroyed_ids.append(unit.instance_id)
            # The attached unit as a whole: keywords of all its parts (19.03).
            whole = copy.copy(unit)
            parts = [part for part in removed_parts if attached_group_id(asdict(part)) == attached_group_id(asdict(unit))]
            whole.keywords = list(dict.fromkeys([*unit.keywords, *(k for part in parts for k in part.keywords)]))
            whole.wounds_per_model = max([unit.wounds_per_model, *(part.wounds_per_model for part in parts)])
            whole.max_models = unit.max_models + sum(part.max_models for part in parts)
            secondaries.extend(score_secondary_missions(game_state, attacker_team, whole))
    return applied, destroyed_ids, secondaries


def unit_distance(first: dict[str, Any], second: dict[str, Any]) -> float:
    return math.hypot(first.get("x", 0) - second.get("x", 0), first.get("y", 0) - second.get("y", 0))


def is_on_battlefield(unit: dict[str, Any]) -> bool:
    return (
        unit.get("is_deployed", False)
        and not unit.get("is_embarked", False)
        and not unit.get("is_in_reserves", False)
        and unit.get("current_wounds", 0) > 0
    )


def has_keyword(unit: dict[str, Any], keyword: str) -> bool:
    return any(str(item).casefold() == keyword.casefold() for item in unit.get("keywords", []))


def require_phase(state: dict[str, Any], phase: str, detail: str) -> None:
    if state.get("phase") != phase:
        raise HTTPException(status_code=409, detail=detail)


def require_active_unit(state: dict[str, Any], unit_id: str) -> dict[str, Any]:
    unit = find_unit(state, unit_id)
    if unit.get("team") != state.get("active_player"):
        raise HTTPException(status_code=422, detail="Unit does not belong to the active player.")
    return unit


def sanitize_roster(roster: dict[str, Any]) -> dict[str, Any]:
    cleaned = {key: value for key, value in roster.items() if key in ROSTER_FIELDS}
    entries = roster.get("entries", [])
    if isinstance(entries, list):
        cleaned["entries"] = [
            {key: value for key, value in entry.items() if key in ROSTER_ENTRY_FIELDS}
            if isinstance(entry, dict)
            else entry
            for entry in entries
        ]
    return cleaned


# --- Combat bookkeeping ------------------------------------------------------

def commit_pending_combat(session: GameSession) -> dict[str, Any] | None:
    """Apply the damage of the attack in progress to the stored state."""
    pending = session.pending_combat
    if pending is None:
        return None
    session.pending_combat = None
    game_state = hydrate_state(session)
    team_units = game_state.player_1_units if pending.target_team == 1 else game_state.player_2_units
    target = next((unit for unit in team_units if unit.instance_id == pending.target_id), None)
    if target is None or target.current_wounds <= 0:
        return {
            "damage_applied": 0,
            "target_id": pending.target_id,
            "target_destroyed": False,
            "secondary_objectives_completed": [],
        }

    damage_by_unit = pending.result.get("damage_by_unit") or {
        target.instance_id: int(pending.result.get("damage", 0) or 0)
    }
    damage, destroyed_ids, secondary_objectives_completed = apply_damage_to_units(
        game_state,
        {str(unit_id): int(amount) for unit_id, amount in damage_by_unit.items()},
        pending.attacker_team,
        pending.attacker_id,
    )
    destroyed = target.instance_id in destroyed_ids

    new_state = asdict(game_state)
    store_state(session, new_state)
    return {
        "damage_applied": damage,
        "target_id": pending.target_id,
        "target_destroyed": destroyed,
        "destroyed_unit_ids": destroyed_ids,
        "game_state": new_state,
        "secondary_objectives_completed": secondary_objectives_completed,
    }


def score_secondary_missions(
    game_state: GameState,
    player_id: int,
    destroyed_unit: BoardUnit,
) -> list[dict[str, Any]]:
    hand = getattr(game_state, f"player_{player_id}_secondary_hand")
    keywords = {keyword.casefold() for keyword in destroyed_unit.keywords}
    matching_conditions = {
        "destroy_character": "character" in keywords,
        "destroy_wounds_10": destroyed_unit.wounds_per_model >= 10,
        "destroy_strength_13": destroyed_unit.max_models >= 13,
        "destroy_unit": True,
    }
    completed: list[dict[str, Any]] = []
    for card in hand.copy():
        if not matching_conditions.get(str(card.get("condition_type", "")), False):
            continue
        hand.remove(card)
        game_state.secondary_discard_pile.append(card)
        points = max(0, int(card.get("vp_value", 0)))
        vp_key = f"player_{player_id}_vp"
        awarded = min(points, max(0, 100 - int(getattr(game_state, vp_key))))
        setattr(game_state, vp_key, getattr(game_state, vp_key) + awarded)
        completed.append({
            "id": card.get("id"),
            "name": card.get("name", "Secondary Objective"),
            "vp_awarded": awarded,
            "message": f"Secondary Objective Completed: {card.get('name', 'Secondary Objective')} (+{awarded} VP)",
        })
    game_state.secondary_hand = getattr(
        game_state,
        f"player_{game_state.active_player}_secondary_hand",
    ).copy()
    return completed


def pending_weapon_results(pending: PendingCombat) -> list[dict[str, Any]]:
    """The attack's per-weapon results; an attack made with one weapon is a list of one."""
    return copy.deepcopy(pending.result.get("weapon_results") or [pending.result])


def store_weapon_results(pending: PendingCombat, weapon_results: list[dict[str, Any]]) -> None:
    pending.result = {**pending.result, **combine_weapon_results(weapon_results)}


def update_weapon_dice(
    session: GameSession,
    pending: PendingCombat,
    stage: str,
    should_update: Callable[[int, dict[str, Any]], bool],
    recalculate: Callable[[int, EngineCombatRerollRequest], dict[str, Any]],
) -> None:
    """Change one stage's dice weapon by weapon, in the order the weapons fired.

    Each recalculated weapon sees the target as the weapons before it left it.
    """
    remaining = int(find_unit(session.state, pending.target_id).get("current_wounds", 0))
    # Attached unit (19): every component unit's wounds as the weapons before left them.
    parts = {
        str(unit["instance_id"]): copy.deepcopy(unit)
        for unit in all_units(session.state)
        if unit.get("instance_id") in set(pending_attached_ids(pending))
    }
    updated: list[dict[str, Any]] = []
    for index, weapon_result in enumerate(pending_weapon_results(pending)):
        if should_update(index, weapon_result):
            request = build_combat_dice_request(session, pending, stage, weapon_result, remaining)
            if weapon_result.get("attached_character_ids"):
                request = request.model_copy(update={
                    "attached_units": [
                        parts[unit_id] for unit_id in (pending.target_id, *weapon_result["attached_character_ids"])
                        if unit_id in parts
                    ],
                    "precision_character_id": weapon_result.get("precision_character_id"),
                    "weapon_ap": int(weapon_result.get("weapon_ap", 0) or 0),
                    "bodyguard_invulnerable_save": weapon_result.get("bodyguard_invulnerable_save"),
                })
            weapon_result = {**weapon_result, **recalculate(index, request)}
        damage_by_unit = weapon_result.get("damage_by_unit")
        if damage_by_unit is not None:
            for unit_id, amount in damage_by_unit.items():
                if unit_id in parts:
                    parts[unit_id]["current_wounds"] = max(0, int(parts[unit_id].get("current_wounds", 0)) - int(amount))
            remaining = int(parts.get(pending.target_id, {}).get("current_wounds", remaining))
        else:
            remaining = max(0, remaining - int(weapon_result.get("damage", 0) or 0))
        weapon_result["target_current_wounds"] = remaining
        updated.append(weapon_result)
    store_weapon_results(pending, updated)


def pending_attached_ids(pending: PendingCombat) -> list[str]:
    ids = [pending.target_id]
    for weapon_result in pending_weapon_results(pending):
        ids.extend(weapon_result.get("attached_character_ids") or [])
    return ids


def build_combat_dice_request(
    session: GameSession,
    pending: PendingCombat,
    stage: str,
    result: dict[str, Any] | None = None,
    target_current_wounds: int | None = None,
) -> EngineCombatRerollRequest:
    result = pending.result if result is None else result
    target = find_unit(session.state, pending.target_id)
    attacker = find_unit(session.state, pending.attacker_id)
    current_wounds = target.get("current_wounds", 1) if target_current_wounds is None else target_current_wounds
    wounds_per_model = max(1, int(target.get("wounds_per_model", 1) or 1))
    return parse_model(EngineCombatRerollRequest, {
        "stage": stage,
        "rerolling_player": pending.target_team if stage == "save" else pending.attacker_team,
        "player_1_cp": session.state.get("player_1_cp", 0),
        "player_2_cp": session.state.get("player_2_cp", 0),
        "attack_rolls": result.get("attack_rolls", []),
        "hit_rolls": result.get("hit_rolls", []),
        "hit_results": result.get("hit_results", []),
        "hit_target": result.get("hit_target"),
        "wound_rolls": result.get("wound_rolls", []),
        "wound_results": result.get("wound_results", []),
        "wound_target": result.get("wound_target"),
        "save_rolls": result.get("save_rolls", []),
        "save_results": result.get("save_results", []),
        "save_target": result.get("save_target"),
        "damage_per_wound": result.get("damage_per_wound", 1),
        "damage_characteristic": result.get("damage_characteristic"),
        "damage_rolls": result.get("damage_rolls", []),
        "damage_values": result.get("damage_values", []),
        "target_current_wounds": current_wounds,
        "target_model_count": math.ceil(max(0, current_wounds) / wounds_per_model),
        "target_wounds_per_model": wounds_per_model,
        "target_feel_no_pain": target.get("feel_no_pain"),
        "lethal_wounds": result.get("lethal_wounds", 0),
        "mortal_wounds": result.get("mortal_wounds", 0),
        "mortal_damage": result.get("mortal_damage", 0),
        "mortal_wound_dice": result.get("mortal_wound_dice", []),
        "fnp_rolls": result.get("fnp_rolls", []),
        "fnp_results": result.get("fnp_results", []),
        "weapon_keywords": result.get("weapon_keywords", []),
        "modifiers": result.get("modifiers", []),
        "attacker_name": attacker.get("name", ""),
        "target_name": target.get("name", ""),
        "critical_wound_on": result.get("critical_wound_on", 6),
        "mortal_damage_values": result.get("mortal_damage_values", []),
        "mortal_fnp_rolls": result.get("mortal_fnp_rolls", []),
    })


def require_pending_stage(session: GameSession, stage: str) -> PendingCombat:
    pending = session.pending_combat
    if pending is None:
        raise HTTPException(status_code=409, detail="There is no attack in progress.")
    if stage != pending.revealed_stage:
        raise HTTPException(
            status_code=409,
            detail="Only the dice currently on the table can be changed.",
        )
    return pending


def build_shoot_request(session: GameSession, action: ShootActionData) -> tuple[EngineShootRequest, bool]:
    state = session.state
    attacker = find_unit(state, action.attacker_id)
    target = find_unit(state, action.target_id)
    weapons = attacker.get("weapons", [])
    volley: list[dict[str, Any]] = []
    weapon: dict[str, Any] | None = None
    if attacker.get("team") == target.get("team"):
        raise HTTPException(status_code=422, detail="Attacks must target an enemy unit.")
    if not is_on_battlefield(attacker) or not is_on_battlefield(target):
        raise HTTPException(status_code=409, detail="Both units must be alive and on the battlefield.")
    if action.weapon_index is None:
        is_melee = False
        hydrated_attacker = BoardUnit(**attacker)
        engaged_with = engaged_enemy_ids(state, attacker)
        if engaged_with and not set(attached_unit_ids(state, target)) & set(engaged_with):
            raise HTTPException(
                status_code=422,
                detail="A unit in Engagement Range can only shoot at the enemy units it is engaged with.",
            )
        volley = select_shooting_weapons(
            hydrated_attacker,
            copy.deepcopy(weapons),
            in_engagement_range=bool(engaged_with),
        )
        if not volley:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Only Pistols can fire in Engagement Range, and this unit has none."
                    if engaged_with and any(is_ranged_weapon(item) for item in weapons)
                    else "This unit has no ranged weapons."
                ),
            )
    else:
        if action.weapon_index >= len(weapons):
            raise HTTPException(status_code=422, detail="That weapon is not carried by the attacking unit.")
        weapon = copy.deepcopy(weapons[action.weapon_index])
        is_melee = not is_ranged_weapon(weapon)
        if not is_melee and state.get("phase") == "Shooting":
            raise HTTPException(
                status_code=422,
                detail="A unit fires all of its ranged weapons together. Leave out weapon_index.",
            )

    if is_melee:
        require_phase(state, "Fight", "Melee attacks are made in the Fight phase.")
        if (
            action.attacker_id not in state.get("fight_available_unit_ids", [])
            or attacker.get("team") != state.get("fight_active_player")
        ):
            raise HTTPException(status_code=409, detail="This unit is not eligible to fight right now.")
        if action.attacker_id in session.melee_attackers:
            raise HTTPException(status_code=409, detail="This unit has already made its melee attacks.")
        if not any(units_engaged(attacker, part) for part in attached_unit_parts(state, target)):
            raise HTTPException(status_code=422, detail="Target is not within Engagement Range.")
    else:
        require_phase(state, "Shooting", "Ranged attacks are made in the Shooting phase.")
        if attacker.get("team") != state.get("active_player"):
            raise HTTPException(status_code=422, detail="Only the active player's units can shoot.")

    units = all_units(state)
    leader = next(
        (
            unit for unit in units
            if unit.get("is_attached_leader")
            and unit.get("attached_to") == attacker["instance_id"]
            and unit.get("current_wounds", 0) > 0
        ),
        None,
    )
    bodyguard_alive = target.get("is_attached_leader", False) and any(
        unit.get("instance_id") == target.get("attached_to") and unit.get("current_wounds", 0) > 0
        for unit in units
    )
    target_characters = attached_characters_of(state, target["instance_id"])
    if action.precision_character_id is not None and action.precision_character_id not in {
        str(unit.get("instance_id")) for unit in [*target_characters, target] if unit.get("is_attached_leader")
    }:
        raise HTTPException(
            status_code=422,
            detail="Precision: select a CHARACTER unit that is part of the target unit.",
        )
    team = int(attacker.get("team", 1))
    request = parse_model(EngineShootRequest, {
        "attacker_id": attacker["instance_id"],
        "attacker_name": attacker.get("name", ""),
        "attacker_model_count": max(1, attacker.get("model_count", 1)),
        "attacker_base_size": attacker.get("base_size", 1.0),
        "attacker_z": attacker.get("z", 0.0),
        "attacker_models": attacker.get("models", []),
        "attacker_current_wounds": attacker.get("current_wounds", 1),
        "attacker_max_wounds": max(1, attacker.get("max_wounds", 1)),
        "attacker_leader_name": leader.get("name") if leader else None,
        "attacker_leader_keywords": leader.get("keywords", []) if leader else [],
        "attacker_has_attached_character": bool(leader and has_keyword(leader, "CHARACTER")),
        "attacker_detachment_id": state.get(f"player_{team}_detachment_id", "none"),
        "attacker_keywords": attacker.get("keywords", []),
        "attacker_enhancement": attacker.get("enhancement"),
        "attacker_attacks_bonus": attacker.get("attacks_bonus", 0),
        "attacker_has_advanced": attacker.get("has_advanced", False),
        "attacker_has_shot": attacker.get("has_shot", False),
        "attacker_faction_id": session.player_factions.get(team, attacker.get("faction_id", "")),
        "attacker_leadership": attacker.get("leadership", 7),
        "attacker_active_auras": attacker.get("active_auras", []),
        "attacker_turn_buffs": attacker.get("turn_buffs", []),
        "target_active_auras": target.get("active_auras", []),
        "target_judgement_tokens": target.get("judgement_tokens", 0),
        "dark_pact_choice": action.dark_pact_choice,
        "kata_stance": attacker.get("katah_active"),
        "target_katah": target.get("katah_active"),
        "doctrina_imperative": state.get("doctrina_imperative"),
        "waaagh_active": state.get("waaagh_active", False),
        "active_doctrine": state.get("active_doctrine"),
        "target_id": target["instance_id"],
        "target_name": target.get("name", ""),
        "target_toughness": target.get("toughness", 4),
        "target_save": target.get("save", 3),
        "target_current_wounds": target.get("current_wounds", 1),
        "target_max_wounds": max(1, target.get("max_wounds", 1)),
        "target_model_count": target.get("model_count", 1),
        "target_base_size": target.get("base_size", 1.0),
        "target_z": target.get("z", 0.0),
        "target_models": target.get("models", []),
        "target_wounds_per_model": max(1, target.get("wounds_per_model", 1)),
        "target_invulnerable_save": target.get("invulnerable_save"),
        "target_feel_no_pain": target.get("feel_no_pain"),
        "target_keywords": target.get("keywords", []),
        "target_enhancement": target.get("enhancement"),
        "target_is_attached_leader": target.get("is_attached_leader", False),
        "target_has_character_keyword": has_keyword(target, "CHARACTER"),
        "target_bodyguard_alive": bodyguard_alive,
        "target_lone_operative_range": (
            lone_operative_range(target) if len(attached_unit_parts(state, target)) == 1 else None
        ),
        "precision_character_id": action.precision_character_id,
        "target_smokescreen": not is_melee and stratagem_targets_unit_this_phase(state, "smokescreen", target["instance_id"]),
        "target_attached_characters": [copy.deepcopy(unit) for unit in target_characters],
        "attacker_x": attacker.get("x", 0.0),
        "attacker_y": attacker.get("y", 0.0),
        "target_x": target.get("x", 0.0),
        "target_y": target.get("y", 0.0),
        "terrain": state.get("terrain", []),
        "weapon": weapon,
        "weapons": volley,
    })
    return request, is_melee


# --- Routes ------------------------------------------------------------------

@app.post("/api/engine/start-game")
def start_engine_session(request: EngineStartGameRequest):
    sanitized = request.model_copy(update={
        "roster_1": sanitize_roster(request.roster_1),
        "roster_2": sanitize_roster(request.roster_2),
    })
    state = start_engine_game(sanitized)
    session = ACTIVE_GAMES.create(
        {key: value for key, value in state.items() if key in STATE_FIELDS},
        {
            1: str(sanitized.roster_1.get("faction_id", "")),
            2: str(sanitized.roster_2.get("faction_id", "")),
        },
        # No name given: the store falls back to "Player 1".
        player_names={1: sanitized.display_name} if sanitized.display_name else None,
    )
    return {
        **respond(session, state, broadcast=False, player_id=1),
        "join_code": session.join_code,
        "player_token": session.player_tokens[1],
    }


@app.post("/api/engine/join-game/{join_code}")
def join_engine_game(
    join_code: str,
    request: EngineJoinGameRequest | None = None,
):
    try:
        session = ACTIVE_GAMES.get_by_join_code(join_code)
    except GameNotFound as error:
        raise HTTPException(status_code=404, detail="Game not found for that join code.") from error

    with session.lock:
        if session.player_2_joined and manager.is_connected(session.game_id, 2):
            raise HTTPException(status_code=409, detail="Player 2 has already joined this game.")
        # Name first: a clash with Player 1 is refused before any token is issued.
        name_player(session, 2, request.display_name if request is not None else None)
        player_token = session.issue_player_token(2)
        session.player_2_joined = True
        # The join is broadcast below, so it gets a new version; the joiner's reply carries it.
        joined_version = session.next_state_version()
        response = respond(session, broadcast=False, player_id=2)
        joined_state = with_display_names(session, session.state_copy())
        ACTIVE_GAMES.persist(session.game_id)
    manager.broadcast_to_game(session.game_id, {
        "type": "player_joined",
        "player_id": 2,
        "game_id": session.game_id,
        "state_version": joined_version,
        "game_state": joined_state,
        "player_2_joined": True,
        "player_names": dict(session.player_names),
    })
    return {**response, "player_token": player_token}


@app.post("/api/engine/player-name/{game_id}")
def update_engine_player_name(
    game_id: str,
    request: EnginePlayerNameRequest,
    authorization: str | None = Header(default=None),
):
    session = get_session(game_id)
    token = token_from_authorization(authorization)
    authenticate_player_token(session, token, request.player_id)
    with session.lock:
        name_player(session, request.player_id, request.display_name)
        return respond(session, player_id=request.player_id)


@app.post("/api/engine/configure-game/{game_id}")
def configure_engine_game(
    game_id: str,
    request: EngineGameSetupRequest,
    authorization: str | None = Header(default=None),
):
    session = get_session(game_id)
    token = token_from_authorization(authorization)
    authenticate_player_token(session, token, request.player_id)
    if request.player_id != 1:
        raise HTTPException(status_code=403, detail="Only Player 1 can configure the game.")
    with session.lock:
        if request.display_name is not None:
            name_player(session, 1, request.display_name)
        state = session.state
        missions = resolve_primary_missions(
            request.mission_mode,
            state["player_1_force_disposition"],
            state["player_2_force_disposition"],
            request.primary_mission if request.mission_mode == "Open Play" else None,
        )
        player_1_zone, player_2_zone = get_deployment_zones(request.deployment_map)
        state.update({
            "deployment_map": request.deployment_map,
            "mission_mode": request.mission_mode,
            "primary_mission": missions[0],
            "player_2_primary_mission": missions[1],
            "player_1_zone": player_1_zone,
            "player_2_zone": player_2_zone,
            "objectives": get_objectives_for_map(request.deployment_map),
        })
        store_state(session, state)
        session.game_configured = True
        return respond(session, player_id=request.player_id)


@app.websocket("/ws/game/{game_id}/{player_id}")
async def game_room_socket(
    websocket: WebSocket,
    game_id: str,
    player_id: int,
    token: str | None = Query(default=None),
):
    async def reject(code: int, reason: str) -> None:
        # Accept first: a socket closed during the handshake reaches the browser as a
        # plain failed connection (1006), and the client could not tell why.
        await websocket.accept()
        await websocket.close(code=code, reason=reason)

    if player_id not in (1, 2):
        await reject(4400, "Invalid player id.")
        return
    try:
        session = ACTIVE_GAMES.get(game_id)
    except GameNotFound:
        await reject(4404, "Game not found.")
        return
    if not token:
        logger.info("Rejected WebSocket for game %s player %s: no player token", game_id, player_id)
        await reject(WS_CLOSE_AUTH_FAILED, "A player token is required.")
        return

    with session.lock:
        player_2_waiting = player_id == 2 and not session.player_2_joined
        if not player_2_waiting:
            try:
                authenticate_player_token(session, token, player_id)
            except HTTPException as error:
                auth_error: str | None = str(error.detail)
            else:
                auth_error = None
    if player_2_waiting:
        await reject(4403, "Join the game before connecting.")
        return
    if auth_error is not None:
        # Unknown, rotated and other players' tokens are all refused the same way.
        await reject(WS_CLOSE_AUTH_FAILED, auth_error)
        return

    await manager.connect(websocket, game_id, player_id)
    try:
        with session.lock:
            snapshot = respond(session, broadcast=False, player_id=player_id)
        await websocket.send_json({
            "type": "snapshot",
            **snapshot,
            "player_id": player_id,
        })
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        disconnected = manager.disconnect(game_id, player_id, websocket)
        if disconnected and player_id == 2:
            try:
                session = ACTIVE_GAMES.get(game_id)
            except GameNotFound:
                session = None
            if session is not None:
                with session.lock:
                    current_state = with_display_names(session, session.state_copy())
                    disconnected_version = session.next_state_version()
                ACTIVE_GAMES.persist(game_id)
                manager.broadcast_to_game(game_id, {
                    "type": "player_disconnected",
                    "player_id": 2,
                    "game_id": game_id,
                    "state_version": disconnected_version,
                    "game_state": current_state,
                    "player_2_joined": True,
                })


@app.get("/api/engine/games/{game_id}")
def get_engine_game(
    game_id: str,
    player_id: int = Query(..., ge=1, le=2),
    authorization: str | None = Header(default=None),
):
    session = get_session(game_id)
    token = token_from_authorization(authorization)
    authenticate_player_token(session, token, player_id)
    with session.lock:
        extras = (
            {"combat_result": redact_combat_result(session.pending_combat)}
            if session.pending_combat is not None
            else {}
        )
        extras.update({
            "roll_off": copy.deepcopy(session.roll_off),
            "deployment_order_chosen": session.deployment_order_chosen,
        })
        return respond(session, None, extras, broadcast=False, player_id=player_id)


@app.get("/api/engine/games/{game_id}/me")
def get_engine_game_player(
    game_id: str,
    authorization: str | None = Header(default=None),
):
    """Who the caller's token belongs to. A cheap check for a client resuming a saved
    session: 404 means the game no longer exists, 401 means the token is not (or no
    longer) valid. Either way the client should forget the session."""
    session = get_session(game_id)
    token = token_from_authorization(authorization)
    with session.lock:
        player_id = authenticate_player_token(session, token)
        return {
            "game_id": session.game_id,
            "player_id": player_id,
            "display_name": session.player_names.get(player_id),
            "join_code": session.join_code,
            "player_2_joined": session.player_2_joined,
            "game_configured": session.game_configured,
        }


@app.post("/api/engine/games/{game_id}/rotate-token")
def rotate_player_token(
    game_id: str,
    authorization: str | None = Header(default=None),
):
    """Swap the caller's player token for a fresh one. The old token stops working for
    HTTP at once, and a WebSocket opened with it is closed with code 4002."""
    session = get_session(game_id)
    old_token = token_from_authorization(authorization)
    with session.lock:
        player_id = authenticate_player_token(session, old_token)
        new_token = session.rotate_player_token(player_id)
    ACTIVE_GAMES.persist(game_id)
    manager.close_player(game_id, player_id, WS_CLOSE_TOKEN_ROTATED, "Player token rotated.")
    return {"game_id": game_id, "player_id": player_id, "player_token": new_token}


def _stratagem_state_error(error: ValueError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(error))


def _find_state_unit(game_state: GameState, unit_id: str | None, label: str = "Unit") -> BoardUnit:
    unit = next(
        (unit for unit in (*game_state.player_1_units, *game_state.player_2_units) if unit.instance_id == unit_id),
        None,
    )
    if unit is None:
        raise HTTPException(status_code=404, detail=f"{label} not found.")
    return unit


def stratagem_targets_unit_this_phase(state: dict[str, Any], stratagem_id: str, unit_id: str) -> bool:
    """True if a Stratagem targeted this unit in the current phase of a stored state."""
    key = stratagem_phase_key(state.get("turn", 1), state.get("active_player", 1), state.get("phase", ""))
    return any(
        entry.get("stratagem_id") == stratagem_id
        and entry.get("unit_id") == unit_id
        and stratagem_phase_key(entry.get("turn", 0), entry.get("active_player", 0), entry.get("phase", "")) == key
        for entry in state.get("stratagems_used", [])
    )


def resolve_engine_heroic_intervention(request: EngineHeroicInterventionRequest):
    """HEROIC INTERVENTION (15.11)."""
    game_state = build_engine_game_state(request.model_dump(exclude={"unit_id", "target_id", "mode"}))
    unit = _find_state_unit(game_state, request.unit_id, "Heroic Intervention unit")
    target = _find_state_unit(game_state, request.target_id, "Charge target")
    try:
        result = use_heroic_intervention(game_state, unit, target, request.mode)
    except ValueError as error:
        raise _stratagem_state_error(error) from error
    return {"game_state": asdict(game_state), "heroic_intervention_result": result}


def resolve_engine_grenade(request: EngineGrenadeRequest):
    """EXPLOSIVES (15.05). The Grenade stratagem is the same stratagem."""
    game_state = build_engine_game_state(request.model_dump(exclude={"attacker_id", "target_id"}))
    attacker = _find_state_unit(game_state, request.attacker_id, "Explosives unit")
    target = _find_state_unit(game_state, request.target_id, "Explosives target")
    try:
        result = use_explosives(game_state, attacker, target)
    except ValueError as error:
        raise _stratagem_state_error(error) from error
    return {"game_state": asdict(game_state), "grenade_result": result}


def use_engine_smokescreen(request: EngineStratagemUnitRequest):
    game_state = build_engine_game_state(request.model_dump(exclude={"unit_id"}))
    unit = _find_state_unit(game_state, request.unit_id)
    try:
        use_smokescreen(game_state, unit)
    except ValueError as error:
        raise _stratagem_state_error(error) from error
    return asdict(game_state)


def use_engine_epic_challenge(request: EngineStratagemUnitRequest):
    game_state = build_engine_game_state(request.model_dump(exclude={"unit_id"}))
    unit = _find_state_unit(game_state, request.unit_id)
    try:
        use_epic_challenge(game_state, unit)
    except ValueError as error:
        raise _stratagem_state_error(error) from error
    return asdict(game_state)


def use_engine_counteroffensive(request: EngineStratagemUnitRequest):
    game_state = build_engine_game_state(request.model_dump(exclude={"unit_id"}))
    unit = _find_state_unit(game_state, request.unit_id)
    try:
        use_counteroffensive(game_state, unit)
    except ValueError as error:
        raise _stratagem_state_error(error) from error
    return asdict(game_state)


def use_engine_crushing_impact(request: EngineStratagemTargetRequest):
    game_state = build_engine_game_state(request.model_dump(exclude={"unit_id", "target_id"}))
    unit = _find_state_unit(game_state, request.unit_id)
    target = _find_state_unit(game_state, request.target_id, "Target")
    try:
        result = use_crushing_impact(game_state, unit, target)
    except ValueError as error:
        raise _stratagem_state_error(error) from error
    return {"game_state": asdict(game_state), "crushing_impact_result": result}


def use_engine_katah(request: EngineUseKatahRequest):
    """Martial Ka'tah (11e): a readied unit selects a ka'tah ability."""
    game_state = build_engine_game_state(request.model_dump(exclude={"unit_id", "katah", "target_id"}))
    unit = _find_state_unit(game_state, request.unit_id)
    target = _find_state_unit(game_state, request.target_id, "Target") if request.target_id else None
    try:
        result = use_katah(game_state, unit, request.katah, target)
    except ValueError as error:
        raise _stratagem_state_error(error) from error
    return {"game_state": asdict(game_state), "katah_result": result}


def use_engine_rapid_ingress(request: EngineRapidIngressRequest):
    game_state = build_engine_game_state(request.model_dump(exclude={"unit_id", "x", "y"}))
    unit = _find_state_unit(game_state, request.unit_id)
    try:
        use_rapid_ingress(game_state, unit, request.x, request.y)
    except ValueError as error:
        raise _stratagem_state_error(error) from error
    return asdict(game_state)


def resolve_engine_battle_shock_tests(request: EngineBattleShockRequest):
    """Battle-shock step of the Command phase, with optional INSANE BRAVERY (15.04)."""
    if request.phase != "Command":
        raise HTTPException(status_code=409, detail="Battle-shock tests are taken in the Command phase.")
    game_state = build_engine_game_state(request.model_dump(exclude={"insane_bravery_unit_id"}))
    if request.insane_bravery_unit_id is not None:
        unit = _find_state_unit(game_state, request.insane_bravery_unit_id)
        if unit.team != game_state.active_player:
            raise HTTPException(status_code=409, detail="Insane Bravery targets one of your own units.")
    try:
        results = resolve_battle_shock_tests(game_state, request.insane_bravery_unit_id)
    except ValueError as error:
        raise _stratagem_state_error(error) from error
    return {"game_state": asdict(game_state), "battle_shock_results": results}


SIMPLE_STATE_ACTIONS: dict[str, tuple[type[BaseModel], Callable[[Any], Any]]] = {
    "deploy-unit": (EngineDeployUnitRequest, deploy_engine_unit),
    "fight-move": (EngineFightMoveRequest, move_engine_fight_unit),
    "fight-pile-in": (EngineFightPileInRequest, skip_engine_fight_pile_in),
    "finish-deployment": (EngineEndTurnRequest, finish_engine_deployment),
    "activate-army-rule": (EngineActivateArmyRuleRequest, activate_engine_army_rule),
    "start-shooting": (EngineEndTurnRequest, start_engine_shooting),
    "resolve-overwatch": (EngineMovementOverwatchRequest, resolve_engine_movement_overwatch),
    "score-primary": (EngineEndTurnRequest, score_engine_primary),
    "fight-activation": (EngineFightActivationRequest, activate_engine_fight_unit),
    "teleport-assault": (EngineTeleportAssaultRequest, use_engine_teleport_assault),
    "trigger-reanimation": (EngineReanimationRequest, trigger_engine_reanimation),
    "spend-miracle-die": (EngineSpendMiracleDieRequest, spend_engine_miracle_die),
    "spend-pain-tokens": (EngineSpendPainTokensRequest, spend_engine_pain_tokens),
    "issue-order": (EngineIssueOrderRequest, issue_engine_order),
    "spend-fate-die": (EngineSpendFateDieRequest, spend_engine_fate_die),
    "spend-blood-tithe": (EngineSpendBloodTitheRequest, spend_engine_blood_tithe),
    "grenade": (EngineGrenadeRequest, resolve_engine_grenade),
    "explosives": (EngineGrenadeRequest, resolve_engine_grenade),
    "smokescreen": (EngineStratagemUnitRequest, use_engine_smokescreen),
    "epic-challenge": (EngineStratagemUnitRequest, use_engine_epic_challenge),
    "counteroffensive": (EngineStratagemUnitRequest, use_engine_counteroffensive),
    "crushing-impact": (EngineStratagemTargetRequest, use_engine_crushing_impact),
    "use-katah": (EngineUseKatahRequest, use_engine_katah),
    "rapid-ingress": (EngineRapidIngressRequest, use_engine_rapid_ingress),
    "battle-shock-tests": (EngineBattleShockRequest, resolve_engine_battle_shock_tests),
}


def register_simple_state_action(
    action: str,
    model: type[BaseModel],
    handler: Callable[[Any], Any],
) -> None:
    def endpoint(request: EngineActionRequest = Depends(authenticated_engine_action)):
        session = get_session(request.game_id)
        with session.lock:
            begin_action(session, request)
            state, extras = run_state_action(session, model, handler, request.action_data)
            return respond(session, state, extras, player_id=request.player_id)

    endpoint.__name__ = f"engine_{action.replace('-', '_')}"
    app.post(f"/api/engine/{action}")(endpoint)


for _action, (_model, _handler) in SIMPLE_STATE_ACTIONS.items():
    register_simple_state_action(_action, _model, _handler)


@app.post("/api/engine/roll-off")
def engine_roll_off(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        parse_model(EmptyActionData, request.action_data)
        state = session.state
        require_phase(state, "Deployment", "The roll-off happens before deployment.")
        if session.deployment_order_chosen or any(unit.get("is_deployed") for unit in all_units(state)):
            raise HTTPException(status_code=409, detail="The deployment order has already been decided.")
        first, second = random.randint(1, 6), random.randint(1, 6)
        session.roll_off = {
            "p1": first,
            "p2": second,
            "winner": None if first == second else (1 if first > second else 2),
        }
        return respond(session, None, {"roll_off": dict(session.roll_off)}, player_id=request.player_id)


@app.post("/api/engine/choose-deployment-order")
def engine_choose_deployment_order(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        action = parse_model(DeploymentOrderActionData, request.action_data)
        state = session.state
        require_phase(state, "Deployment", "The deployment order is chosen before deployment.")
        winner = (session.roll_off or {}).get("winner")
        if winner is None:
            raise HTTPException(status_code=409, detail="Roll off (and re-roll any tie) before choosing.")
        if session.deployment_order_chosen or any(unit.get("is_deployed") for unit in all_units(state)):
            raise HTTPException(status_code=409, detail="The deployment order has already been decided.")
        attacker = winner if action.winner_role == "attacker" else 3 - winner
        state["attacker_id"] = attacker
        state["defender_id"] = 3 - attacker
        state["active_player"] = attacker
        session.deployment_order_chosen = True
        return respond(session, player_id=request.player_id)


@app.post("/api/engine/declare-advance")
def engine_declare_advance(request: EngineActionRequest = Depends(authenticated_engine_action)):
    """Roll a unit's Advance on the server, once, before it moves."""
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        action = parse_model(UnitActionData, request.action_data)
        state = session.state
        require_phase(state, "Movement", "Units can only Advance during the Movement phase.")
        unit = require_active_unit(state, action.unit_id)
        if not is_on_battlefield(unit):
            raise HTTPException(status_code=409, detail="Unit must be on the battlefield to Advance.")
        if unit.get("has_moved"):
            raise HTTPException(status_code=409, detail="This unit has already moved this turn.")
        if action.unit_id not in session.advance_rolls:
            has_order = ORDER_BUFFS["Move! Move! Move!"] in unit.get("turn_buffs", [])
            # Move! Move! Move! replaces the roll with a flat bonus.
            session.advance_rolls[action.unit_id] = None if has_order else random.randint(1, 6)
        roll = session.advance_rolls[action.unit_id]
        bonus = ORDER_ADVANCE_BONUS if roll is None else roll
        empower_bonus = (
            1 if EMPOWER_ADVANCE_CHARGE_BUFF in unit.get("turn_buffs", []) else 0
        )
        unit["has_advanced"] = True
        unit["advance_movement"] = (
            float(unit.get("movement", 6.0)) + bonus + empower_bonus
        )
        return respond(session, None, {
            "unit_id": action.unit_id,
            "advance_roll": roll,
            "d6_result": roll,
            "advance_bonus": bonus,
            "movement_allowance": unit["advance_movement"],
            "has_advanced": True,
        }, player_id=request.player_id)


FRIENDLY_SPACING_INCHES = 1.5
ENGAGEMENT_RANGE_INCHES = 2.0


def segment_passes_within(
    start: tuple[float, float],
    end: tuple[float, float],
    center: tuple[float, float],
    radius: float,
) -> bool:
    segment_x, segment_y = end[0] - start[0], end[1] - start[1]
    length_squared = segment_x ** 2 + segment_y ** 2
    projection = 0.0 if length_squared == 0 else max(0.0, min(1.0, (
        (center[0] - start[0]) * segment_x + (center[1] - start[1]) * segment_y
    ) / length_squared))
    closest = (start[0] + projection * segment_x, start[1] + projection * segment_y)
    return math.hypot(closest[0] - center[0], closest[1] - center[1]) <= radius


def units_engaged(first: dict[str, Any], second: dict[str, Any]) -> bool:
    """Engagement Range between two stored units: their closest bases within 2"."""
    return within_engagement_range(BoardUnit(**first), BoardUnit(**second))


def unit_moved_by(unit: dict[str, Any], delta_x: float, delta_y: float) -> dict[str, Any]:
    """A copy of the unit with every model shifted, for checking where a move ends."""
    moved = copy.deepcopy(unit)
    moved["x"] = float(unit.get("x", 0)) + delta_x
    moved["y"] = float(unit.get("y", 0)) + delta_y
    for model in moved.get("models") or []:
        if isinstance(model, dict) and "x" in model and "y" in model:
            model["x"] = float(model["x"]) + delta_x
            model["y"] = float(model["y"]) + delta_y
    return moved


def enemy_units_on_battlefield(state: dict[str, Any], team: Any) -> list[dict[str, Any]]:
    return [other for other in all_units(state) if other.get("team") != team and is_on_battlefield(other)]


def engaged_enemy_ids(state: dict[str, Any], unit: dict[str, Any]) -> list[str]:
    """The enemy units this unit is in Engagement Range of."""
    return [
        str(other["instance_id"])
        for other in enemy_units_on_battlefield(state, unit.get("team"))
        if units_engaged(unit, other)
    ]


def ends_within_enemy_engagement_range(state: dict[str, Any], placed_unit: dict[str, Any]) -> bool:
    """Whether the unit, as placed, would be in Engagement Range of any enemy."""
    return bool(engaged_enemy_ids(state, placed_unit))


def unit_ends_within_enemy_engagement_range(
    state: dict[str, Any],
    unit_id: str,
    destination_x: float,
    destination_y: float,
) -> bool:
    mover = find_unit(state, unit_id)
    return ends_within_enemy_engagement_range(state, unit_moved_by(
        mover,
        destination_x - float(mover.get("x", 0)),
        destination_y - float(mover.get("y", 0)),
    ))


def check_move_path(state: dict[str, Any], unit_id: str, x: float, y: float) -> None:
    """A move may not pass through other friendly units or end in enemy Engagement Range."""
    mover = find_unit(state, unit_id)
    start = (float(mover.get("x", 0)), float(mover.get("y", 0)))
    end = (float(x), float(y))
    for other in all_units(state):
        if other is mover or not other.get("is_deployed") or other.get("current_wounds", 0) <= 0:
            continue
        friendly = other.get("team") == mover.get("team")
        center = (float(other.get("x", 0)), float(other.get("y", 0)))
        if friendly:
            radius = FRIENDLY_SPACING_INCHES
            if math.hypot(start[0] - center[0], start[1] - center[1]) <= radius:
                # Already this close: the unit may only move away.
                moving_away = (
                    (start[0] - center[0]) * (end[0] - start[0])
                    + (start[1] - center[1]) * (end[1] - start[1])
                ) >= 0
                blocked = math.hypot(end[0] - center[0], end[1] - center[1]) <= radius or not moving_away
            else:
                blocked = segment_passes_within(start, end, center, radius)
            if blocked:
                raise HTTPException(
                    status_code=422,
                    detail="Cannot move through another friendly unit.",
                )

    if unit_ends_within_enemy_engagement_range(state, unit_id, end[0], end[1]):
        raise HTTPException(
            status_code=422,
            detail="Cannot end a move within Engagement Range of an enemy model.",
        )


@app.post("/api/engine/move-unit")
def engine_move_unit(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        data = request.action_data
        unit_id, x, y = data.get("unit_id"), data.get("x"), data.get("y")
        if isinstance(unit_id, str) and isinstance(x, (int, float)) and isinstance(y, (int, float)):
            check_move_path(session.state, unit_id, x, y)
        bonus = 0.0
        if data.get("advance_move") is True:
            unit_id = data.get("unit_id")
            if unit_id not in session.advance_rolls:
                raise HTTPException(status_code=409, detail="Declare the Advance before moving.")
            bonus = float(session.advance_rolls[unit_id] or 0)
        state, extras = run_state_action(
            session,
            EngineMoveUnitRequest,
            move_engine_unit,
            data,
            server_values={"movement_bonus": bonus},
        )
        return respond(session, state, extras, player_id=request.player_id)


@app.post("/api/engine/move-model")
def engine_move_model(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        action = parse_model(EngineModelMoveAction, request.action_data)
        state = session.state
        require_phase(state, "Movement", "Models can only move during the Movement phase.")
        unit = require_active_unit(state, action.unit_id)
        if not is_on_battlefield(unit):
            raise HTTPException(status_code=409, detail="Unit must be on the battlefield.")
        if not (0 <= action.x <= 82 and 0 <= action.y <= 58):
            raise HTTPException(status_code=422, detail="Model must remain fully on the battlefield.")

        model_data = unit.get("models", [])
        if not isinstance(model_data, list):
            raise HTTPException(status_code=409, detail="Unit model data is invalid.")
        model = next(
            (item for item in model_data if item.get("model_id") == action.model_id),
            None,
        )
        if model is None:
            raise HTTPException(status_code=404, detail="Model not found in this unit.")
        if model.get("wounds", 0) <= 0:
            raise HTTPException(status_code=409, detail="Destroyed models cannot move.")

        origins = session.model_move_origins.get(action.unit_id)
        if origins is None:
            if unit.get("has_moved"):
                raise HTTPException(status_code=409, detail="This unit has already moved this turn.")
            origins = {
                item["model_id"]: (
                    float(item["x"]),
                    float(item["y"]),
                    float(item.get("z", 0.0)),
                )
                for item in model_data
                if item.get("wounds", 0) > 0
            }
        origin = origins.get(action.model_id)
        if origin is None:
            raise HTTPException(status_code=409, detail="Model movement origin is unavailable.")
        destination_z = float(model.get("z", 0.0)) if action.z is None else action.z
        allowance = float(unit.get("advance_movement") or unit.get("movement", 6.0))
        # Climbing and jumping down count in full on top of the distance moved across the
        # board, so a 6" move can cross 3" and climb 3", but not cross 3" and climb 6".
        horizontal = math.hypot(action.x - origin[0], action.y - origin[1])
        vertical = abs(destination_z - origin[2])
        if horizontal + vertical > allowance + 1e-9:
            raise HTTPException(status_code=422, detail="Cannot move there. Out of movement range.")
        placed_unit = copy.deepcopy(unit)
        for placed_model in placed_unit.get("models", []):
            if placed_model.get("model_id") == action.model_id:
                placed_model["x"], placed_model["y"] = action.x, action.y
        if ends_within_enemy_engagement_range(state, placed_unit):
            raise HTTPException(
                status_code=422,
                detail="Cannot end a move within Engagement Range of an enemy model.",
            )

        previous_x, previous_y, previous_z = (
            float(model["x"]),
            float(model["y"]),
            float(model.get("z", 0.0)),
        )
        terrain_data = state.get("terrain", [])
        terrain = [
            Terrain(**piece)
            for piece in terrain_data
            if isinstance(piece, dict)
        ]
        if not model_elevation_is_supported(terrain, action.x, action.y, destination_z):
            raise HTTPException(
                status_code=422,
                detail="Models must stand on the ground or on a terrain floor at that height.",
            )
        blocking_terrain = get_model_movement_blocking_terrain(
            Model(**model),
            action.x,
            action.y,
            terrain,
            origin_x=previous_x,
            origin_y=previous_y,
            unit_keywords=unit.get("keywords", []),
        )
        if blocking_terrain is not None:
            detail = (
                "This unit cannot move through breachable terrain."
                if blocking_terrain.breachable
                and not ({"INFANTRY", "BEASTS"} & {
                    str(keyword).upper() for keyword in unit.get("keywords", [])
                })
                else "Cannot move through solid terrain."
            )
            raise HTTPException(status_code=422, detail=detail)

        model["x"], model["y"], model["z"] = action.x, action.y, destination_z
        hydrated_unit = BoardUnit(**unit)
        is_coherent, _ = check_unit_coherency(hydrated_unit)
        if not is_coherent:
            model["x"], model["y"], model["z"] = (
                previous_x,
                previous_y,
                previous_z,
            )
            raise HTTPException(
                status_code=400,
                detail="Invalid move: Model would break Unit Coherency.",
            )

        unit["x"], unit["y"] = unit_model_center(hydrated_unit)
        unit["z"] = sum(
            float(item.get("z", 0.0)) for item in unit["models"]
        ) / max(1, len(unit["models"]))
        unit["has_moved"] = True
        unit["model_count"] = get_model_count(hydrated_unit)
        session.model_move_origins[action.unit_id] = origins
        store_state(session, state)
        return respond(session, player_id=request.player_id)


@app.post("/api/engine/remain-stationary")
def engine_remain_stationary(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        action = parse_model(UnitActionData, request.action_data)
        state = session.state
        require_phase(state, "Movement", "Units can only remain stationary during the Movement phase.")
        unit = require_active_unit(state, action.unit_id)
        if not is_on_battlefield(unit):
            raise HTTPException(status_code=409, detail="Unit must be on the battlefield.")
        if unit.get("has_moved"):
            raise HTTPException(status_code=409, detail="This unit has already moved this turn.")
        if unit.get("has_advanced"):
            raise HTTPException(status_code=409, detail="This unit has already chosen to Advance this turn.")
        unit["has_moved"] = True
        unit["remained_stationary"] = True
        return respond(session, player_id=request.player_id)


@app.post("/api/engine/embark")
def engine_embark(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        action = parse_model(EmbarkActionData, request.action_data)
        state = session.state
        require_phase(state, "Movement", "Units can only embark during the Movement phase.")
        transport = require_active_unit(state, action.transport_id)
        passenger = require_active_unit(state, action.passenger_id)
        if transport.get("capacity", 0) <= 0 or not is_on_battlefield(transport):
            raise HTTPException(status_code=422, detail="That unit cannot carry passengers.")
        if passenger is transport or not is_on_battlefield(passenger):
            raise HTTPException(status_code=422, detail="That unit cannot embark.")
        if not has_keyword(passenger, "INFANTRY"):
            raise HTTPException(status_code=422, detail="Only INFANTRY units can embark.")
        if unit_distance(passenger, transport) > EMBARK_RANGE_INCHES:
            raise HTTPException(status_code=422, detail='The unit must be within 3" of the transport.')
        aboard = sum(
            unit.get("model_count", 0)
            for unit in all_units(state)
            if unit.get("instance_id") in transport.get("embarked_units", []) and unit.get("is_embarked")
        )
        if aboard + passenger.get("model_count", 0) > transport.get("capacity", 0):
            raise HTTPException(status_code=422, detail="The transport does not have enough capacity.")
        transport["embarked_units"] = [*transport.get("embarked_units", []), passenger["instance_id"]]
        passenger.update({
            "is_embarked": True,
            "is_deployed": False,
            "x": transport.get("x", 0.0),
            "y": transport.get("y", 0.0),
        })
        return respond(session, player_id=request.player_id)


@app.post("/api/engine/disembark")
def engine_disembark(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        action = parse_model(DisembarkActionData, request.action_data)
        state = session.state
        require_phase(state, "Movement", "Units can only disembark during the Movement phase.")
        transport = require_active_unit(state, action.transport_id)
        passenger = find_unit(state, action.passenger_id)
        if action.passenger_id not in transport.get("embarked_units", []) or not passenger.get("is_embarked"):
            raise HTTPException(status_code=422, detail="That unit is not embarked on this transport.")
        if math.hypot(action.x - transport.get("x", 0), action.y - transport.get("y", 0)) > EMBARK_RANGE_INCHES:
            raise HTTPException(status_code=422, detail='Disembark within 3" of the transport.')
        if not (0 <= action.x <= BOARD_MAX_X and 0 <= action.y <= BOARD_MAX_Y):
            raise HTTPException(status_code=422, detail="The disembarking unit must remain fully on the battlefield.")
        for other in all_units(state):
            if other is transport or other is passenger or not is_on_battlefield(other):
                continue
            separation = 1.5 if other.get("team") == passenger.get("team") else 1.0
            if math.hypot(action.x - other.get("x", 0), action.y - other.get("y", 0)) < separation:
                raise HTTPException(
                    status_code=422,
                    detail=f"There is not enough room to disembark near {other.get('name', 'another unit')}.",
                )
        transport_moved = transport.get("has_moved", False) and not transport.get("remained_stationary", False)
        passenger.update({
            "x": action.x,
            "y": action.y,
            "is_deployed": True,
            "is_embarked": False,
            "is_in_reserves": False,
            "has_moved": passenger.get("has_moved", False) or transport_moved,
            "cannot_charge_this_turn": transport_moved,
        })
        transport["embarked_units"] = [
            unit_id for unit_id in transport.get("embarked_units", []) if unit_id != action.passenger_id
        ]
        return respond(session, None, {"transport_moved": transport_moved}, player_id=request.player_id)


@app.post("/api/engine/start-charge")
def engine_start_charge(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        parse_model(EmptyActionData, request.action_data)
        require_phase(session.state, "Shooting", "The Charge phase follows the Shooting phase.")
        session.state["phase"] = "Charge"
        return respond(session, player_id=request.player_id)


@app.post("/api/engine/start-fight")
def engine_start_fight(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        parse_model(EmptyActionData, request.action_data)
        require_phase(session.state, "Charge", "The Fight phase follows the Charge phase.")
        state, extras = run_state_action(session, EngineEndTurnRequest, start_engine_fight, {})
        return respond(session, state, extras, player_id=request.player_id)


@app.post("/api/engine/end-turn")
def engine_end_turn(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        parse_model(EmptyActionData, request.action_data)
        if session.state.get("phase") == "Deployment":
            raise HTTPException(status_code=409, detail="Finish deployment before ending a turn.")
        state, extras = run_state_action(session, EngineEndTurnRequest, end_engine_turn, {})
        session.reset_turn_tracking()
        return respond(session, state, extras, player_id=request.player_id)


@app.post("/api/engine/draw-secondary-missions")
def engine_draw_secondary_missions(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        parse_model(EmptyActionData, request.action_data)
        state = session.state
        require_phase(state, "Command", "Secondary missions can only be drawn during the Command phase.")
        active_player = int(state["active_player"])
        if request.player_id != active_player:
            raise HTTPException(status_code=403, detail="Only the active player can draw secondary missions.")
        drawn_turn_key = f"player_{active_player}_secondary_drawn_turn"
        if int(state[drawn_turn_key]) == int(state["turn"]):
            raise HTTPException(
                status_code=409,
                detail="Secondary missions have already been drawn this Command phase.",
            )
        hand_key = f"player_{active_player}_secondary_hand"
        hand = state[hand_key]
        deck = state["secondary_deck"]
        discard_pile = state["secondary_discard_pile"]
        drawn: list[dict[str, Any]] = []

        while len(hand) < 2:
            if not deck:
                if not discard_pile:
                    break
                deck.extend(discard_pile)
                discard_pile.clear()
                random.shuffle(deck)
            card = deck.pop()
            hand.append(card)
            drawn.append(card)

        state["secondary_hand"] = hand.copy()
        state[drawn_turn_key] = int(state["turn"])
        return respond(
            session,
            extras={"drawn_secondaries": drawn},
            player_id=request.player_id,
            private_fields={"drawn_secondaries": request.player_id},
        )


@app.post("/api/engine/charge")
def engine_charge(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        action = parse_model(ChargeActionData, request.action_data)
        state = session.state
        attacker = find_unit(state, action.attacker_id)
        target = find_unit(state, action.target_id)
        if action.attacker_id in session.charged_units:
            raise HTTPException(status_code=409, detail="This unit has already made a charge roll this turn.")
        if action.attacker_id not in session.charge_rolls:
            raise HTTPException(
                status_code=409,
                detail="Roll 2D6 for the charge before selecting a target.",
            )
        reserved_die = state.get("fate_die_value") if action.use_reserved_die else None
        if action.use_reserved_die and reserved_die is None:
            raise HTTPException(status_code=409, detail="No die is reserved for this charge.")
        state_after, extras = run_state_action(
            session,
            EngineChargeRequest,
            resolve_engine_charge,
            {},
            server_values={
                "attacker_id": action.attacker_id,
                "attacker_name": attacker.get("name", ""),
                "target_id": action.target_id,
                "target_name": target.get("name", ""),
                "distance": get_closest_model_distance(BoardUnit(**attacker), BoardUnit(**target)),
                "fate_die": reserved_die,
                "charge_rolls": session.charge_rolls.get(action.attacker_id, []),
            },
        )
        if extras.get("charge_result"):
            session.charged_units.add(action.attacker_id)
            session.charge_rolls.pop(action.attacker_id, None)
        return respond(session, state_after, extras, player_id=request.player_id)


@app.post("/api/engine/declare-charge")
def engine_declare_charge(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        action = parse_model(DeclareChargeActionData, request.action_data)
        require_phase(session.state, "Charge", "Charges can only be declared during the Charge phase.")
        attacker = find_unit(session.state, action.attacker_id)
        if attacker.get("team") != session.state.get("active_player"):
            raise HTTPException(status_code=422, detail="Only the active player's units can charge.")
        if not attacker.get("is_deployed") or attacker.get("current_wounds", 0) <= 0:
            raise HTTPException(status_code=409, detail="Only deployed, living units can charge.")
        if attacker.get("has_fallen_back"):
            raise HTTPException(status_code=409, detail="This unit cannot charge after Falling Back.")
        if attacker.get("cannot_charge_this_turn"):
            raise HTTPException(
                status_code=409,
                detail="This unit cannot charge after disembarking from a transport that moved.",
            )
        if attacker.get("has_advanced") and not (
            session.state.get("active_doctrine") == "Assault"
            or (
                session.state.get("waaagh_active")
                and (
                    re.search(r"\borks?\b", str(attacker.get("name", "")), re.IGNORECASE)
                    or any(
                        re.search(r"\borks?\b", str(keyword), re.IGNORECASE)
                        for keyword in attacker.get("keywords", [])
                    )
                )
            )
        ):
            raise HTTPException(
                status_code=409,
                detail="This unit cannot charge after Advancing without Assault Doctrine or WAAAGH!.",
            )
        if action.attacker_id in session.charged_units or action.attacker_id in session.charge_rolls:
            raise HTTPException(status_code=409, detail="This unit has already rolled to charge.")
        rolls = [random.randint(1, 6), random.randint(1, 6)]
        session.charge_rolls[action.attacker_id] = rolls
        return respond(
            session,
            extras={"charge_rolls": rolls, "charge_total": sum(rolls)},
            player_id=request.player_id,
        )


@app.post("/api/engine/heroic-intervention")
def engine_heroic_intervention(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        state, extras = run_state_action(
            session,
            EngineHeroicInterventionRequest,
            resolve_engine_heroic_intervention,
            request.action_data,
        )
        return respond(session, state, extras, player_id=request.player_id)


@app.post("/api/engine/shoot")
def engine_shoot(request: EngineActionRequest = Depends(authenticated_engine_action)):
    """Roll an attack. Damage is applied by apply-damage once every die is revealed."""
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request)
        action = parse_model(ShootActionData, request.action_data)
        selected_id = action.target_id
        action.target_id = attack_target_id(session.state, selected_id)
        if action.precision_character_id is None and selected_id != action.target_id:
            # Selecting a leader in an attached unit picks it for [PRECISION] (24.28).
            action.precision_character_id = selected_id
        shoot_request, is_melee = build_shoot_request(session, action)
        result = shoot_engine_attack(shoot_request)
        attacker = find_unit(session.state, action.attacker_id)
        target = find_unit(session.state, action.target_id)
        if not is_melee:
            attacker["has_shot"] = True
        else:
            session.melee_attackers.add(action.attacker_id)
        if result.get("attacker_current_wounds") is not None:
            wounds = max(0, int(result["attacker_current_wounds"]))
            attacker["current_wounds"] = wounds
            sync_unit_model_wounds(attacker)
        auto_resolved = not result.get("hit_rolls") and result.get("mortal_wounds", 0) > 0
        session.pending_combat = PendingCombat(
            attacker_id=action.attacker_id,
            target_id=action.target_id,
            attacker_team=int(attacker.get("team", 1)),
            target_team=int(target.get("team", 2)),
            is_melee=is_melee,
            result=copy.deepcopy(result),
            revealed_stage="save" if auto_resolved else "hit",
        )
        return respond(
            session,
            None,
            {"combat_result": redact_combat_result(session.pending_combat)},
            player_id=request.player_id,
        )


@app.post("/api/engine/set-casualty-order")
def engine_set_casualty_order(request: EngineActionRequest = Depends(authenticated_engine_action)):
    """05.04: the owning player chooses which of their models are removed first.
    Allowed while an attack is in progress, so the damage is not committed first."""
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request, commit_combat=False)
        action = parse_model(CasualtyOrderActionData, request.action_data)
        unit = find_unit(session.state, action.unit_id)
        if int(unit.get("team", 0)) != request.player_id:
            raise HTTPException(status_code=403, detail="You can only choose casualties for your own units.")
        living = {
            str(model.get("model_id")) for model in unit.get("models", []) if int(model.get("wounds", 0)) > 0
        }
        if len(set(action.model_ids)) != len(action.model_ids) or not set(action.model_ids) <= living:
            raise HTTPException(status_code=422, detail="Choose living models of this unit, each once.")
        unit["casualty_order"] = list(action.model_ids)
        return respond(session, session.state, {}, player_id=request.player_id)


@app.post("/api/engine/combat-step")
def engine_combat_step(request: EngineActionRequest = Depends(authenticated_engine_action)):
    """Reveal the next stage of dice for the attack in progress."""
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request, commit_combat=False)
        parse_model(EmptyActionData, request.action_data)
        pending = session.pending_combat
        if pending is None:
            raise HTTPException(status_code=409, detail="There is no attack in progress.")
        index = COMBAT_STAGES.index(pending.revealed_stage)
        if index == len(COMBAT_STAGES) - 1:
            raise HTTPException(status_code=409, detail="Every roll has already been revealed.")
        pending.revealed_stage = COMBAT_STAGES[index + 1]
        return respond(
            session,
            None,
            {"combat_result": redact_combat_result(pending)},
            player_id=request.player_id,
        )


@app.post("/api/engine/combat-reroll")
def engine_combat_reroll(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request, commit_combat=False)
        action = parse_model(CombatRerollActionData, request.action_data)
        pending = require_pending_stage(session, action.stage)
        if action.stage in pending.rerolled_stages:
            raise HTTPException(status_code=409, detail="Those dice have already been re-rolled.")
        stratagem_unit_id = (
            pending.target_id if action.stage == "save" else pending.attacker_id
        )
        if find_unit(session.state, stratagem_unit_id).get("is_battle_shocked"):
            raise HTTPException(
                status_code=409,
                detail="Battle-shocked units cannot use Stratagems.",
            )
        rerolling_player = pending.target_team if action.stage == "save" else pending.attacker_team
        cp_field = f"player_{rerolling_player}_cp"
        if int(session.state.get(cp_field, 0)) < 1:
            raise HTTPException(status_code=409, detail="The player using Command Re-roll has no CP.")
        stratagem_unit = find_unit(session.state, stratagem_unit_id)
        stratagem_log = list(session.state.get("stratagems_used", []))
        try:
            # Core rules 15.01: once per phase per player, one Stratagem per unit per phase.
            record_stratagem_use(
                stratagem_log,
                player=rerolling_player,
                stratagem_id="command-re-roll",
                turn=int(session.state.get("turn", 1)),
                active_player=int(session.state.get("active_player", 1)),
                phase=str(session.state.get("phase", "")),
                cp_available=int(session.state.get(cp_field, 0)),
                unit_id=stratagem_unit_id,
                unit_name=str(stratagem_unit.get("name", "")),
                unit_battle_shocked=bool(stratagem_unit.get("is_battle_shocked")),
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        rolls_field = f"{action.stage}_rolls"
        results_field = f"{action.stage}_results"
        # Command Re-roll (15.02) re-rolls ONE die. roll_index counts across every
        # weapon's dice in firing order; find the weapon that rolled it.
        owner: tuple[int, int] | None = None
        offset = 0
        for index, weapon_result in enumerate(pending_weapon_results(pending)):
            rolls = weapon_result.get(rolls_field, [])
            results = weapon_result.get(results_field, [])
            if action.roll_index is None:
                failed = next((i for i, ok in enumerate(results) if not ok), None)
                if failed is not None:
                    owner = (index, failed)
                    break
            elif action.roll_index < offset + len(rolls):
                owner = (index, action.roll_index - offset)
                break
            offset += len(rolls)
        if owner is None:
            if action.roll_index is None:
                raise HTTPException(
                    status_code=422,
                    detail=f"There are no failed {action.stage} rolls to re-roll.",
                )
            raise HTTPException(status_code=422, detail=f"There is no {action.stage} roll at that position.")

        def reroll_owner_die(_: int, combat: EngineCombatRerollRequest) -> dict[str, Any]:
            combat = combat.model_copy(update={"roll_index": owner[1]})
            return recalculate_combat(combat, reroll_one(command_reroll_index(combat)))

        update_weapon_dice(
            session,
            pending,
            action.stage,
            lambda index, _: index == owner[0],
            reroll_owner_die,
        )
        session.state[cp_field] = int(session.state[cp_field]) - 1
        session.state["stratagems_used"] = stratagem_log
        pending.rerolled_stages.add(action.stage)
        return respond(
            session,
            None,
            {"combat_result": redact_combat_result(pending)},
            player_id=request.player_id,
        )


@app.post("/api/engine/miracle-combat-roll")
def engine_miracle_combat_roll(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request, commit_combat=False)
        action = parse_model(MiracleCombatActionData, request.action_data)
        pending = require_pending_stage(session, action.stage)
        # roll_index counts across every weapon's dice; find the weapon that rolled it.
        rolls_field = f"{action.stage}_rolls"
        owner: tuple[int, int] | None = None
        offset = 0
        for index, weapon_result in enumerate(pending_weapon_results(pending)):
            count = len(weapon_result.get(rolls_field, []))
            if action.roll_index < offset + count:
                owner = (index, action.roll_index - offset)
                break
            offset += count
        if owner is None:
            raise HTTPException(status_code=422, detail=f"There is no {action.stage} roll at that position.")
        legacy: dict[str, Any] = {}

        def substitute(_: int, combat: EngineCombatRerollRequest) -> dict[str, Any]:
            legacy.update(substitute_engine_miracle_combat_roll(parse_model(EngineMiracleCombatRequest, {
                "game_state": session.state_copy(),
                "combat": combat.model_dump(),
                "die_index": action.die_index,
                "roll_index": owner[1],
                "unit_id": pending.target_id if action.stage == "save" else pending.attacker_id,
            })))
            return legacy["combat_result"]

        update_weapon_dice(session, pending, action.stage, lambda index, _: index == owner[0], substitute)
        store_state(session, legacy["game_state"])
        return respond(session, legacy["game_state"], {
            "combat_result": redact_combat_result(pending),
            "value": legacy["value"],
        }, player_id=request.player_id)


@app.post("/api/engine/apply-damage")
def engine_apply_damage(request: EngineActionRequest = Depends(authenticated_engine_action)):
    session = get_session(request.game_id)
    with session.lock:
        begin_action(session, request, commit_combat=False)
        parse_model(EmptyActionData, request.action_data)
        pending = session.pending_combat
        if pending is None:
            raise HTTPException(status_code=409, detail="There is no attack in progress.")
        if pending.revealed_stage != COMBAT_STAGES[-1]:
            raise HTTPException(status_code=409, detail="Reveal every roll before applying damage.")
        scoring_player = pending.attacker_team
        outcome = commit_pending_combat(session) or {}
        state = outcome.pop("game_state", None)
        return respond(
            session,
            state,
            outcome,
            player_id=request.player_id,
            private_fields={"secondary_objectives_completed": scoring_player},
        )
