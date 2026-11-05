import json
import logging
import math
import random
import re
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from typing import Any, List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from wh40kdc import Dataset
from .mathhammer import Context, Target, expected_damage, profile_from_dataset
from .validator import Roster, RosterEntry, validate
from .ai.advisor import get_suggestions
from .engine.state import (
    BoardUnit,
    FACTION_RULES,
    GameState,
    MISSION_DATA,
    Terrain,
    apply_heroic_intervention,
    apply_damage_by_model_with_fnp,
    calculate_shooting,
    check_battle_shock,
    check_line_of_sight,
    calculate_primary_score,
    calculate_mortal_wounds,
    get_movement_blocking_terrain,
    complete_fight_activation,
    create_game_from_rosters,
    get_deployment_zones,
    get_heroic_intervention_candidates,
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


GENERIC_ASTARTES_DETACHMENTS = [
    "Gladius Task Force", "Anvil Siege Force", "Ironstorm Spearhead",
    "Vanguard Spearhead", "Firestorm Assault Force", "Stormlance Task Force",
    "Orbital Assault Force", "1st Company Task Force",
]

SUBFACTION_DETACHMENTS = {
    "Imperial Fists": ["Emperor’s Shield"],
    "Dark Angels": ["Unforgiven Task Force", "Inner Circle Task Force", "Company of Hunters", "Lion's Blade Task Force", "Dark Age Arsenal", "Darkflight Pursuit", "Interrogation Conclave", "Wrath of the Rock"],
    "Blood Angels": ["Sons of Sanguinius", "Liberator Assault Group", "Angelic Host", "Rage-cursed Onslaught"],
    "Space Wolves": ["Champions of Russ", "Saga of the Beastslayer", "Saga of the Great Wolf"],
    "Black Templars": ["Righteous Crusaders", "Wrathful Procession", "Godhammer Assault Force"],
}

SUBFACTION_FACTION_IDS = {
    "Imperial Fists": "imperial-fists",
    "Dark Angels": "dark-angels",
    "Blood Angels": "blood-angels",
    "Space Wolves": "space-wolves",
    "Black Templars": "black-templars",
}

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


app = FastAPI(title="40Ksim Validator API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

ds = Dataset.embedded()
logger = logging.getLogger(__name__)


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
    if filename not in {"detachments.json", "enhancements.json"}:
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
    return weapon_id


class EntryData(BaseModel):
    instance_id: str
    datasheet_id: str
    size: int
    points: int | None = None
    is_warlord: bool = False
    enhancement: Optional[str] = None
    attached_to: Optional[str] = None

class RosterData(BaseModel):
    faction_id: str
    detachment_id: str
    points_limit: int
    entries: List[EntryData]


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


class EngineStartGameRequest(BaseModel):
    roster_1: dict[str, Any]
    roster_2: dict[str, Any]
    deployment_map: Literal[
        "Dawn of War",
        "Hammer and Anvil",
        "Search and Destroy",
    ] = "Dawn of War"
    primary_mission: str = "Take and Hold"
    player_1_secondaries: list[str] = Field(default_factory=list)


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
    player_1_units: list[dict[str, Any]]
    player_2_units: list[dict[str, Any]]
    player_1_vp: int = 0
    player_2_vp: int = 0
    player_1_cp: int = 0
    player_2_cp: int = 0
    deployment_map: Literal[
        "Dawn of War",
        "Hammer and Anvil",
        "Search and Destroy",
    ] = "Dawn of War"
    primary_mission: str = "Take and Hold"
    player_1_zone: dict[str, int] = Field(
        default_factory=lambda: get_deployment_zones("Dawn of War")[0]
    )
    player_2_zone: dict[str, int] = Field(
        default_factory=lambda: get_deployment_zones("Dawn of War")[1]
    )
    objectives: list[dict[str, Any]] = Field(
        default_factory=lambda: [
            {"id": 1, "x": 45.0, "y": 15.0, "controlled_by": 0},
            {"id": 2, "x": 45.0, "y": 33.0, "controlled_by": 0},
            {"id": 3, "x": 45.0, "y": 51.0, "controlled_by": 0},
        ]
    )
    primary_scored: list[str] = Field(default_factory=list)
    player_1_secondaries: list[str] = Field(default_factory=list)
    terrain: list[dict[str, Any]] = Field(default_factory=list)
    fight_active_player: int = Field(default=1, ge=1, le=2)
    fight_available_unit_ids: list[str] = Field(default_factory=list)
    winner: Optional[str] = None


class EngineReanimationRequest(EngineEndTurnRequest):
    pass


class EngineDeployUnitRequest(EngineEndTurnRequest):
    unit_id: str
    x: float
    y: float


class EngineActivateArmyRuleRequest(EngineEndTurnRequest):
    army_rule: Literal["waaagh", "combat-doctrine"]
    doctrine: Literal["Assault", "Devastator", "Tactical"] | None = None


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


class EngineShootRequest(BaseModel):
    attacker_id: str
    attacker_name: str
    attacker_model_count: int = Field(default=1, ge=1)
    attacker_leader_name: str | None = None
    attacker_leader_keywords: list[str] = Field(default_factory=list)
    attacker_has_attached_character: bool = False
    attacker_detachment_id: str = "none"
    attacker_keywords: list[str] = Field(default_factory=list)
    attacker_enhancement: str | None = None
    attacker_attacks_bonus: int = Field(default=0, ge=0)
    attacker_has_advanced: bool = False
    waaagh_active: bool = False
    active_doctrine: Literal["Assault", "Devastator", "Tactical"] | None = None
    target_id: str
    target_name: str
    target_toughness: int = Field(default=4, ge=1)
    target_save: int = Field(default=3, ge=2, le=7)
    target_current_wounds: int = Field(default=1, ge=0)
    target_max_wounds: int = Field(default=1, ge=1)
    target_model_count: int = Field(default=1, ge=0)
    target_wounds_per_model: int = Field(default=1, ge=1)
    target_invulnerable_save: int | None = Field(default=None, ge=2, le=7)
    target_feel_no_pain: int | None = Field(default=None, ge=2, le=6)
    target_keywords: list[str] = Field(default_factory=list)
    target_enhancement: str | None = None
    target_is_attached_leader: bool = False
    target_has_character_keyword: bool = False
    target_bodyguard_alive: bool = False
    attacker_x: float = 0.0
    attacker_y: float = 0.0
    target_x: float = 0.0
    target_y: float = 0.0
    terrain: list[dict[str, Any]] = Field(default_factory=list)
    weapon: dict[str, Any]


class EngineCombatRerollRequest(BaseModel):
    stage: Literal["hit", "wound", "save"]
    rerolling_player: int = Field(default=1, ge=1, le=2)
    player_1_cp: int = Field(default=0, ge=0)
    player_2_cp: int = Field(default=0, ge=0)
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


class EngineChargeRequest(EngineEndTurnRequest):
    attacker_id: str
    attacker_name: str
    target_id: str
    target_name: str
    distance: float = Field(ge=0)
    overwatch_decision: Literal["pending", "yes", "no"] = "pending"


class EngineHeroicInterventionRequest(EngineEndTurnRequest):
    charged_unit_id: str
    charging_unit_id: str
    character_id: str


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

    return metadata.get(
        faction_id,
        {"lore": "", "playstyle": "", "subfactions": {}},
    )

@app.get("/api/detachments")
def get_detachments(faction_id: str = "", subfaction: str = ""):
    results = ds.detachments
    if faction_id == "adeptus-astartes":
        allowed_names = GENERIC_ASTARTES_DETACHMENTS + (
            SUBFACTION_DETACHMENTS.get(subfaction, []) if subfaction else []
        )
        allowed_faction_ids = {"adeptus-astartes"}
        if subfaction in SUBFACTION_FACTION_IDS:
            allowed_faction_ids.add(SUBFACTION_FACTION_IDS[subfaction])

        filtered_results = []
        seen_ids = set()
        for detachment in results:
            detachment_id = detachment.get("id")
            if (
                detachment.get("faction_id") in allowed_faction_ids
                and detachment.get("name") in allowed_names
                and detachment_id not in seen_ids
            ):
                filtered_results.append({
                    "id": detachment_id,
                    "name": detachment.get("name"),
                })
                seen_ids.add(detachment_id)
        return filtered_results
    if faction_id:
        results = [d for d in results if d.get('faction_id') == faction_id]

    return [{"id": d.get('id'), "name": d.get('name')} for d in results]

@app.get("/api/detachments/{detachment_id}")
async def get_detachment_details(detachment_id: str):
    detachment = next((d for d in ds.detachments if d.get('id') == detachment_id), None)
    if not detachment:
        raise HTTPException(status_code=404, detail="Detachment not found")

    rules_faction_id = detachment.get("faction_id", "")
    army_rule = FACTION_RULES.get(rules_faction_id)
    if army_rule is None and rules_faction_id in ASTARTES_CHAPTER_FACTION_IDS:
        army_rule = FACTION_RULES.get("adeptus-astartes")
    if army_rule is None:
        army_rule = {
            "name": "Army Rule unavailable",
            "desc": "No army rule is configured for this faction.",
        }

    faction_id = mcp_faction_id(detachment.get("faction_id", ""))
    detachment_name = detachment.get("name", "")
    mcp_detachment = next(
        (
            item
            for item in load_mcp_faction_file(faction_id, "detachments.json")
            if normalize_rule_name(item.get("name", ""))
            == normalize_rule_name(detachment_name)
        ),
        {},
    )
    rule_text = mcp_detachment.get("ruleText", "").strip()
    if not rule_text:
        rule_text = (
            "Full rules text currently unavailable from 40k MCP data. "
            "Please check the official supplement."
        )

    stratagem_text = await call_40k_tool(
        "list_stratagems",
        {
            "faction": faction_id,
            "detachment": detachment_name.replace("’", "'"),
        },
    )
    stratagems = parse_mcp_stratagems(stratagem_text)
    try:
        mcp_enhancements = load_mcp_faction_file(faction_id, "enhancements.json")
    except HTTPException as error:
        logger.warning(
            "MCP enhancement text unavailable for detachment %s: %s",
            detachment_id,
            error.detail,
        )
        mcp_enhancements = []
    mcp_enhancements_by_name = {
        normalize_rule_name(enhancement["name"]): enhancement
        for enhancement in mcp_enhancements
        if isinstance(enhancement, dict) and isinstance(enhancement.get("name"), str)
    }

    enhancements = []
    for enhancement_id in detachment.get("enhancement_ids", []):
        enhancement = ds.enhancements.find(enhancement_id)
        if enhancement is None:
            continue
        local_enhancement = (
            enhancement
            if isinstance(enhancement, dict)
            else {
                "id": getattr(enhancement, "id", enhancement_id),
                "name": getattr(enhancement, "name", enhancement_id),
                "cost": getattr(enhancement, "cost", "?"),
            }
        )
        enhancement_name = local_enhancement.get("name", enhancement_id)
        mcp_enhancement = mcp_enhancements_by_name.get(
            normalize_rule_name(enhancement_name), {}
        )
        description = mcp_enhancement.get("effect")
        if not isinstance(description, str) or not description.strip():
            description = "Rules text pending MCP update"
        enhancements.append({
            "id": local_enhancement.get("id", enhancement_id),
            "name": enhancement_name,
            "cost": local_enhancement.get("cost", "?"),
            "description": description,
        })

    return {
        "id": detachment.get("id"),
        "name": mcp_detachment.get("name", detachment_name),
        "army_rule": {
            "name": army_rule["name"],
            "description": army_rule["desc"],
        },
        "rules": [{
            "name": mcp_detachment.get("ruleName", "Detachment Ability"),
            "description": rule_text,
        }],
        "stratagems": stratagems,
        "enhancements": enhancements,
    }

@app.get("/api/search")
def search_units(q: str = "", faction_id: str = "", limit: int = Query(500, ge=1, le=1000)):
    results = ds.units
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
            a_text = getattr(a, 'text', a.get('text') if isinstance(a, dict) else '')
            abilities_data.append({"name": a_name, "text": a_text})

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

            stats = {
                "Range": range_val,
                "A": get_stat(["a", "A", "attacks", "Attacks"]),
                "BS": get_stat(["bs", "BS", "ws", "WS", "skill", "Skill", "ballistic_skill", "weapon_skill"]),
                "WS": get_stat(["ws", "WS"]),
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

    # Extract and resolve wargear options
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

        wargear_data.append({
            "replaces": replaces_names,
            "choices": choice_names,
            "is_free": raw.get('is_free', True)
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
                            ability.get('text', "Structured mechanics available.")
                            if isinstance(ability, dict)
                            else getattr(ability, 'text', "Structured mechanics available.")
                            if ability
                            else "Structured mechanics available."
                        )
                    })

    # Build exactly the squad sizes allowed by the rules
    points_options = []
    seen_sizes = set()

    for tier in unit.points:
        if "models_max" in tier and tier["models_max"] is not None:
            size = tier["models_max"]
        else:
            size = tier["models"]

        if size not in seen_sizes:
            points_options.append({"models": size, "cost": tier["cost"]})
            seen_sizes.add(size)

    points_options.sort(key=lambda option: option["models"])

    return {
        "id": unit.id,
        "name": unit.name,
        "keywords": unit.keywords,
        "stats": {
            "M": profile.get("M", "-"), "T": profile.get("T", "-"),
            "SV": profile.get("Sv", "-"), "W": profile.get("W", "-"),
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
    if unit is None:
        raise HTTPException(status_code=404, detail="Unit not found")
    return [
        bodyguard.id
        for bodyguard in ds.bodyguards_attachable_from(unit.id)
    ]


@app.get("/api/codex/detachment/{detachment_name}")
async def get_codex_detachment(detachment_name: str, faction: str = ""):
    faction_id = faction.split("|", 1)[0].casefold()
    subfaction = faction.split("|", 1)[1] if "|" in faction else ""
    subfaction_id = SUBFACTION_FACTION_IDS.get(subfaction, "").casefold()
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
    attacker = ds.units.find(request.attacker_id)
    if attacker is None:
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
    entries = [RosterEntry(instance_id=e.instance_id, datasheet_id=e.datasheet_id, size=e.size, is_warlord=e.is_warlord, enhancement=e.enhancement, attached_to=e.attached_to) for e in roster_data.entries]
    roster = Roster(faction_id=roster_data.faction_id, detachment_id=roster_data.detachment_id, points_limit=roster_data.points_limit, entries=entries)
    violations = validate(roster, ds)
    return {"violations": [v.__dict__ for v in violations]}


@app.post("/api/engine/start-game")
def start_engine_game(request: EngineStartGameRequest):
    if request.primary_mission not in {
        mission["name"] for mission in MISSION_DATA["primary"].values()
    }:
        raise HTTPException(status_code=422, detail="Unknown primary mission.")
    if any(
        secondary not in {
            mission["name"] for mission in MISSION_DATA["secondary"].values()
        }
        for secondary in request.player_1_secondaries
    ):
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
    game_state.primary_mission = request.primary_mission
    game_state.player_1_secondaries = request.player_1_secondaries
    return asdict(game_state)


def prepare_roster_enhancements(roster_data: dict[str, Any]) -> dict[str, Any]:
    roster = dict(roster_data)
    entries = roster.get("entries", [])
    if not isinstance(entries, list):
        return roster

    enhanced_entries = [
        entry for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("enhancement"), str)
    ]
    if not enhanced_entries:
        return roster

    faction_id = mcp_faction_id(str(roster.get("faction_id", "")))
    enhancements = load_mcp_faction_file(faction_id, "enhancements.json")
    by_name = {
        normalize_rule_name(item.get("name", "")): item
        for item in enhancements
        if isinstance(item.get("name"), str)
    }

    enriched_entries = [dict(entry) if isinstance(entry, dict) else entry for entry in entries]
    for entry in enriched_entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("enhancement"), str):
            continue
        enhancement_name = entry["enhancement"]
        details = by_name.get(normalize_rule_name(enhancement_name))
        if details is None:
            logger.warning(
                "Could not resolve enhancement %r for faction %s; invulnerable save not applied",
                enhancement_name,
                faction_id,
            )
            continue
        effect = details.get("effect", "")
        invulnerable_saves = {
            int(value)
            for value in re.findall(
                r"\b([2-7])\+\s+invulnerable save\b",
                effect,
                flags=re.IGNORECASE,
            )
        } if isinstance(effect, str) else set()
        if len(invulnerable_saves) == 1:
            entry["invulnerable_save"] = invulnerable_saves.pop()
        elif len(invulnerable_saves) > 1:
            logger.info(
                "Enhancement %r has context-dependent invulnerable saves; not applying a static save",
                enhancement_name,
            )

    roster["entries"] = enriched_entries
    return roster


@app.get("/api/engine/mission-data")
def get_engine_mission_data():
    return MISSION_DATA


@app.get("/api/engine/faction-rules")
def get_engine_faction_rules():
    return FACTION_RULES


@app.post("/api/engine/deploy-unit")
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
    deployed_unit.x = request.x
    deployed_unit.y = request.y
    deployed_unit.is_deployed = True
    deployed_unit.is_in_reserves = False
    deployed_unit.has_moved = False
    if is_reserve_arrival:
        deployed_unit.has_moved = True
    game_state.player_1_zone = player_one_zone
    game_state.player_2_zone = player_two_zone
    return asdict(game_state)


@app.post("/api/engine/move-unit")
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
    if not (0 <= request.x <= 82 and 0 <= request.y <= 58):
        raise HTTPException(status_code=422, detail="Unit must remain fully on the battlefield.")

    movement_allowance = float(selected_unit.get("movement", 6.0))
    if request.advance_move:
        movement_allowance += float(request.movement_bonus or 0.0)
    if ((request.x - selected_unit.get("x", 0)) ** 2 + (
        request.y - selected_unit.get("y", 0)
    ) ** 2) ** 0.5 > movement_allowance:
        raise HTTPException(status_code=422, detail="Cannot move there. Out of movement range.")
    if request.fall_back:
        enemy_units = request.player_2_units if request.active_player == 1 else request.player_1_units
        if any(
            enemy.get("current_wounds", 0) > 0
            and ((request.x - enemy.get("x", 0)) ** 2 + (
                request.y - enemy.get("y", 0)
            ) ** 2) ** 0.5 <= 1
            for enemy in enemy_units
        ):
            raise HTTPException(
                status_code=422,
                detail="A unit Falling Back must end more than 1 inch from every enemy unit.",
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

    moving_unit.x = request.x
    moving_unit.y = request.y
    moving_unit.has_moved = True
    moving_unit.has_advanced = bool(request.advance_move)
    moving_unit.has_fallen_back = bool(request.fall_back)
    return asdict(game_state)


@app.post("/api/engine/fight-move")
def move_engine_fight_unit(request: EngineFightMoveRequest):
    if request.phase != "Fight":
        raise HTTPException(
            status_code=409,
            detail="Pile-In and Consolidation moves are only available during the Fight phase.",
        )
    if request.unit_id not in request.fight_available_unit_ids:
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
    if moving_data.get("team") != request.fight_active_player:
        raise HTTPException(status_code=422, detail="Unit does not belong to the active fight player.")
    if not moving_data.get("is_deployed", False) or moving_data.get("current_wounds", 0) <= 0:
        raise HTTPException(status_code=409, detail="Unit must be deployed and alive to move.")

    enemies = [
        unit for unit in units
        if unit.get("team") != request.fight_active_player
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
    if distance_moved > 3:
        raise HTTPException(status_code=422, detail="Pile-In and Consolidation moves are limited to 3 inches.")

    def nearest_enemy_distance(x: float, y: float) -> float:
        return min(
            math.hypot(x - enemy.get("x", 0), y - enemy.get("y", 0))
            for enemy in enemies
        )

    if nearest_enemy_distance(request.x, request.y) >= nearest_enemy_distance(
        moving_data.get("x", 0),
        moving_data.get("y", 0),
    ) - 1e-6:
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

    moving_unit.x = request.x
    moving_unit.y = request.y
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
    return GameState(**state_data)


@app.post("/api/engine/finish-deployment")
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
        game_state.phase = "Command"
        game_state.active_player = game_state.defender_id
        game_state.gain_cp(game_state.defender_id)

    return asdict(game_state)


@app.post("/api/engine/activate-army-rule")
def activate_engine_army_rule(request: EngineActivateArmyRuleRequest):
    if request.phase != "Command":
        raise HTTPException(
            status_code=409,
            detail="Army rules can only be activated during the Command phase.",
        )
    game_state = build_engine_game_state(
        request.model_dump(exclude={"army_rule", "doctrine"})
    )
    active_units = (
        game_state.player_1_units
        if game_state.active_player == 1
        else game_state.player_2_units
    )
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
        if request.doctrine is None:
            raise HTTPException(
                status_code=422,
                detail="A Combat Doctrine must be selected.",
            )
        if game_state.active_doctrine is not None:
            raise HTTPException(
                status_code=409,
                detail="A Combat Doctrine is already active.",
            )
        game_state.active_doctrine = request.doctrine

    return asdict(game_state)


@app.post("/api/engine/start-fight")
def start_engine_fight(request: EngineEndTurnRequest):
    state_data = request.model_dump()
    state_data["phase"] = "Fight"
    game_state = build_engine_game_state(state_data)
    for unit in [*game_state.player_1_units, *game_state.player_2_units]:
        unit.has_fought = False
    refresh_fight_activations(game_state, preferred_player=request.active_player)
    return asdict(game_state)


@app.post("/api/engine/score-primary")
def score_engine_primary(request: EngineEndTurnRequest):
    if request.phase != "Command":
        raise HTTPException(
            status_code=409,
            detail="Primary objectives can only be scored at the end of the Command phase.",
        )
    game_state = build_engine_game_state(request.model_dump())
    calculate_primary_score(game_state, request.active_player)
    game_state.phase = "Movement"
    return asdict(game_state)


@app.post("/api/engine/fight-activation")
def activate_engine_fight_unit(request: EngineFightActivationRequest):
    game_state = build_engine_game_state(
        request.model_dump(exclude={"unit_id"})
    )
    try:
        complete_fight_activation(game_state, request.unit_id)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return asdict(game_state)


@app.post("/api/engine/end-turn")
def end_engine_turn(request: EngineEndTurnRequest):
    if request.phase == "Fight" and request.fight_available_unit_ids:
        raise HTTPException(
            status_code=409,
            detail="Complete all eligible Fight activations before ending the turn.",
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
    for unit in [*game_state.player_1_units, *game_state.player_2_units]:
        check_battle_shock(unit)
    calculate_primary_score(game_state, request.active_player)
    if request.active_player == 2:
        for unit in [*game_state.player_1_units, *game_state.player_2_units]:
            unit.has_charged = False
            unit.has_fought = False
            unit.has_moved = False
            unit.has_advanced = False
            unit.has_fallen_back = False
            unit.cannot_charge_this_turn = False
            unit.remained_stationary = False
        game_state.fight_available_unit_ids = []
        game_state.fight_active_player = 1
    updated_state = asdict(game_state)

    next_active_player = 3 - request.active_player
    command_state = GameState(
        player_1_cp=game_state.player_1_cp,
        player_2_cp=game_state.player_2_cp,
    )
    command_state.gain_cp(next_active_player)
    updated_state["player_1_cp"] = command_state.player_1_cp
    updated_state["player_2_cp"] = command_state.player_2_cp
    if request.active_player == 2:
        updated_state["turn"] += 1
    updated_state["active_player"] = next_active_player
    updated_state["phase"] = "Command"
    if updated_state["turn"] > 5:
        if game_state.player_1_vp > game_state.player_2_vp:
            updated_state["winner"] = "Player 1"
        elif game_state.player_2_vp > game_state.player_1_vp:
            updated_state["winner"] = "Player 2"
        else:
            updated_state["winner"] = "Draw"
    return updated_state


@app.post("/api/engine/trigger-reanimation")
def trigger_engine_reanimation(request: EngineReanimationRequest):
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
    return {
        "game_state": asdict(game_state),
        "reanimation_log": reanimation_log,
    }


@app.post("/api/engine/shoot")
def shoot_engine_attack(request: EngineShootRequest):
    is_melee = str(request.weapon.get("range", "")).casefold() == "melee"
    if (
        not is_melee
        and request.attacker_has_advanced
        and request.active_doctrine != "Devastator"
    ):
        raise HTTPException(
            status_code=409,
            detail="This unit cannot shoot after Advancing without Devastator Doctrine.",
        )
    if (
        not is_melee
        and (request.target_is_attached_leader or request.target_has_character_keyword)
        and request.target_bodyguard_alive
    ):
        raise HTTPException(
            status_code=422,
            detail="Cannot target this Character. They are protected by a nearby unit.",
        )

    attacker = BoardUnit(
        instance_id=request.attacker_id,
        name=request.attacker_name,
        team=1,
        current_wounds=1,
        max_wounds=1,
        model_count=request.attacker_model_count,
        x=request.attacker_x,
        y=request.attacker_y,
        keywords=request.attacker_keywords,
        enhancement=request.attacker_enhancement,
        attacks_bonus=request.attacker_attacks_bonus,
    )
    print(f"Attacker Model Count: {attacker.model_count}")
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
        current_wounds=request.target_current_wounds,
        max_wounds=request.target_max_wounds,
        model_count=request.target_model_count,
        toughness=request.target_toughness,
        save=request.target_save,
        invulnerable_save=request.target_invulnerable_save,
        feel_no_pain=request.target_feel_no_pain,
        keywords=request.target_keywords,
        enhancement=request.target_enhancement,
        wounds_per_model=request.target_wounds_per_model,
        x=request.target_x,
        y=request.target_y,
    )
    try:
        terrain = [Terrain(**piece) for piece in request.terrain]
        if (
            not is_melee
            and not check_line_of_sight(attacker, target, terrain)
        ):
            raise HTTPException(
                status_code=422,
                detail="Line of Sight blocked by terrain.",
            )
        if str(request.weapon.get("range", "")).casefold() == "melee":
            return resolve_melee(
                attacker,
                target,
                request.weapon,
                attached_leader,
                detachment_id=request.attacker_detachment_id,
                has_attached_character=request.attacker_has_attached_character,
                waaagh_active=request.waaagh_active,
            )
        return calculate_shooting(
            attacker,
            target,
            request.weapon,
            attached_leader=attached_leader,
            detachment_id=request.attacker_detachment_id,
            has_attached_character=request.attacker_has_attached_character,
            waaagh_active=request.waaagh_active,
        )
    except TypeError as error:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid terrain data: {error}",
        ) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/api/engine/combat-reroll")
def reroll_engine_combat_dice(request: EngineCombatRerollRequest):
    cp_field = f"player_{request.rerolling_player}_cp"
    command_points = getattr(request, cp_field)
    if command_points < 1:
        raise HTTPException(
            status_code=409,
            detail="The player using Command Re-roll has no CP.",
        )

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
    stage_results = {
        "hit": request.hit_results,
        "wound": request.wound_results,
        "save": request.save_results,
    }[request.stage]
    if all(stage_results):
        raise HTTPException(
            status_code=422,
            detail=f"There are no failed {request.stage} rolls to re-roll.",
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

    hit_rolls = list(request.hit_rolls)
    hit_results = list(request.hit_results)
    wound_rolls = list(request.wound_rolls)
    wound_results = list(request.wound_results)
    save_rolls = list(request.save_rolls)
    save_results = list(request.save_results)
    lethal_hits, sustained_hits, _, twin_linked, devastating_wounds = weapon_keyword_rules(
        {"keywords": request.weapon_keywords}
    )
    lethal_wounds = request.lethal_wounds
    mortal_wounds = request.mortal_wounds
    mortal_damage = request.mortal_damage
    mortal_wound_dice = list(request.mortal_wound_dice)
    preserved_fnp_count = (
        min(request.mortal_wounds, len(request.fnp_rolls))
        if request.stage == "save"
        else 0
    )
    fnp_rolls = list(request.fnp_rolls[:preserved_fnp_count])
    fnp_results = list(request.fnp_results[:preserved_fnp_count])
    fnp_target = request.target_feel_no_pain
    additional_hits = sum(
        roll == 6 and succeeded
        for roll, succeeded in zip(hit_rolls, hit_results)
    ) * sustained_hits

    def reroll_failures(rolls: list[int], results: list[bool], target: int) -> tuple[list[int], list[bool]]:
        updated_rolls = [
            random.randint(1, 6) if not succeeded else roll
            for roll, succeeded in zip(rolls, results)
        ]
        return updated_rolls, [roll >= target for roll in updated_rolls]

    if request.stage == "hit":
        hit_rolls, hit_results = reroll_failures(
            hit_rolls, hit_results, request.hit_target
        )
        critical_hits = sum(
            roll == 6 and succeeded
            for roll, succeeded in zip(hit_rolls, hit_results)
        )
        additional_hits = critical_hits * sustained_hits
        lethal_wounds = critical_hits if lethal_hits else 0
        wound_rolls = [
            random.randint(1, 6)
            for _ in range(sum(hit_results) + additional_hits - lethal_wounds)
        ]
        if twin_linked:
            wound_rolls = [
                random.randint(1, 6) if roll < request.wound_target else roll
                for roll in wound_rolls
            ]
        wound_results = [
            roll >= request.wound_target for roll in wound_rolls
        ]
        devastating_wound_count = (
            sum(roll == 6 and succeeded for roll, succeeded in zip(wound_rolls, wound_results))
            if devastating_wounds
            else 0
        )
        save_rolls = [
            random.randint(1, 6)
            for _ in range(sum(wound_results) + lethal_wounds - devastating_wound_count)
        ]
        save_results = [
            roll >= request.save_target for roll in save_rolls
        ]
    elif request.stage == "wound":
        wound_rolls, wound_results = reroll_failures(
            wound_rolls, wound_results, request.wound_target
        )
        devastating_wound_count = (
            sum(roll == 6 and succeeded for roll, succeeded in zip(wound_rolls, wound_results))
            if devastating_wounds
            else 0
        )
        save_rolls = [
            random.randint(1, 6)
            for _ in range(sum(wound_results) + lethal_wounds - devastating_wound_count)
        ]
        save_results = [
            roll >= request.save_target for roll in save_rolls
        ]
    else:
        devastating_wound_count = (
            sum(roll == 6 and succeeded for roll, succeeded in zip(wound_rolls, wound_results))
            if devastating_wounds
            else 0
        )
        save_rolls, save_results = reroll_failures(
            save_rolls, save_results, request.save_target
        )

    hits = sum(hit_results) + additional_hits
    wounds = sum(wound_results) + lethal_wounds
    failed_saves = sum(not saved for saved in save_results)
    damage_expression = request.damage_characteristic or str(request.damage_per_wound)
    if request.stage != "save":
        mortal_wound_dice = []
        mortal_wounds = 0
        for _ in range(devastating_wound_count):
            individual_rolls: list[int] = []
            mortal_wounds += roll_damage(damage_expression, individual_rolls)
            mortal_wound_dice.extend(individual_rolls)
        fnp_target = request.target_feel_no_pain
        fnp_result = calculate_mortal_wounds(
            BoardUnit(
                instance_id="reroll-target-mortal",
                name=request.target_name,
                team=2,
                current_wounds=request.target_current_wounds,
                max_wounds=request.target_current_wounds,
                model_count=request.target_model_count,
                wounds_per_model=request.target_wounds_per_model,
                feel_no_pain=fnp_target,
            ),
            mortal_wounds,
        )
        mortal_damage = fnp_result["damage"]
        fnp_rolls = fnp_result["fnp_rolls"]
        fnp_results = fnp_result["fnp_results"]

    if request.stage == "save" and request.damage_values:
        damage_rolls = list(request.damage_rolls) or [None] * len(save_results)
        damage_values = list(request.damage_values)
        for index, saved in enumerate(save_results):
            if saved:
                damage_rolls[index] = None
                damage_values[index] = 0
            elif damage_values[index] == 0:
                individual_rolls: list[int] = []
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
        current_wounds=max(0, request.target_current_wounds - mortal_damage),
        max_wounds=request.target_current_wounds,
        model_count=request.target_model_count,
        wounds_per_model=request.target_wounds_per_model,
        feel_no_pain=request.target_feel_no_pain,
    )
    damage_target.model_count = math.ceil(
        damage_target.current_wounds / max(1, damage_target.wounds_per_model)
    )
    (
        normal_damage,
        applied_damage_values,
        normal_fnp_rolls,
        normal_fnp_results,
    ) = apply_damage_by_model_with_fnp(
        damage_target,
        damage_values,
    )
    fnp_rolls.extend(normal_fnp_rolls)
    fnp_results.extend(normal_fnp_results)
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
        "fnp_rolls": fnp_rolls,
        "fnp_results": fnp_results,
        "fnp_target": fnp_target,
        "log": (
            f"{request.attacker_name} caused {failed_saves} unsaved {wound_label} "
            f"({damage} damage) to {request.target_name}."
        ),
    }
    result["player_1_cp"] = request.player_1_cp - (
        1 if request.rerolling_player == 1 else 0
    )
    result["player_2_cp"] = request.player_2_cp - (
        1 if request.rerolling_player == 2 else 0
    )
    return result


@app.post("/api/engine/charge")
def resolve_engine_charge(request: EngineChargeRequest):
    if request.phase != "Charge":
        raise HTTPException(
            status_code=409,
            detail="Charges can only be resolved during the Charge phase.",
        )
    game_state = build_engine_game_state(request.model_dump(
        exclude={"attacker_id", "attacker_name", "target_id", "target_name", "distance", "overwatch_decision"}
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
    if target.current_wounds <= 0 or (
        attacker.current_wounds <= 0 and request.overwatch_decision != "no"
    ):
        raise HTTPException(status_code=409, detail="Destroyed units cannot declare or receive a charge.")

    defender_cp = (
        game_state.player_1_cp if target.team == 1 else game_state.player_2_cp
    )
    overwatch_weapon = next(
        (
            weapon for weapon in target.weapons
            if str(weapon.get("range", "")).casefold() != "melee"
        ),
        None,
    )
    if (
        request.overwatch_decision == "pending"
        and defender_cp >= 1
        and overwatch_weapon is not None
    ):
        return {"overwatch_prompt": True}

    overwatch_result = None
    if request.overwatch_decision == "yes":
        if defender_cp < 1:
            raise HTTPException(status_code=409, detail="The defending player has no CP for Overwatch.")
        if overwatch_weapon is None:
            raise HTTPException(status_code=422, detail="The target has no ranged weapon for Overwatch.")
        if target.team == 1:
            game_state.player_1_cp -= 1
        else:
            game_state.player_2_cp -= 1
        try:
            overwatch_result = calculate_shooting(
                target,
                attacker,
                overwatch_weapon,
                overwatch=True,
                waaagh_active=game_state.waaagh_active,
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        attacker.current_wounds = max(
            0,
            attacker.current_wounds - int(overwatch_result["damage"]),
        )
        attacker.model_count = min(
            attacker.model_count,
            math.ceil(attacker.current_wounds / max(1, attacker.wounds_per_model)),
        )
        return {
            "overwatch_prompt": False,
            "overwatch_result": overwatch_result,
            "charge_result": None,
            "game_state": asdict(game_state),
        }

    if attacker.current_wounds <= 0:
        charge_result = {"success": False, "rolls": [], "total": 0}
    else:
        try:
            charge_result = resolve_charge(attacker, target, request.distance)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        if charge_result["success"]:
            dx = attacker.x - target.x
            dy = attacker.y - target.y
            separation = math.hypot(dx, dy) or 1
            attacker.x = target.x + dx / separation
            attacker.y = target.y + dy / separation
            attacker.has_charged = True
            attacker.is_in_melee = True
            target.is_in_melee = True

    return {
        "overwatch_prompt": False,
        "overwatch_result": overwatch_result,
        "charge_result": charge_result,
        "heroic_intervention_candidates": [
            {
                "instance_id": character.instance_id,
                "name": character.name,
            }
            for character in (
                get_heroic_intervention_candidates(game_state, target, attacker)
                if charge_result["success"]
                else []
            )
        ],
        "game_state": asdict(game_state),
    }


@app.post("/api/engine/heroic-intervention")
def resolve_engine_heroic_intervention(
    request: EngineHeroicInterventionRequest,
):
    if request.phase != "Charge":
        raise HTTPException(
            status_code=409,
            detail="Heroic Intervention can only be resolved during the Charge phase.",
        )
    game_state = build_engine_game_state(request.model_dump(
        exclude={"charged_unit_id", "charging_unit_id", "character_id"}
    ))
    units = [*game_state.player_1_units, *game_state.player_2_units]
    charged_unit = next(
        (unit for unit in units if unit.instance_id == request.charged_unit_id),
        None,
    )
    charging_unit = next(
        (unit for unit in units if unit.instance_id == request.charging_unit_id),
        None,
    )
    character = next(
        (unit for unit in units if unit.instance_id == request.character_id),
        None,
    )
    if charged_unit is None or charging_unit is None or character is None:
        raise HTTPException(status_code=404, detail="A Heroic Intervention unit was not found.")
    if (
        charging_unit.team != request.active_player
        or charged_unit.team == charging_unit.team
        or not charging_unit.has_charged
        or charging_unit.current_wounds <= 0
        or charged_unit.current_wounds <= 0
        or not charging_unit.is_deployed
        or not charged_unit.is_deployed
    ):
        raise HTTPException(status_code=422, detail="Invalid Heroic Intervention charge.")
    defender_cp = (
        game_state.player_1_cp if character.team == 1 else game_state.player_2_cp
    )
    if defender_cp < 1:
        raise HTTPException(
            status_code=409,
            detail="The defending player has no CP for Heroic Intervention.",
        )
    try:
        apply_heroic_intervention(
            game_state,
            character,
            charged_unit,
            charging_unit,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return asdict(game_state)


@app.post("/api/engine/grenade")
def resolve_engine_grenade(request: EngineGrenadeRequest):
    if request.phase != "Shooting":
        raise HTTPException(
            status_code=409,
            detail="Grenades can only be used during the Shooting phase.",
        )
    game_state = build_engine_game_state(
        request.model_dump(exclude={"attacker_id", "target_id"})
    )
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
        raise HTTPException(status_code=404, detail="A Grenade unit was not found.")
    if (
        attacker.team != request.active_player
        or target.team == attacker.team
        or not attacker.is_deployed
        or not target.is_deployed
        or attacker.is_embarked
        or target.is_embarked
    ):
        raise HTTPException(status_code=422, detail="Invalid Grenade attacker or target.")
    if attacker.team == 1:
        if game_state.player_1_cp < 1:
            raise HTTPException(status_code=409, detail="The attacking player has no CP for Grenades.")
        game_state.player_1_cp -= 1
    else:
        if game_state.player_2_cp < 1:
            raise HTTPException(status_code=409, detail="The attacking player has no CP for Grenades.")
        game_state.player_2_cp -= 1

    try:
        grenade_result = resolve_grenade_stratagem(attacker, target)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {
        "game_state": asdict(game_state),
        "grenade_result": grenade_result,
    }


@app.post("/api/advise")
def get_advice(roster_data: RosterData):
    entries = [RosterEntry(instance_id=e.instance_id, datasheet_id=e.datasheet_id, size=e.size, is_warlord=e.is_warlord, enhancement=e.enhancement, attached_to=e.attached_to) for e in roster_data.entries]
    roster = Roster(faction_id=roster_data.faction_id, detachment_id=roster_data.detachment_id, points_limit=roster_data.points_limit, entries=entries)
    suggestions = get_suggestions(roster, "gunline", ds)
    return {"suggestions": [s.__dict__ for s in suggestions]}