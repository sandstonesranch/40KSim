from dataclasses import InitVar, dataclass, field
import copy
import math
import random
import types
import re
from typing import Any

from wh40kdc import Dataset, describe_scoring_card


MISSION_DATASET = Dataset.embedded()


def _is_11th_edition(record: dict[str, Any]) -> bool:
    game_version = record.get("game_version")
    return isinstance(game_version, dict) and game_version.get("edition") == "11th"


def _mission_card_description(card: dict[str, Any]) -> str:
    text = card.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    return "\n".join(describe_scoring_card(card))


_mission_cards = [
    card for card in MISSION_DATASET.mission_cards.all if _is_11th_edition(card)
]
_primary_cards = [card for card in _mission_cards if card.get("card_type") == "primary"]
_secondary_cards = [card for card in _mission_cards if card.get("card_type") == "secondary"]

MISSION_DATA = {
    "primary": {
        card["id"]: {"name": card["name"], "desc": _mission_card_description(card)}
        for card in _primary_cards
    },
    "secondary": {
        card["id"]: {"name": card["name"], "desc": _mission_card_description(card)}
        for card in _secondary_cards
    },
}

FORCE_DISPOSITIONS = tuple(
    disposition["name"]
    for disposition in MISSION_DATASET.force_dispositions.all
    if _is_11th_edition(disposition)
)
_force_disposition_name_by_id = {
    disposition["id"]: disposition["name"]
    for disposition in MISSION_DATASET.force_dispositions.all
    if _is_11th_edition(disposition)
}
PRIMARY_MISSION_NAMES = tuple(mission["name"] for mission in MISSION_DATA["primary"].values())
DEFAULT_PLAYER_1_DISPOSITION = FORCE_DISPOSITIONS[0]
DEFAULT_PLAYER_2_DISPOSITION = FORCE_DISPOSITIONS[1]
DEFAULT_PRIMARY_MISSION = PRIMARY_MISSION_NAMES[0]

MISSION_MATRIX = {
    (
        _force_disposition_name_by_id[matchup["disposition"]],
        _force_disposition_name_by_id[matchup["opponent_disposition"]],
    ): MISSION_DATA["primary"][matchup["mission_id"]]["name"]
    for matchup in MISSION_DATASET.mission_matchups.all
    if _is_11th_edition(matchup)
    and matchup["disposition"] in _force_disposition_name_by_id
    and matchup["opponent_disposition"] in _force_disposition_name_by_id
    and matchup["mission_id"] in MISSION_DATA["primary"]
}


def _secondary_condition_type(card: dict[str, Any]) -> str | None:
    per_values = {
        award.get("per")
        for award in card.get("awards", [])
        if isinstance(award.get("per"), str)
    }
    if any(value.startswith("enemy-character-model") for value in per_values):
        return "destroy_character"
    if any(value.startswith("enemy-model-with-wounds-10-or-more") for value in per_values):
        return "destroy_wounds_10"
    if any(value.startswith("enemy-unit-of-13-or-more-starting-strength") for value in per_values):
        return "destroy_strength_13"
    if "enemy-unit-destroyed-this-turn" in per_values:
        return "destroy_unit"
    return None


def _secondary_vp_value(card: dict[str, Any]) -> int:
    values = [
        award.get(field_name, 0)
        for award in card.get("awards", [])
        for field_name in ("vp", "vp_max", "vp_per")
        if isinstance(award.get(field_name), int)
    ]
    return max(values, default=0)


SECONDARY_MISSION_DECK = [
    {
        **card,
        "description": _mission_card_description(card),
        "vp_value": _secondary_vp_value(card),
        "condition_type": _secondary_condition_type(card),
    }
    for card in _secondary_cards
]

TRANSPORT_CAPACITIES_BY_NAME = {
    "rhino": 10,
    "trukk": 12,
}

FACTION_RULES = {
    "adeptus-astartes": {
        "name": "Combat Doctrines",
        "desc": (
            "At the start of your Command phase, you can select one of the following "
            "Combat Doctrines to be active for your army. Each Doctrine can only be "
            "selected once per battle, and only one Doctrine can be active per unit "
            "at a time. If a rule makes a new Doctrine active for a unit, the previous "
            "one ends.\n\n"
            "Assault Doctrine: When this unit makes an Advance move, it is still "
            "eligible to declare a charge.\n\n"
            "Devastator Doctrine: This unit's ranged attacks have the [ASSAULT] "
            "keyword (can shoot after Advancing).\n\n"
            "Tactical Doctrine: When this unit makes a Fall Back move, it is still "
            "eligible to shoot and declare a charge.\n\n"
            "Certain detachments (Assault/Tactical/Devastator Brethren) grant an "
            "extra use of their respective Doctrine."
        ),
    },
    "orks": {
        "name": "WAAAGH!",
        "desc": "Once per battle, at the start of your Command phase, call a WAAAGH! to empower Ork units for the battle round.",
    },
    "necrons": {
        "name": "Reanimation Protocols",
        "desc": "Heal D3 wounds at the end of the Command phase.",
    },
    "adeptus-custodes": {
        "name": "Martial Ka'tah",
        "desc": "At the start of your Command phase your Adeptus Custodes units are readied. A readied unit can select one ka'tah ability (Conservai, Calistus, Salvus, Dacatarai, Kaptaris, Rendax) and is then no longer readied.",
    },
    "chaos-space-marines": {
        "name": "Dark Pacts",
        "desc": "When a Chaos Space Marines unit is selected to shoot or fight, choose Lethal Hits or Sustained Hits and take a Leadership test.",
    },
    "adeptus-mechanicus": {
        "name": "Doctrina Imperatives",
        "desc": "At the start of your Command phase, select Protector or Conqueror for your Adeptus Mechanicus army.",
    },
    "aeldari": {
        "name": "Strands of Fate",
        "desc": "At battle start, roll six dice and retain the results as Fate Dice for later substitution.",
    },
    "world-eaters": {
        "name": "Blood Tithe",
        "desc": "Gain Blood Tithe points when enemy units are destroyed and spend them on army-wide benefits.",
    },
    "tyranids": {
        "name": "Synaptic Imperatives",
        "desc": (
            "At the start of your Command phase, select an Imperative. Tyranid units "
            "within 6\" of a friendly Synapse unit gain its benefit until your next "
            "Command phase."
        ),
    },
    "chaos-daemons": {
        "name": "Shadow of Chaos",
        "desc": (
            "Daemon units within 6\" of another friendly Daemon unit are in the Shadow: "
            "they get +1 to Battle-shock tests and heal D3 wounds at the start of your "
            "Command phase."
        ),
    },
    "leagues-of-votann": {
        "name": "Judgement Tokens",
        "desc": (
            "When an enemy unit destroys a Votann unit, the unit that made the kill "
            "gains a Judgement Token (maximum 3). Votann attacks against that unit gain "
            "+1 to Hit with 1 token, +1 to Wound with 2, and both with 3."
        ),
    },
    "grey-knights": {
        "name": "Teleport Assault",
        "desc": (
            "At the end of your opponent's turn, you can remove up to 3 of your units "
            "from the battlefield and place them into Reserves to Deep Strike."
        ),
    },
    "genestealer-cults": {
        "name": "Cult Ambush",
        "desc": (
            "When a Genestealer Cults unit is destroyed, roll a D6. On a 4+ it returns "
            "to Reserves at full strength and can Deep Strike. Each unit can only return "
            "once per game."
        ),
    },
    "astra-militarum": {
        "name": "Voice of Command",
        "desc": (
            "In your Command phase, each Officer can issue one Order to another friendly "
            "unit within 6\": Take Aim! (+1 to ranged Hit rolls) or Move! Move! Move! (if "
            "it Advances, add 6\" to its Move instead of rolling). Orders last until the "
            "end of your turn."
        ),
    },
    "adepta-sororitas": {
        "name": "Acts of Faith",
        "desc": (
            "At the start of each battle round, gain 1 Miracle Die. Substitute a Miracle "
            "Die for a Hit, Wound, Save or Charge roll, once per phase for each unit."
        ),
    },
    "drukhari": {
        "name": "Power from Pain",
        "desc": (
            "Gain 1 Pain Token when an enemy unit is destroyed or fails a Battle-shock "
            "test. Spend tokens to Empower a unit for the turn: 1 for +1 to Advance and "
            "Charge rolls, or 2 for +1 to melee Hit rolls."
        ),
    },
}

# Unit x/y coordinates are stored in inches; the 10 pixels-per-inch scale only
# applies when the client draws them.
AURA_RANGE_INCHES = 6.0
MAX_JUDGEMENT_TOKENS = 3
SYNAPTIC_IMPERATIVES = ("Invulnerable Save", "Sustained Hits", "Lethal Hits")
SYNAPTIC_INVULNERABLE_SAVE = 5
SYNAPTIC_AURA_PREFIX = "synaptic-imperative:"
SHADOW_OF_CHAOS_AURA = "shadow-of-chaos"
MAX_TELEPORT_ASSAULT_UNITS = 3
CULT_AMBUSH_ROLL = 4
ORDER_BUFFS = {"Take Aim!": "take-aim", "Move! Move! Move!": "move-move-move"}
ORDER_ADVANCE_BONUS = 6.0
FIRST_PLAYER = 1
EMPOWER_ADVANCE_CHARGE_BUFF = "empower-advance-charge"
EMPOWER_MELEE_HIT_BUFF = "empower-melee-hit"
PAIN_TOKEN_BUFFS = {
    "advance-charge": (EMPOWER_ADVANCE_CHARGE_BUFF, 1),
    "melee-hit": (EMPOWER_MELEE_HIT_BUFF, 2),
}


@dataclass
class ArmyRule:
    faction_id: str
    name: str
    description: str
    owner_player_id: int

    def trigger_phase_start(
        self,
        game_state: "GameState",
        player_id: int,
    ) -> dict[str, Any] | None:
        return None


@dataclass
class ChoiceArmyRule(ArmyRule):
    choice_key: str
    choices: tuple[str, ...]

    def trigger_phase_start(
        self,
        game_state: "GameState",
        player_id: int,
    ) -> dict[str, Any]:
        return {
            "faction_id": self.faction_id,
            "rule_name": self.name,
            "choice_key": self.choice_key,
            "choices": list(self.choices),
            "player_id": player_id,
        }


def army_rule_for_faction(faction_id: str) -> ArmyRule | None:
    faction_id = normalize_army_rule_faction(faction_id)
    rule = FACTION_RULES.get(faction_id)
    if rule is None:
        return None
    if faction_id == "adeptus-astartes":
        return ChoiceArmyRule(faction_id, rule["name"], rule["desc"], 1, "doctrine", ("Assault", "Devastator", "Tactical"))
    # Adeptus Custodes (Martial Ka'tah) is not an army-wide choice: each readied unit selects its own
    # ka'tah when that ka'tah's timing comes up (see use_katah).
    if faction_id == "adeptus-mechanicus":
        return ChoiceArmyRule(faction_id, rule["name"], rule["desc"], 1, "doctrina", ("Protector", "Conqueror"))
    if faction_id == "tyranids":
        return ChoiceArmyRule(faction_id, rule["name"], rule["desc"], 1, "synaptic_imperative", SYNAPTIC_IMPERATIVES)
    return ArmyRule(faction_id, rule["name"], rule["desc"], 1)


def normalize_army_rule_faction(faction_id: str) -> str:
    normalized = faction_id.split("|", 1)[0].strip().casefold().replace(" ", "-")
    if normalized in {
        "space-marines", "blood-angels", "dark-angels", "ultramarines",
        "imperial-fists", "black-templars", "salamanders", "raven-guard",
        "iron-hands", "white-scars", "space-wolves", "deathwatch",
    }:
        return "adeptus-astartes"
    if normalized == "ork":
        return "orks"
    return normalized

def register_unit_destruction(
    game_state: "GameState",
    player_id: int,
    unit_faction: str,
    unit_id: str | None = None,
    destroyer_id: str | None = None,
) -> int:
    if unit_id is not None and unit_id in game_state.blood_tithe_registered_destructions:
        return game_state.blood_tithe_points
    if (
        game_state.blood_tithe_player == player_id
        and normalize_army_rule_faction(unit_faction) != "world-eaters"
    ):
        game_state.blood_tithe_points += 1
        if unit_id is not None:
            game_state.blood_tithe_registered_destructions.append(unit_id)
    destroyed_unit = next(
        (
            unit
            for unit in (*game_state.player_1_units, *game_state.player_2_units)
            if unit.instance_id == unit_id
        ),
        None,
    )
    if destroyed_unit is not None:
        resolve_destruction_triggers(game_state, destroyed_unit, destroyer_id)
    return game_state.blood_tithe_points


def army_rules_for_rosters(roster_factions: list[tuple[str, int]]) -> list[ArmyRule]:
    rules: list[ArmyRule] = []
    for faction_id, player_id in roster_factions:
        normalized_id = normalize_army_rule_faction(faction_id)
        definition = FACTION_RULES.get(normalized_id)
        if definition is None:
            continue
        rule = army_rule_for_faction(normalized_id)
        if rule is not None:
            rule.owner_player_id = player_id
            rules.append(rule)
    return rules

DEPLOYMENT_MAPS = {
    "Dawn of War": (
        {"x": 0, "y": 0, "width": 900, "height": 120},
        {"x": 0, "y": 540, "width": 900, "height": 120},
    ),
    "Hammer and Anvil": (
        {"x": 0, "y": 0, "width": 120, "height": 660},
        {"x": 780, "y": 0, "width": 120, "height": 660},
    ),
    "Search and Destroy": (
        {"x": 0, "y": 0, "width": 200, "height": 200},
        {"x": 700, "y": 460, "width": 200, "height": 200},
    ),
}


def get_deployment_zones(
    deployment_map: str,
) -> tuple[dict[str, int], dict[str, int]]:
    try:
        player_one_zone, player_two_zone = DEPLOYMENT_MAPS[deployment_map]
    except KeyError as error:
        raise ValueError(f"Unknown deployment map '{deployment_map}'.") from error
    return player_one_zone.copy(), player_two_zone.copy()


def has_infiltrators_keyword(keywords: list[str]) -> bool:
    return any("infiltrators" in keyword.casefold() for keyword in keywords)


def is_within_infiltrator_exclusion_zone(
    center_x: float,
    center_y: float,
    enemy_zone: dict[str, int],
    radius: float = 90,
) -> bool:
    distance_x = max(
        enemy_zone["x"] - center_x,
        0,
        center_x - (enemy_zone["x"] + enemy_zone["width"]),
    )
    distance_y = max(
        enemy_zone["y"] - center_y,
        0,
        center_y - (enemy_zone["y"] + enemy_zone["height"]),
    )
    return distance_x**2 + distance_y**2 <= radius**2


def get_objectives_for_map(
    deployment_map: str,
) -> list[dict[str, float | int]]:
    objective_layouts = {
        "Dawn of War": [(450, 60), (225, 330), (450, 330), (675, 330), (450, 600)],
        "Hammer and Anvil": [(60, 330), (300, 330), (450, 330), (600, 330), (840, 330)],
        "Search and Destroy": [(100, 100), (450, 180), (300, 330), (600, 330), (800, 560)],
    }
    try:
        coordinates = objective_layouts[deployment_map]
    except KeyError as error:
        raise ValueError(f"Unknown deployment map '{deployment_map}'.") from error
    return [
        {"id": index, "x": x / 10, "y": y / 10, "controlled_by": 0}
        for index, (x, y) in enumerate(coordinates, start=1)
    ]


@dataclass
class Model:
    model_id: str
    x: float
    y: float
    wounds: int
    base_size: float = 1.0
    z: float = 0.0
    # Names of the LIMITED weapons (those with `models_equipped`) this model carries. The
    # defender picks which model is removed (05.04), and its wargear goes with it.
    wargear: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not math.isfinite(self.base_size) or self.base_size <= 0:
            raise ValueError("Model base_size must be a positive finite number.")
        if not math.isfinite(self.z) or self.z < 0:
            raise ValueError("Model z must be a non-negative finite number.")


@dataclass
class BoardUnit:
    instance_id: str
    name: str
    team: int
    current_wounds: int
    max_wounds: int
    faction_id: str = ""
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    weapons: list[dict[str, Any]] = field(default_factory=list)
    stats: dict[str, str | int] = field(default_factory=dict)
    feel_no_pain: int | None = None
    attached_to: str | None = None
    keywords: list[str] = field(default_factory=list)
    toughness: int = 4
    models: list[Model] = field(default_factory=list)
    base_size: float = 1.0
    model_count: InitVar[int | None] = None
    max_models: int = 1
    objective_control: int = 1
    objective_control_before_battle_shock: int | None = None
    save: int = 3
    invulnerable_save: int | None = None
    is_in_melee: bool = False
    is_deployed: bool = False
    is_in_reserves: bool = False
    is_embarked: bool = False
    capacity: int = 0
    embarked_units: list[str] = field(default_factory=list)
    movement: float = 6.0
    advance_movement: float = 0.0
    wounds_per_model: int = 1
    leadership: int = 7
    is_attached_leader: bool = False
    # 05.04: the owning player chooses which models are removed. Model ids listed
    # here are removed first, in order (an already-wounded model always goes first).
    casualty_order: list[str] = field(default_factory=list)
    is_attached_bodyguard: bool = False
    is_battle_shocked: bool = False
    has_charged: bool = False
    has_shot: bool = False
    has_fought: bool = False
    has_moved: bool = False
    has_advanced: bool = False
    has_fallen_back: bool = False
    cannot_charge_this_turn: bool = False
    remained_stationary: bool = False
    points: int = 0
    enhancement: str | None = None
    enhancement_id: str | None = None
    attacks_bonus: int = 0
    enhancement_modifiers: list[str] = field(default_factory=list)
    judgement_tokens: int = 0
    active_auras: list[str] = field(default_factory=list)
    has_ambushed: bool = False
    turn_buffs: list[str] = field(default_factory=list)
    has_orders_ability: bool = False
    # Martial Ka'tah (Adeptus Custodes): readied at the start of its owner's Command phase; selecting a
    # ka'tah un-readies the unit and `katah_active` holds it until the end of the turn.
    katah_readied: bool = False
    katah_active: str | None = None

    def __post_init__(self, model_count: int | None) -> None:
        if not self.models:
            count = (
                max(0, model_count)
                if model_count is not None
                else min(
                    max(0, self.max_models),
                    math.ceil(self.current_wounds / max(1, self.wounds_per_model)),
                )
            )
            columns = max(1, math.ceil(math.sqrt(count)))
            offsets = [
                (index % columns, index // columns)
                for index in range(count)
            ]
            offset_x = (
                sum(column for column, _ in offsets) / count if count else 0
            )
            offset_y = sum(row for _, row in offsets) / count if count else 0
            remaining_wounds = max(0, self.current_wounds)
            extra_wounds = max(0, remaining_wounds - count)
            spacing = max(1.0, self.base_size)
            for index in range(count):
                column, row = offsets[index]
                wounds = (
                    1 + min(max(0, self.wounds_per_model - 1), extra_wounds)
                    if model_count is not None
                    else min(max(1, self.wounds_per_model), remaining_wounds)
                )
                self.models.append(
                    Model(
                        model_id=f"{self.instance_id}:model-{index + 1}",
                        x=self.x + (column - offset_x) * spacing,
                        y=self.y + (row - offset_y) * spacing,
                        wounds=wounds,
                        base_size=self.base_size,
                        z=self.z,
                    )
                )
                if model_count is not None:
                    extra_wounds -= wounds - 1
                else:
                    remaining_wounds -= wounds
        else:
            self.models = [
                Model(**model) if isinstance(model, dict) else model
                for model in self.models
            ]
            self.x, self.y = unit_model_center(self)
            self.z = unit_model_height(self)
        self.max_models = max(self.max_models, len(self.models))
        if self.is_battle_shocked:
            if self.objective_control_before_battle_shock is None:
                self.objective_control_before_battle_shock = self.objective_control
            self.objective_control = 0


def set_battle_shocked(unit: BoardUnit, shocked: bool) -> None:
    if shocked:
        if not unit.is_battle_shocked and unit.objective_control_before_battle_shock is None:
            unit.objective_control_before_battle_shock = unit.objective_control
        unit.objective_control = 0
    else:
        if unit.objective_control_before_battle_shock is not None:
            unit.objective_control = unit.objective_control_before_battle_shock
        unit.objective_control_before_battle_shock = None
    unit.is_battle_shocked = shocked


def unit_model_center(unit: BoardUnit) -> tuple[float, float]:
    if not unit.models:
        return unit.x, unit.y
    return (
        sum(model.x for model in unit.models) / len(unit.models),
        sum(model.y for model in unit.models) / len(unit.models),
    )


def unit_model_height(unit: BoardUnit) -> float:
    if not unit.models:
        return unit.z
    return sum(model.z for model in unit.models) / len(unit.models)


def get_model_count(unit: BoardUnit) -> int:
    return sum(model.wounds > 0 for model in unit.models)


def model_carries(model: Model, weapon_name: str) -> bool:
    """Whether the model carries the weapon. A multi-profile weapon's profiles are named
    "<weapon> - <profile>", and the model lists the weapon by its base name."""
    return any(
        weapon_name == carried or weapon_name.startswith(f"{carried} - ")
        for carried in model.wargear
    )


def weapon_firing_models(unit: BoardUnit, weapon: dict[str, Any]) -> int | None:
    """How many models attack with the weapon: None when every model carries it.

    A limited weapon (`models_equipped`) is fired by the living models that carry it, so
    losing the carrier loses the weapon (05.04); 0 means it cannot attack. Units with no
    per-model wargear (legacy state) keep the weapon's `models_equipped` count.
    """
    equipped = weapon.get("models_equipped")
    if not isinstance(equipped, int) or isinstance(equipped, bool):
        return None
    if not any(model.wargear for model in unit.models):
        return equipped
    name = str(weapon.get("name", ""))
    return sum(1 for model in unit.models if model.wounds > 0 and model_carries(model, name))


def assign_model_wargear(
    unit: BoardUnit,
    limited_defaults: dict[str, int],
    selections: list[list[str]],
) -> None:
    """Hand the unit's limited weapons to specific models, deterministically.

    A default weapon still carried by k models goes to models 1..k. Each selected copy goes
    to the next model after those (components of one "A + B" selection share a model), and
    copies beyond the last model land on it.
    """
    models = unit.models
    if not models:
        return

    def give(model: Model, name: str) -> None:
        if name not in model.wargear:
            model.wargear.append(name)

    for name, carriers in limited_defaults.items():
        for model in models[:max(0, carriers)]:
            give(model, name)
    cursor = min((carriers for carriers in limited_defaults.values() if carriers > 0), default=0)
    for names in selections:
        model = models[min(cursor, len(models) - 1)]
        for name in names:
            give(model, name)
        cursor += 1


def order_casualties(unit: BoardUnit) -> None:
    """Arrange the models so the ones removed first are last in the list (models
    past the new count are the ones destroyed): survivors, then the casualty order
    reversed, then the already-wounded model, which must take damage first (05.04)."""
    living = [model for model in unit.models if model.wounds > 0]
    dead = [model for model in unit.models if model.wounds <= 0]
    per_model = max(1, unit.wounds_per_model)
    wounded = [model for model in living if model.wounds < per_model]
    priority = {model_id: index for index, model_id in enumerate(unit.casualty_order)}
    healthy = [model for model in living if model.wounds >= per_model]
    kept = [model for model in healthy if model.model_id not in priority]
    chosen = sorted(
        (model for model in healthy if model.model_id in priority),
        key=lambda model: priority[model.model_id],
        reverse=True,
    )
    unit.models = [*kept, *chosen, *wounded, *dead]


def set_model_count(unit: BoardUnit, count: int) -> None:
    count = min(
        max(0, count),
        max(0, unit.max_models),
        math.ceil(max(0, unit.current_wounds) / max(1, unit.wounds_per_model)),
    )
    if unit.casualty_order and count < get_model_count(unit):
        order_casualties(unit)
    center_x, center_y = unit_model_center(unit)
    columns = max(1, math.ceil(math.sqrt(count)))
    offsets = [(index % columns, index // columns) for index in range(count)]
    offset_x = sum(column for column, _ in offsets) / count if count else 0
    offset_y = sum(row for _, row in offsets) / count if count else 0
    spacing = max(1.0, unit.base_size)
    while len(unit.models) < count:
        index = len(unit.models)
        column, row = offsets[index]
        unit.models.append(
            Model(
                model_id=f"{unit.instance_id}:model-{index + 1}",
                x=center_x + (column - offset_x) * spacing,
                y=center_y + (row - offset_y) * spacing,
                wounds=0,
                base_size=unit.base_size,
                z=unit.z,
            )
        )
    remaining_wounds = max(0, unit.current_wounds)
    for index, model in enumerate(unit.models):
        if index >= count:
            model.wounds = 0
        elif remaining_wounds > 0:
            model.wounds = min(max(1, unit.wounds_per_model), remaining_wounds)
            remaining_wounds -= model.wounds
        else:
            model.wounds = max(1, unit.wounds_per_model)


def translate_unit_models(
    unit: BoardUnit,
    dx: float,
    dy: float,
    dz: float = 0.0,
) -> None:
    for model in unit.models:
        model.x += dx
        model.y += dy
        model.z += dz
    unit.x, unit.y = unit_model_center(unit)
    unit.z = unit_model_height(unit)


def model_is_coherent(unit: BoardUnit, model_id: str, x: float, y: float) -> bool:
    model = next((item for item in unit.models if item.model_id == model_id), None)
    if model is None:
        raise ValueError(f"Model '{model_id}' does not belong to unit '{unit.instance_id}'.")
    previous_x, previous_y = model.x, model.y
    model.x, model.y = x, y
    try:
        return check_unit_coherency(unit)[0]
    finally:
        model.x, model.y = previous_x, previous_y


def check_unit_coherency(unit: BoardUnit) -> tuple[bool, str]:
    living_models = [model for model in unit.models if model.wounds > 0]
    keywords = {keyword.casefold() for keyword in unit.keywords}
    if len(living_models) <= 1 or {"vehicle", "monster"} & keywords:
        return True, ""

    for model in living_models:
        for other in living_models:
            if other.model_id == model.model_id:
                continue
            horizontal_distance = math.hypot(model.x - other.x, model.y - other.y)
            vertical_distance = abs(model.z - other.z)
            if horizontal_distance > 9 or vertical_distance > 5:
                return False, "Model is out of coherency (spread too far)"

    for model in living_models:
        has_coherency_partner = any(
            other.model_id != model.model_id
            and math.hypot(model.x - other.x, model.y - other.y) <= 2
            and abs(model.z - other.z) <= 5
            for other in living_models
        )
        if not has_coherency_partner:
            return False, "Model is out of coherency (isolated)"

    return True, ""


def unit_is_coherent(unit: BoardUnit) -> bool:
    return check_unit_coherency(unit)[0]


@dataclass
class Terrain:
    id: str
    x: float
    y: float
    width: float
    depth: float
    blocks_los: bool
    type: str = "ruin"
    height: int = 1
    breachable: bool = True
    floors: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        normalized_floors: list[dict[str, Any]] = []
        for index, floor in enumerate(self.floors):
            if not isinstance(floor, dict):
                raise ValueError(f"Terrain '{self.id}' floor {index} must be an object.")
            z_height = floor.get("z_height", 0.0)
            footprint = floor.get("footprint", {})
            if not isinstance(z_height, (int, float)) or isinstance(z_height, bool):
                raise ValueError(f"Terrain '{self.id}' floor {index} has an invalid z_height.")
            if not math.isfinite(float(z_height)) or z_height < 0:
                raise ValueError(f"Terrain '{self.id}' floor {index} has an invalid z_height.")
            if not isinstance(footprint, dict):
                raise ValueError(f"Terrain '{self.id}' floor {index} footprint must be an object.")
            width = footprint.get("width", self.width)
            depth = footprint.get("depth", footprint.get("length", self.depth))
            x = footprint.get("x", 0.0)
            y = footprint.get("y", 0.0)
            if any(
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(float(value))
                for value in (x, y, width, depth)
            ) or width < 0 or depth < 0:
                raise ValueError(f"Terrain '{self.id}' floor {index} has an invalid footprint.")
            blocks_los = floor.get("blocks_los", True)
            if not isinstance(blocks_los, bool):
                raise ValueError(f"Terrain '{self.id}' floor {index} blocks_los must be a boolean.")
            normalized_floors.append({
                **floor,
                "z_height": float(z_height),
                "footprint": {
                    "x": float(x),
                    "y": float(y),
                    "width": float(width),
                    "depth": float(depth),
                },
                "blocks_los": blocks_los,
            })
        self.floors = normalized_floors

    def floor_contains(self, floor: dict[str, Any], x: float, y: float) -> bool:
        footprint = floor["footprint"]
        left = self.x + footprint["x"]
        top = self.y + footprint["y"]
        return left <= x <= left + footprint["width"] and top <= y <= top + footprint["depth"]


# How far a model's z may be from a surface and still count as standing on it.
FLOOR_STANDING_TOLERANCE = 0.05


def standing_heights(terrain: list[Terrain], x: float, y: float) -> list[float]:
    """Heights a model at (x, y) can stand at: the ground, plus every floor above that point."""
    heights = {0.0}
    for piece in terrain:
        for floor in piece.floors:
            if piece.floor_contains(floor, x, y):
                heights.add(floor["z_height"])
    return sorted(heights)


def floor_under_model(
    terrain: list[Terrain],
    x: float,
    y: float,
    z: float,
) -> tuple[Terrain, dict[str, Any]] | None:
    """Return the terrain floor a model is standing on, or None if it is on the ground or unsupported.

    A model standing on the ground beneath a platform is not on that platform: its z must
    match the floor's z_height.
    """
    for piece in terrain:
        for floor in piece.floors:
            if (
                floor["z_height"] > 0
                and abs(floor["z_height"] - z) <= FLOOR_STANDING_TOLERANCE
                and piece.floor_contains(floor, x, y)
            ):
                return piece, floor
    return None


def ruin_floors(width: float, depth: float) -> list[dict[str, Any]]:
    """A two-level ruin: a walled ground floor and an open second-floor platform over half of it."""
    return [
        {"z_height": 0.0, "footprint": {"x": 0.0, "y": 0.0, "width": width, "depth": depth}, "blocks_los": True},
        {
            "z_height": 3.0,
            "footprint": {"x": 1.0, "y": 1.0, "width": width / 2, "depth": depth / 2},
            "blocks_los": False,
        },
    ]


def model_elevation_is_supported(terrain: list[Terrain], x: float, y: float, z: float) -> bool:
    """A model must stand on the ground or on a floor; it cannot hover between levels."""
    return any(abs(height - z) <= FLOOR_STANDING_TOLERANCE for height in standing_heights(terrain, x, y))


@dataclass
class GameState:
    turn: int = 1
    phase: str = "Deployment"
    active_player: int = 1
    attacker_id: int = 1
    defender_id: int = 2
    player_1_detachment_id: str = "none"
    player_2_detachment_id: str = "none"
    waaagh_active: bool = False
    active_doctrine: str | None = None
    doctrina_imperative: str | None = None
    synaptic_imperative: str | None = None
    active_army_rules: list[ArmyRule] = field(default_factory=list)
    pending_army_rule_choices: list[dict[str, Any]] = field(default_factory=list)
    fate_dice_pool: list[int] = field(default_factory=list)
    fate_dice_player: int | None = None
    fate_die_value: int | None = None
    fate_die_roll_type: str | None = None
    blood_tithe_points: int = 0
    blood_tithe_player: int | None = None
    blood_tithe_charge_bonus: int = 0
    blood_tithe_registered_destructions: list[str] = field(default_factory=list)
    miracle_dice_pool: list[int] = field(default_factory=list)
    miracle_dice_player: int | None = None
    miracle_die_unit_id: str | None = None
    acts_of_faith_used: list[str] = field(default_factory=list)
    pain_tokens: int = 0
    pain_player: int | None = None
    orders_issued: list[str] = field(default_factory=list)
    reanimation_used: bool = False
    teleport_assault_available: bool = False
    player_1_units: list[BoardUnit] = field(default_factory=list)
    player_2_units: list[BoardUnit] = field(default_factory=list)
    player_1_vp: int = 0
    player_2_vp: int = 0
    player_1_primary_vp: int = 0
    player_2_primary_vp: int = 0
    player_1_cp: int = 0
    player_2_cp: int = 0
    deployment_map: str = "Dawn of War"
    primary_mission: str = DEFAULT_PRIMARY_MISSION
    player_2_primary_mission: str = DEFAULT_PRIMARY_MISSION
    mission_mode: str = "Matched Play"
    player_1_force_disposition: str = DEFAULT_PLAYER_1_DISPOSITION
    player_2_force_disposition: str = DEFAULT_PLAYER_2_DISPOSITION
    player_1_zone: dict[str, int] = field(
        default_factory=lambda: get_deployment_zones("Dawn of War")[0]
    )
    player_2_zone: dict[str, int] = field(
        default_factory=lambda: get_deployment_zones("Dawn of War")[1]
    )
    objectives: list[dict[str, float | int]] = field(
        default_factory=lambda: get_objectives_for_map("Dawn of War")
    )
    primary_scored: list[str] = field(default_factory=list)
    player_1_secondaries: list[str] = field(default_factory=list)
    secondary_deck: list[dict[str, Any]] = field(
        default_factory=lambda: [card.copy() for card in SECONDARY_MISSION_DECK]
    )
    secondary_hand: list[dict[str, Any]] = field(default_factory=list)
    player_1_secondary_hand: list[dict[str, Any]] = field(default_factory=list)
    player_2_secondary_hand: list[dict[str, Any]] = field(default_factory=list)
    player_1_secondary_drawn_turn: int = 0
    player_2_secondary_drawn_turn: int = 0
    secondary_discard_pile: list[dict[str, Any]] = field(default_factory=list)
    terrain: list[Terrain] = field(default_factory=list)
    fight_active_player: int = 1
    fight_available_unit_ids: list[str] = field(default_factory=list)
    fight_pile_in_player: int | None = None
    fight_pile_in_unit_ids: list[str] = field(default_factory=list)
    winner: str | None = None
    aura_log: list[dict[str, Any]] = field(default_factory=list)
    cult_ambush_log: list[dict[str, Any]] = field(default_factory=list)
    # Core rules 15.01: every Stratagem used, keyed by phase, for the once-per-phase,
    # one-per-unit-per-phase and once-per-battle restrictions.
    stratagems_used: list[dict[str, Any]] = field(default_factory=list)
    # Units that must take a Battle-shock test in this Command phase (08, 15.04).
    battle_shock_pending_unit_ids: list[str] = field(default_factory=list)
    # Counteroffensive (15.12): the unit that must be selected to fight next.
    counteroffensive_unit_id: str | None = None
    # Team of the unit whose fight was resolved most recently this Fight phase.
    fight_last_unit_team: int | None = None
    # Martial Ka'tah selections (one entry per use): audit trail and per-phase limits.
    katah_log: list[dict[str, Any]] = field(default_factory=list)

    def attached_components(self, unit: BoardUnit) -> list[BoardUnit]:
        """Living component units of the attached unit `unit` belongs to (19.01).
        Leaders whose bodyguard is destroyed remain a single unit (19.01.01)."""
        group_id = attached_group_id(unit)
        return [
            candidate
            for candidate in (*self.player_1_units, *self.player_2_units)
            if candidate.current_wounds > 0
            and (
                candidate.instance_id == group_id
                or (candidate.is_attached_leader and candidate.attached_to == group_id)
            )
        ]

    def get_attached_leaders(self, unit_id: str) -> list[BoardUnit]:
        """The other living leader units in the attached unit represented by `unit_id`."""
        unit = next(
            (candidate for candidate in (*self.player_1_units, *self.player_2_units) if candidate.instance_id == unit_id),
            None,
        )
        if unit is None:
            return []
        return [
            component for component in self.attached_components(unit)
            if component.instance_id != unit_id and component.is_attached_leader
        ]

    def attack_target(self, unit: BoardUnit) -> BoardUnit:
        """An attached unit is one unit (19). Attacks on it are made against its
        bodyguard unit, or its first leader once the bodyguard is destroyed."""
        components = self.attached_components(unit)
        if not components:
            return unit
        bodyguard = next((component for component in components if not component.is_attached_leader), None)
        return bodyguard or components[0]

    def attached_unit_destroyed(self, unit: BoardUnit) -> bool:
        """19.02: destroyed-triggers only fire when the attached unit's last model dies."""
        return not self.attached_components(unit)

    def get_attached_leader(self, bodyguard_id: str) -> BoardUnit | None:
        return next(
            (
                unit
                for unit in (*self.player_1_units, *self.player_2_units)
                if unit.is_attached_leader
                and unit.attached_to == bodyguard_id
                and unit.current_wounds > 0
            ),
            None,
        )

    def gain_cp(self, player: int) -> None:
        if player == 1:
            self.player_1_cp = min(6, self.player_1_cp + 1)
        elif player == 2:
            self.player_2_cp = min(6, self.player_2_cp + 1)
        else:
            raise ValueError("Command Points can only be granted to player 1 or 2.")

    def check_battle_shock(self) -> bool:
        return check_battle_shock(self)

    def trigger_army_rules(self, player_id: int) -> list[dict[str, Any]]:
        choices = [
            choice
            for rule in self.active_army_rules
            if rule.owner_player_id == player_id
            if (choice := rule.trigger_phase_start(self, player_id)) is not None
        ]
        self.pending_army_rule_choices = choices
        ready_martial_katah_units(self, player_id)
        return choices

    def trigger_reanimation(self) -> list[dict[str, str | int]]:
        results: list[dict[str, str | int]] = []
        for unit in [*self.player_1_units, *self.player_2_units]:
            has_reanimation_rule = any(
                "reanimation protocols" in keyword.casefold()
                or "necron" in keyword.casefold()
                for keyword in unit.keywords
            )
            if (
                not has_reanimation_rule
                or get_model_count(unit) <= 0
                or unit.current_wounds >= unit.max_wounds
            ):
                continue

            rolled_wounds = random.randint(1, 3)
            healed = min(rolled_wounds, unit.max_wounds - unit.current_wounds)
            unit.current_wounds += healed
            results.append({
                "unit_id": unit.instance_id,
                "unit_name": unit.name,
                "healed": healed,
                "new_wounds": unit.current_wounds,
            })
        return results


def is_unit_on_board(unit: BoardUnit) -> bool:
    return (
        unit.current_wounds > 0
        and unit.is_deployed
        and not unit.is_embarked
        and not unit.is_in_reserves
    )


def living_models(unit: BoardUnit) -> list[Model]:
    """The unit's models still in play; a unit without model data counts as one model at its centre."""
    models = [model for model in unit.models if model.wounds > 0]
    if models:
        return models
    return [
        Model(
            model_id=f"{unit.instance_id}:footprint",
            x=unit.x,
            y=unit.y,
            wounds=1,
            base_size=unit.base_size,
            z=unit.z,
        )
    ]


def get_closest_model_distance(unit_a: BoardUnit, unit_b: BoardUnit) -> float:
    """Horizontal distance between the two units' closest models.

    Distances are measured between the closest points of the models' bases, so it
    is the gap between model centres less both base radii. Height is ignored.
    """
    return min(
        max(
            0.0,
            math.hypot(model_a.x - model_b.x, model_a.y - model_b.y)
            - (model_a.base_size + model_b.base_size) / 2,
        )
        for model_a in living_models(unit_a)
        for model_b in living_models(unit_b)
    )


ENGAGEMENT_RANGE_INCHES = 2.0


def within_engagement_range(unit_a: BoardUnit, unit_b: BoardUnit) -> bool:
    """The one Engagement Range test used everywhere: fighting, charging, shooting and
    moving. Two units are engaged when their closest models' bases are within 2"."""
    return get_closest_model_distance(unit_a, unit_b) <= ENGAGEMENT_RANGE_INCHES + 1e-9


def get_units_in_range(
    source_unit: BoardUnit,
    all_units: list[BoardUnit],
    range_in_inches: float,
) -> list[BoardUnit]:
    """Return other on-board units whose centres are within range of the source.

    Coordinates are stored in inches, so no pixel conversion is needed here.
    """
    if not is_unit_on_board(source_unit):
        return []
    return [
        unit
        for unit in all_units
        if unit.instance_id != source_unit.instance_id
        and is_unit_on_board(unit)
        and math.hypot(unit.x - source_unit.x, unit.y - source_unit.y) <= range_in_inches
    ]


def _unit_in_faction(unit: BoardUnit, faction_id: str, faction_keyword: str) -> bool:
    return (
        normalize_army_rule_faction(unit.faction_id) == faction_id
        or any(keyword.casefold() == faction_keyword for keyword in unit.keywords)
    )


def is_tyranid_unit(unit: BoardUnit) -> bool:
    return _unit_in_faction(unit, "tyranids", "tyranids")


def is_daemon_unit(unit: BoardUnit) -> bool:
    # Matched by faction because other Chaos armies and Aeldari also field units
    # with the bare DAEMON keyword.
    return _unit_in_faction(unit, "chaos-daemons", "legiones daemonica")


def is_votann_unit(unit: BoardUnit) -> bool:
    return _unit_in_faction(unit, "leagues-of-votann", "leagues of votann")


def is_synapse_unit(unit: BoardUnit) -> bool:
    return any(keyword.casefold() == "synapse" for keyword in unit.keywords)


def get_active_auras(
    game_state: GameState,
    player_id: int,
    phase: str,
) -> list[dict[str, str | int]]:
    """Recalculate one player's aura buffs at the start of Command or Shooting.

    Buffs are stored on each unit, so they last through the opponent's turn until
    this player's next recalculation. Shadow of Chaos healing happens only in the
    Command phase. Returns a log of any healing.
    """
    units = game_state.player_1_units if player_id == 1 else game_state.player_2_units

    synapse_range_ids: set[str] = set()
    for source in units:
        if is_synapse_unit(source) and is_unit_on_board(source):
            synapse_range_ids.add(source.instance_id)
            synapse_range_ids.update(
                unit.instance_id
                for unit in get_units_in_range(source, units, AURA_RANGE_INCHES)
            )

    daemons = [unit for unit in units if is_daemon_unit(unit)]
    events: list[dict[str, str | int]] = []
    for unit in units:
        auras: list[str] = []
        if (
            game_state.synaptic_imperative is not None
            and is_tyranid_unit(unit)
            and unit.instance_id in synapse_range_ids
        ):
            auras.append(f"{SYNAPTIC_AURA_PREFIX}{game_state.synaptic_imperative}")
        in_shadow = is_daemon_unit(unit) and bool(
            get_units_in_range(unit, daemons, AURA_RANGE_INCHES)
        )
        if in_shadow:
            auras.append(SHADOW_OF_CHAOS_AURA)
            if phase == "Command" and unit.current_wounds < unit.max_wounds:
                healed = min(random.randint(1, 3), unit.max_wounds - unit.current_wounds)
                unit.current_wounds += healed
                set_model_count(
                    unit,
                    max(
                        get_model_count(unit),
                    min(
                        max(1, unit.max_models),
                        math.ceil(unit.current_wounds / max(1, unit.wounds_per_model)),
                    ),
                    ),
                )
                events.append({
                    "aura": FACTION_RULES["chaos-daemons"]["name"],
                    "unit_id": unit.instance_id,
                    "unit_name": unit.name,
                    "healed": healed,
                    "new_wounds": unit.current_wounds,
                })
        unit.active_auras = auras
    return events


def award_judgement_token(
    game_state: GameState,
    destroyer_id: str | None,
    destroyed_unit: BoardUnit,
) -> BoardUnit | None:
    """Give the enemy unit that destroyed a Votann unit a Judgement Token, up to the max."""
    if destroyer_id is None or not is_votann_unit(destroyed_unit):
        return None
    destroyer = next(
        (
            unit
            for unit in (*game_state.player_1_units, *game_state.player_2_units)
            if unit.instance_id == destroyer_id
        ),
        None,
    )
    if (
        destroyer is None
        or destroyer.team == destroyed_unit.team
        or not is_unit_on_board(destroyer)
    ):
        return None
    destroyer.judgement_tokens = min(MAX_JUDGEMENT_TOKENS, destroyer.judgement_tokens + 1)
    return destroyer


def is_genestealer_cults_unit(unit: BoardUnit) -> bool:
    return _unit_in_faction(unit, "genestealer-cults", "genestealer cults")


def _place_unit_in_reserves(unit: BoardUnit) -> None:
    # deploy-unit requires is_deployed to be False before a unit can arrive, and
    # scoring and fight activations skip undeployed units.
    unit.is_in_reserves = True
    unit.is_deployed = False
    unit.is_in_melee = False
    unit.active_auras = []
    unit.turn_buffs = []


def attempt_cult_ambush(game_state: GameState, unit: BoardUnit) -> bool:
    """Roll for a destroyed Genestealer Cults unit to return to Reserves at full strength.

    Each unit can only return once per game.
    """
    if not is_genestealer_cults_unit(unit) or unit.has_ambushed:
        return False
    roll = random.randint(1, 6)
    if roll < CULT_AMBUSH_ROLL:
        return False

    unit.has_ambushed = True
    _place_unit_in_reserves(unit)
    unit.current_wounds = unit.max_wounds
    set_model_count(unit, max(1, unit.max_models))
    unit.judgement_tokens = 0
    set_battle_shocked(unit, False)
    unit.has_charged = False
    unit.has_shot = False
    unit.has_fought = False
    unit.has_moved = False
    unit.has_advanced = False
    unit.advance_movement = 0.0
    unit.has_fallen_back = False
    unit.cannot_charge_this_turn = False
    unit.remained_stationary = False
    # It can be destroyed again later, which must count as a new destruction.
    game_state.blood_tithe_registered_destructions = [
        unit_id
        for unit_id in game_state.blood_tithe_registered_destructions
        if unit_id != unit.instance_id
    ]
    game_state.fight_available_unit_ids = [
        unit_id
        for unit_id in game_state.fight_available_unit_ids
        if unit_id != unit.instance_id
    ]
    game_state.cult_ambush_log.append({
        "unit_id": unit.instance_id,
        "unit_name": unit.name,
        "roll": roll,
    })
    return True


def resolve_destruction_triggers(
    game_state: GameState,
    destroyed_unit: BoardUnit,
    destroyer_id: str | None,
) -> None:
    """Apply the army rules that react to a unit being destroyed."""
    award_judgement_token(game_state, destroyer_id, destroyed_unit)
    award_pain_token(game_state, destroyed_unit)
    attempt_cult_ambush(game_state, destroyed_unit)


def award_pain_token(game_state: GameState, enemy_unit: BoardUnit) -> None:
    """Power from Pain: an enemy unit was destroyed or failed a Battle-shock test."""
    if game_state.pain_player is not None and enemy_unit.team != game_state.pain_player:
        game_state.pain_tokens += 1


def spend_pain_tokens(
    game_state: GameState,
    player_id: int,
    unit_id: str,
    buff: str,
) -> int:
    """Empower one of the player's on-board units for the turn. Returns the cost."""
    if game_state.pain_player != player_id:
        raise ValueError("This player has no Pain Tokens.")
    turn_buff, cost = PAIN_TOKEN_BUFFS[buff]
    if game_state.pain_tokens < cost:
        raise ValueError("Not enough Pain Tokens for that Empowerment.")
    units = game_state.player_1_units if player_id == 1 else game_state.player_2_units
    unit = next((candidate for candidate in units if candidate.instance_id == unit_id), None)
    if unit is None or not is_unit_on_board(unit):
        raise ValueError("Only a friendly unit on the battlefield can be Empowered.")
    if turn_buff in unit.turn_buffs:
        raise ValueError(f"{unit.name} already has that Empowerment this turn.")
    game_state.pain_tokens -= cost
    unit.turn_buffs.append(turn_buff)
    return cost


def can_issue_orders(unit: BoardUnit) -> bool:
    # Most Officers have no separate Orders ability in the data, and Drayden's Lance
    # has the ability without the keyword, so either one qualifies.
    return unit.has_orders_ability or any(
        keyword.casefold() == "officer" for keyword in unit.keywords
    )


def issue_order(
    game_state: GameState,
    player_id: int,
    officer_id: str,
    target_id: str,
    order: str,
) -> BoardUnit:
    """Voice of Command: an Officer gives one Order to a friendly unit within 6\"."""
    if not player_has_army_rule(game_state, player_id, "astra-militarum"):
        raise ValueError("Orders can only be issued by an Astra Militarum army.")
    units = game_state.player_1_units if player_id == 1 else game_state.player_2_units
    units_by_id = {unit.instance_id: unit for unit in units}
    officer = units_by_id.get(officer_id)
    if officer is None or not can_issue_orders(officer) or not is_unit_on_board(officer):
        raise ValueError("Orders must come from a friendly Officer on the battlefield.")
    if target_id == officer_id:
        raise ValueError("An Officer cannot issue an Order to itself.")
    if officer_id in game_state.orders_issued:
        raise ValueError(f"{officer.name} has already issued an Order this turn.")
    target = units_by_id.get(target_id)
    if target is None or not is_unit_on_board(target):
        raise ValueError("Orders must target a friendly unit on the battlefield.")
    if target not in get_units_in_range(officer, units, AURA_RANGE_INCHES):
        raise ValueError(f"{target.name} is not within 6 inches of {officer.name}.")
    turn_buff = ORDER_BUFFS[order]
    if turn_buff in target.turn_buffs:
        raise ValueError(f"{target.name} already has that Order this turn.")
    target.turn_buffs.append(turn_buff)
    game_state.orders_issued.append(officer_id)
    return target


def grant_miracle_die(game_state: GameState) -> None:
    """Acts of Faith: called at the start of each battle round."""
    if game_state.miracle_dice_player is not None:
        game_state.miracle_dice_pool.append(random.randint(1, 6))


def spend_miracle_die(
    game_state: GameState,
    player_id: int,
    die_index: int,
    unit_id: str,
) -> int:
    """Remove a Miracle Die from the pool for a unit's Act of Faith and return its value."""
    if game_state.miracle_dice_player != player_id:
        raise ValueError("This player has no Miracle Dice.")
    if not 0 <= die_index < len(game_state.miracle_dice_pool):
        raise ValueError("Miracle Die index is outside the available pool.")
    units = game_state.player_1_units if player_id == 1 else game_state.player_2_units
    if not any(unit.instance_id == unit_id for unit in units):
        raise ValueError("An Act of Faith must be performed by a friendly unit.")
    act_key = f"{game_state.turn}:{game_state.active_player}:{game_state.phase}:{unit_id}"
    if act_key in game_state.acts_of_faith_used:
        raise ValueError("This unit has already performed an Act of Faith this phase.")
    game_state.acts_of_faith_used.append(act_key)
    return game_state.miracle_dice_pool.pop(die_index)


def player_has_army_rule(game_state: GameState, player_id: int, faction_id: str) -> bool:
    return any(
        rule.owner_player_id == player_id and rule.faction_id == faction_id
        for rule in game_state.active_army_rules
    )


def teleport_assault(
    game_state: GameState,
    player_id: int,
    instance_ids: list[str],
) -> list[BoardUnit]:
    """Move up to 3 of a Grey Knights player's on-board units into Reserves."""
    if not player_has_army_rule(game_state, player_id, "grey-knights"):
        raise ValueError("Teleport Assault can only be used by a Grey Knights army.")
    if len(instance_ids) > MAX_TELEPORT_ASSAULT_UNITS:
        raise ValueError(
            f"Teleport Assault can move at most {MAX_TELEPORT_ASSAULT_UNITS} units."
        )
    if len(set(instance_ids)) != len(instance_ids):
        raise ValueError("Teleport Assault cannot select the same unit twice.")

    units_by_id = {
        unit.instance_id: unit
        for unit in (game_state.player_1_units if player_id == 1 else game_state.player_2_units)
    }
    selected: list[BoardUnit] = []
    for instance_id in instance_ids:
        unit = units_by_id.get(instance_id)
        if unit is None:
            raise ValueError(f"Unit '{instance_id}' does not belong to the Grey Knights player.")
        if not is_unit_on_board(unit):
            raise ValueError(f"{unit.name} is not on the battlefield.")
        if unit.embarked_units:
            raise ValueError(f"{unit.name} cannot teleport while units are embarked in it.")
        selected.append(unit)

    for unit in selected:
        _place_unit_in_reserves(unit)
    game_state.teleport_assault_available = False
    return selected


def check_line_of_sight(
    attacker: BoardUnit,
    target: BoardUnit,
    terrain_list: list[Terrain],
) -> bool:
    def base_edge_points(unit: BoardUnit) -> list[tuple[float, float, float]]:
        models = [model for model in unit.models if model.wounds > 0]
        if not models:
            models = [
                Model(
                    model_id=f"{unit.instance_id}:footprint",
                    x=unit.x,
                    y=unit.y,
                    wounds=1,
                    base_size=unit.base_size,
                    z=unit.z,
                )
            ]
        return [
            (
                model.x + math.cos(index * math.tau / 16) * model.base_size / 2,
                model.y + math.sin(index * math.tau / 16) * model.base_size / 2,
                model.z,
            )
            for model in models
            for index in range(16)
        ]

    ignore_dense = any(
        phrase in keyword.casefold()
        for keyword in attacker.keywords
        for phrase in ("ignore dense", "ignores dense", "ignore obscuring")
    )
    blocking_terrain = [
        terrain
        for terrain in terrain_list
        if terrain.blocks_los
        or any(floor["blocks_los"] for floor in terrain.floors)
        or (terrain.type.casefold() == "dense" and not ignore_dense)
    ]
    for terrain in blocking_terrain:
        if terrain.width < 0 or terrain.depth < 0:
            raise ValueError(f"Terrain '{terrain.id}' must have non-negative dimensions.")

    def segment_intersects_box(
        start: tuple[float, float, float],
        end: tuple[float, float, float],
        bounds: tuple[float, float, float, float, float, float],
    ) -> bool:
        lower_bound, upper_bound = 0.0, 1.0
        for origin, destination, minimum, maximum in (
            (start[0], end[0], bounds[0], bounds[1]),
            (start[1], end[1], bounds[2], bounds[3]),
            (start[2], end[2], bounds[4], bounds[5]),
        ):
            direction = destination - origin
            if direction == 0:
                if origin < minimum or origin > maximum:
                    return False
                continue
            entry = (minimum - origin) / direction
            exit = (maximum - origin) / direction
            if entry > exit:
                entry, exit = exit, entry
            lower_bound = max(lower_bound, entry)
            upper_bound = min(upper_bound, exit)
            if lower_bound > upper_bound:
                return False
        return lower_bound <= upper_bound

    def line_blockers(
        start: tuple[float, float, float],
        end: tuple[float, float, float],
    ) -> list[Terrain]:
        blockers: list[Terrain] = []

        for terrain in blocking_terrain:
            if (
                terrain.type == "barricade"
                and terrain.height == 1
                and attacker.y > target.y
            ):
                continue
            inset_x = min(0.5, terrain.width / 2)
            inset_y = min(0.5, terrain.depth / 2)
            terrain_blocks_volume = terrain.blocks_los or (
                terrain.type.casefold() == "dense" and not ignore_dense
            )
            if terrain_blocks_volume and segment_intersects_box(
                start,
                end,
                (
                    terrain.x + inset_x,
                    terrain.x + terrain.width - inset_x,
                    terrain.y + inset_y,
                    terrain.y + terrain.depth - inset_y,
                    0.0,
                    float(terrain.height),
                ),
            ):
                blockers.append(terrain)
                continue

            for floor in terrain.floors:
                if not floor["blocks_los"]:
                    continue
                start_z, end_z = start[2], end[2]
                if start_z == end_z:
                    continue
                fraction = (floor["z_height"] - start_z) / (end_z - start_z)
                if not 0 < fraction < 1:
                    continue
                footprint = floor["footprint"]
                point_x = start[0] + fraction * (end[0] - start[0])
                point_y = start[1] + fraction * (end[1] - start[1])
                left = terrain.x + footprint["x"]
                top = terrain.y + footprint["y"]
                if (
                    left <= point_x <= left + footprint["width"]
                    and top <= point_y <= top + footprint["depth"]
                ):
                    blockers.append(terrain)
                    break

        return blockers

    blocked_terrain: dict[str, Terrain] = {}
    for start in base_edge_points(attacker):
        for end in base_edge_points(target):
            blockers = line_blockers(start, end)
            if not blockers:
                return True
            blocked_terrain.update((terrain.id, terrain) for terrain in blockers)

    terrain_names = ", ".join(
        f"{terrain.id} ({terrain.type})"
        for terrain in blocked_terrain.values()
    )
    print(f"Line of Sight blocked by terrain: {terrain_names}")
    return False


def get_movement_blocking_terrain(
    unit: BoardUnit,
    destination_x: float,
    destination_y: float,
    terrain_list: list[Terrain],
    origin_x: float | None = None,
    origin_y: float | None = None,
) -> Terrain | None:
    unit_keywords = {keyword.upper() for keyword in unit.keywords}
    can_breach = (
        bool(unit_keywords & {"INFANTRY", "BEASTS"})
        and not bool(unit_keywords & {"VEHICLE", "MONSTER"})
    )

    def intersects(
        terrain: Terrain,
        start_x: float,
        start_y: float,
        end_x: float,
        end_y: float,
    ) -> bool:
        lower = 0.0
        upper = 1.0
        for start, delta, minimum, maximum in (
            (
                start_x,
                end_x - start_x,
                terrain.x,
                terrain.x + terrain.width,
            ),
            (
                start_y,
                end_y - start_y,
                terrain.y,
                terrain.y + terrain.depth,
            ),
        ):
            if delta == 0:
                if start < minimum or start > maximum:
                    return False
                continue
            entry = (minimum - start) / delta
            exit = (maximum - start) / delta
            if entry > exit:
                entry, exit = exit, entry
            lower = max(lower, entry)
            upper = min(upper, exit)
            if lower > upper:
                return False
        return True

    def point_segment_distance_squared(
        point_x: float,
        point_y: float,
        start_x: float,
        start_y: float,
        end_x: float,
        end_y: float,
    ) -> float:
        delta_x, delta_y = end_x - start_x, end_y - start_y
        length_squared = delta_x * delta_x + delta_y * delta_y
        projection = 0.0 if length_squared == 0 else max(
            0.0,
            min(
                1.0,
                ((point_x - start_x) * delta_x + (point_y - start_y) * delta_y)
                / length_squared,
            ),
        )
        closest_x = start_x + projection * delta_x
        closest_y = start_y + projection * delta_y
        return (point_x - closest_x) ** 2 + (point_y - closest_y) ** 2

    def point_rect_distance_squared(terrain: Terrain, x: float, y: float) -> float:
        dx = max(terrain.x - x, 0.0, x - (terrain.x + terrain.width))
        dy = max(terrain.y - y, 0.0, y - (terrain.y + terrain.depth))
        return dx * dx + dy * dy

    def footprint_intersects(
        terrain: Terrain,
        start_x: float,
        start_y: float,
        end_x: float,
        end_y: float,
        radius: float,
    ) -> bool:
        if intersects(terrain, start_x, start_y, end_x, end_y):
            return True
        corners = (
            (terrain.x, terrain.y),
            (terrain.x + terrain.width, terrain.y),
            (terrain.x, terrain.y + terrain.depth),
            (terrain.x + terrain.width, terrain.y + terrain.depth),
        )
        distance_squared = min(
            *(
                point_segment_distance_squared(
                    corner_x,
                    corner_y,
                    start_x,
                    start_y,
                    end_x,
                    end_y,
                )
                for corner_x, corner_y in corners
            ),
            point_rect_distance_squared(terrain, start_x, start_y),
            point_rect_distance_squared(terrain, end_x, end_y),
        )
        return distance_squared <= radius * radius

    dx = destination_x - unit.x
    dy = destination_y - unit.y
    models = unit.models or [
        Model(
            model_id=f"{unit.instance_id}:footprint",
            x=unit.x,
            y=unit.y,
            wounds=max(1, unit.current_wounds),
            base_size=unit.base_size,
        )
    ]
    for model in (item for item in models if item.wounds > 0):
        radius = max(0.0, model.base_size / 2)
        start_x = (model.x if origin_x is None else model.x + origin_x - unit.x) + 4
        start_y = (model.y if origin_y is None else model.y + origin_y - unit.y) + 4
        end_x = model.x + dx + 4
        end_y = model.y + dy + 4
        for terrain in terrain_list:
            start_inside = point_rect_distance_squared(
                terrain, start_x, start_y
            ) <= radius * radius
            destination_inside = point_rect_distance_squared(
                terrain, end_x, end_y
            ) <= radius * radius
            if not footprint_intersects(
                terrain, start_x, start_y, end_x, end_y, radius
            ) or (start_inside and not destination_inside):
                continue
            if terrain.breachable and can_breach:
                continue
            return terrain
    return None


def get_model_movement_blocking_terrain(
    model: Model,
    destination_x: float,
    destination_y: float,
    terrain_list: list[Terrain],
    origin_x: float | None = None,
    origin_y: float | None = None,
    unit_keywords: list[str] | None = None,
) -> Terrain | None:
    """Return terrain the model's circular footprint cannot pass through."""
    unit = BoardUnit(
        instance_id=model.model_id,
        name=model.model_id,
        team=0,
        current_wounds=max(1, model.wounds),
        max_wounds=max(1, model.wounds),
        x=model.x,
        y=model.y,
        keywords=unit_keywords or [],
        models=[model],
        base_size=model.base_size,
    )
    return get_movement_blocking_terrain(
        unit,
        destination_x,
        destination_y,
        terrain_list,
        origin_x,
        origin_y,
    )


def terrain_blocks_movement(
    unit: BoardUnit,
    destination_x: float,
    destination_y: float,
    terrain_list: list[Terrain],
    origin_x: float | None = None,
    origin_y: float | None = None,
) -> bool:
    return get_movement_blocking_terrain(
        unit,
        destination_x,
        destination_y,
        terrain_list,
        origin_x,
        origin_y,
    ) is not None


def resolve_charge(
    attacker: BoardUnit,
    target: BoardUnit,
    distance: float,
    fate_die: int | None = None,
    charge_bonus: int = 0,
    dice_rolls: list[int] | None = None,
) -> dict[str, bool | list[int] | int]:
    if distance < 0:
        raise ValueError("Charge distance cannot be negative.")
    if fate_die is not None and (fate_die < 1 or fate_die > 6):
        raise ValueError("Fate Dice must be between 1 and 6.")
    rolls = list(dice_rolls) if dice_rolls is not None else [
        random.randint(1, 6),
        random.randint(1, 6),
    ]
    if len(rolls) != 2 or any(roll < 1 or roll > 6 for roll in rolls):
        raise ValueError("A charge roll must contain two D6 results.")
    if fate_die is not None:
        rolls[0] = fate_die
    total = sum(rolls) + charge_bonus
    return {
        "success": total >= max(0, distance - 2),
        "rolls": rolls,
        "total": total,
    }


def refresh_fight_activations(
    game_state: GameState,
    preferred_player: int | None = None,
) -> None:
    if game_state.fight_pile_in_player is not None:
        game_state.fight_available_unit_ids = []
        game_state.fight_active_player = game_state.fight_pile_in_player
        return
    units = [*game_state.player_1_units, *game_state.player_2_units]
    engaged_units: list[BoardUnit] = []
    for unit in units:
        if unit.current_wounds <= 0 or not unit.is_deployed:
            unit.is_in_melee = False
            continue
        engaged = any(
            enemy.team != unit.team
            and enemy.current_wounds > 0
            and enemy.is_deployed
            and within_engagement_range(unit, enemy)
            for enemy in units
        )
        unit.is_in_melee = engaged
        if engaged and not unit.has_fought:
            engaged_units.append(unit)

    # COUNTEROFFENSIVE (15.12): that unit has Fights First and must fight next.
    counteroffensive = next(
        (unit for unit in engaged_units if unit.instance_id == game_state.counteroffensive_unit_id),
        None,
    )
    if counteroffensive is not None:
        game_state.fight_available_unit_ids = [counteroffensive.instance_id]
        game_state.fight_active_player = counteroffensive.team
        return
    game_state.counteroffensive_unit_id = None

    fights_first_units = [unit for unit in engaged_units if unit.has_charged]
    selectable_units = fights_first_units or engaged_units
    game_state.fight_available_unit_ids = [
        unit.instance_id for unit in selectable_units
    ]

    if not selectable_units:
        game_state.fight_active_player = preferred_player or game_state.active_player
        return
    if preferred_player in (1, 2) and any(
        unit.team == preferred_player for unit in selectable_units
    ):
        game_state.fight_active_player = preferred_player
        return
    game_state.fight_active_player = selectable_units[0].team


def complete_fight_activation(game_state: GameState, unit_id: str) -> None:
    if game_state.phase != "Fight":
        raise ValueError("Fight activations are only available during the Fight phase.")
    if game_state.fight_pile_in_player is not None:
        raise ValueError("Complete both players' Pile-In moves before fighting.")
    if unit_id not in game_state.fight_available_unit_ids:
        raise ValueError("Unit is not eligible to fight right now.")
    units = [*game_state.player_1_units, *game_state.player_2_units]
    unit = next(unit for unit in units if unit.instance_id == unit_id)
    if unit.team != game_state.fight_active_player:
        raise ValueError("Select an eligible unit for the active fight player.")

    unit.has_fought = True
    game_state.fight_last_unit_team = unit.team
    if game_state.counteroffensive_unit_id == unit.instance_id:
        game_state.counteroffensive_unit_id = None
    refresh_fight_activations(game_state, preferred_player=3 - unit.team)


def advance_fight_pile_in(game_state: GameState, finish_player: bool = False) -> None:
    player = game_state.fight_pile_in_player
    if player is None:
        raise ValueError("Pile-In moves are already complete.")
    game_state.fight_available_unit_ids = []
    units_by_id = {
        unit.instance_id: unit
        for unit in (*game_state.player_1_units, *game_state.player_2_units)
    }
    if finish_player:
        game_state.fight_pile_in_unit_ids = [
            unit_id
            for unit_id in game_state.fight_pile_in_unit_ids
            if units_by_id.get(unit_id) is not None
            and units_by_id[unit_id].team != player
        ]
    if any(
        units_by_id.get(unit_id) is not None and units_by_id[unit_id].team == player
        for unit_id in game_state.fight_pile_in_unit_ids
    ):
        return

    next_player = 3 - player
    game_state.fight_pile_in_player = next_player
    game_state.fight_active_player = next_player
    if any(
        units_by_id.get(unit_id) is not None and units_by_id[unit_id].team == next_player
        for unit_id in game_state.fight_pile_in_unit_ids
    ):
        return

    game_state.fight_pile_in_player = None
    game_state.fight_pile_in_unit_ids = []
    refresh_fight_activations(game_state, preferred_player=game_state.active_player)


def check_battle_shock(unit: BoardUnit) -> bool:
    if unit.max_wounds <= 0:
        raise ValueError("A unit must have positive maximum wounds to test Battle-shock.")
    below_half_strength = get_model_count(unit) * 2 < max(1, unit.max_models)
    if unit.current_wounds <= 0 or not below_half_strength:
        set_battle_shocked(unit, False)
        return False

    leadership = max(2, unit.leadership)
    shadow_bonus = 1 if SHADOW_OF_CHAOS_AURA in unit.active_auras else 0
    test_result = random.randint(1, 6) + random.randint(1, 6) + shadow_bonus
    set_battle_shocked(unit, test_result < leadership)
    return unit.is_battle_shocked


# ───────────────────────── Core Stratagems (11e core rules 15) ─────────────────────────

CORE_STRATAGEMS: dict[str, tuple[str, int]] = {
    "command-re-roll": ("Command Re-roll", 1),
    "epic-challenge": ("Epic Challenge", 1),
    "insane-bravery": ("Insane Bravery", 1),
    "explosives": ("Explosives", 1),
    "crushing-impact": ("Crushing Impact", 1),
    "rapid-ingress": ("Rapid Ingress", 1),
    "fire-overwatch": ("Fire Overwatch", 1),
    "smokescreen": ("Smokescreen", 1),
    "heroic-intervention": ("Heroic Intervention", 1),
    "counteroffensive": ("Counteroffensive", 2),
}
ONCE_PER_BATTLE_STRATAGEMS = frozenset({"insane-bravery"})
EPIC_CHALLENGE_BUFF = "epic-challenge"
HEROIC_INTERVENTION_MODES = {"leap-to-defend": 0, "into-the-fray": 1}   # extra CP


def stratagem_phase_key(turn: int, active_player: int, phase: str) -> tuple[int, int, str]:
    # "Overwatch" is the engine's end-of-Movement-phase step.
    return int(turn), int(active_player), "Movement" if phase == "Overwatch" else str(phase)


def record_stratagem_use(
    log: list[dict[str, Any]],
    *,
    player: int,
    stratagem_id: str,
    turn: int,
    active_player: int,
    phase: str,
    cp_available: int,
    unit_id: str | None = None,
    unit_name: str = "",
    unit_battle_shocked: bool = False,
    extra_cost: int = 0,
) -> int:
    """Check core rules 15.01 for one Stratagem use and record it. Returns the CP cost.

    - Each player cannot use the same Stratagem more than once in the same phase.
    - Each player cannot target the same unit with more than one Stratagem in a phase.
    - A battle-shocked unit cannot be targeted by its controlling player's Stratagems.
    - Once-per-battle Stratagems (Insane Bravery) can only be used once per battle.
    """
    name, base_cost = CORE_STRATAGEMS[stratagem_id]
    cost = base_cost + extra_cost
    key = stratagem_phase_key(turn, active_player, phase)
    for entry in log:
        if int(entry.get("player", 0)) != player:
            continue
        if stratagem_id in ONCE_PER_BATTLE_STRATAGEMS and entry.get("stratagem_id") == stratagem_id:
            raise ValueError(f"{name} can only be used once per battle.")
        same_phase = stratagem_phase_key(
            entry.get("turn", 0), entry.get("active_player", 0), entry.get("phase", "")
        ) == key
        if not same_phase:
            continue
        if entry.get("stratagem_id") == stratagem_id:
            raise ValueError(f"{name} has already been used this phase.")
        if unit_id is not None and entry.get("unit_id") == unit_id:
            raise ValueError(f"{unit_name or 'That unit'} has already been targeted by a Stratagem this phase.")
    if unit_battle_shocked:
        raise ValueError("Battle-shocked units cannot be targeted by Stratagems.")
    if cp_available < cost:
        raise ValueError(f"{name} costs {cost} CP.")
    log.append({
        "player": player,
        "stratagem_id": stratagem_id,
        "name": name,
        "cost": cost,
        "unit_id": unit_id,
        "turn": key[0],
        "active_player": key[1],
        "phase": key[2],
    })
    return cost


def use_stratagem(
    game_state: GameState,
    player: int,
    stratagem_id: str,
    unit: BoardUnit | None = None,
    extra_cost: int = 0,
) -> int:
    """Validate, record and pay for a Stratagem on a GameState (15.01)."""
    cost = record_stratagem_use(
        game_state.stratagems_used,
        player=player,
        stratagem_id=stratagem_id,
        turn=game_state.turn,
        active_player=game_state.active_player,
        phase=game_state.phase,
        cp_available=game_state.player_1_cp if player == 1 else game_state.player_2_cp,
        unit_id=unit.instance_id if unit is not None else None,
        unit_name=unit.name if unit is not None else "",
        unit_battle_shocked=unit.is_battle_shocked if unit is not None else False,
        extra_cost=extra_cost,
    )
    if player == 1:
        game_state.player_1_cp -= cost
    else:
        game_state.player_2_cp -= cost
    return cost


def stratagem_active_on(game_state: GameState, stratagem_id: str, unit_id: str) -> bool:
    """True if the Stratagem targeted this unit in the current phase."""
    key = stratagem_phase_key(game_state.turn, game_state.active_player, game_state.phase)
    return any(
        entry.get("stratagem_id") == stratagem_id
        and entry.get("unit_id") == unit_id
        and stratagem_phase_key(entry.get("turn", 0), entry.get("active_player", 0), entry.get("phase", "")) == key
        for entry in game_state.stratagems_used
    )


def stratagem_used_this_phase(game_state: GameState, stratagem_id: str) -> bool:
    key = stratagem_phase_key(game_state.turn, game_state.active_player, game_state.phase)
    return any(
        entry.get("stratagem_id") == stratagem_id
        and stratagem_phase_key(entry.get("turn", 0), entry.get("active_player", 0), entry.get("phase", "")) == key
        for entry in game_state.stratagems_used
    )


def unit_has_keyword(unit: BoardUnit, *keywords: str) -> bool:
    wanted = {keyword.casefold() for keyword in keywords}
    return any(str(keyword).strip().casefold() in wanted for keyword in unit.keywords)


def _all_units(game_state: GameState) -> list[BoardUnit]:
    return [*game_state.player_1_units, *game_state.player_2_units]


def _on_battlefield(unit: BoardUnit) -> bool:
    return (
        unit.current_wounds > 0
        and unit.is_deployed
        and not unit.is_in_reserves
        and not unit.is_embarked
    )


def unit_is_engaged(game_state: GameState, unit: BoardUnit) -> bool:
    return any(
        other.team != unit.team and _on_battlefield(other) and within_engagement_range(unit, other)
        for other in _all_units(game_state)
    )


def needs_battle_shock_test(unit: BoardUnit) -> bool:
    """Below Half-strength units on the battlefield take a Battle-shock test (08.03)."""
    if unit.current_wounds <= 0 or unit.max_wounds <= 0:
        return False
    return get_model_count(unit) * 2 < max(1, unit.max_models)


def queue_battle_shock_tests(game_state: GameState, player: int) -> None:
    """Start of a Command phase: battle-shock from the last turn ends, and every
    Below Half-strength unit waits for its test so Insane Bravery can be used first."""
    units = game_state.player_1_units if player == 1 else game_state.player_2_units
    game_state.battle_shock_pending_unit_ids = []
    for unit in units:
        set_battle_shocked(unit, False)
        if needs_battle_shock_test(unit):
            game_state.battle_shock_pending_unit_ids.append(unit.instance_id)


def resolve_battle_shock_tests(
    game_state: GameState,
    insane_bravery_unit_id: str | None = None,
) -> list[dict[str, Any]]:
    """Battle-shock step (08.03) with optional INSANE BRAVERY (15.04): that unit's
    roll is automatically successful. Returns one result per tested unit."""
    pending = list(game_state.battle_shock_pending_unit_ids)
    if insane_bravery_unit_id is not None and insane_bravery_unit_id not in pending:
        raise ValueError("Insane Bravery can only target a unit that is about to take a Battle-shock test.")
    units = {unit.instance_id: unit for unit in _all_units(game_state)}
    results: list[dict[str, Any]] = []
    if insane_bravery_unit_id is not None:
        brave = units[insane_bravery_unit_id]
        use_stratagem(game_state, brave.team, "insane-bravery", brave)
    for unit_id in pending:
        unit = units.get(unit_id)
        if unit is None:
            continue
        if unit_id == insane_bravery_unit_id:
            set_battle_shocked(unit, False)
            results.append({"unit_id": unit_id, "name": unit.name, "battle_shocked": False, "insane_bravery": True})
            continue
        shocked = check_battle_shock(unit)
        if shocked:
            award_pain_token(game_state, unit)
        results.append({"unit_id": unit_id, "name": unit.name, "battle_shocked": shocked, "insane_bravery": False})
    game_state.battle_shock_pending_unit_ids = []
    return results


KATAH_NAMES = ("Conservai", "Calistus", "Salvus", "Dacatarai", "Kaptaris", "Rendax")

# Every detachment tagged "Unique: Shield Host" states one Favoured Ka'tah; a unit selecting that ka'tah
# gets the detachment's additional effect (Wahapedia wh40k11ed, Adeptus Custodes detachment rules).
FAVOURED_KATAH = {
    "aquilan-shield": "Salvus",          # ranged attacks +6" R
    "dread-host": "Dacatarai",           # enemy units engaged with the unit: -2" pile-in / consolidation
    "emperors-chosen": "Rendax",         # mortal wounds on one engaged MONSTER / VEHICLE
    "emissaries-imperatus": "Conservai", # advance / fall-back no longer stops the unit starting an action
    "shadowkeepers": "Kaptaris",         # one engaged enemy unit makes a battle-shock roll at -1
    "solar-watch": "Calistus",           # +2" M
}

# What the engine does with each ka'tah. "applied" effects change dice, movement or ranges; "tracked"
# ones are recorded but have no engine hook because the engine does not model that mechanic.
KATAH_ENGINE_EFFECT = {
    "Conservai": "tracked: the engine does not model actions (08 / 15 'start an action')",
    "Calistus": "tracked: the engine does not stop units moving through models, so there is nothing to lift",
    "Salvus": "applied: ignores negative modifiers to ranged BS / hit / wound rolls",
    "Dacatarai": "applied: re-roll melee hit rolls of 1 against non-MONSTER / VEHICLE units",
    "Kaptaris": "applied: melee attacks against the unit have -1 to hit",
    "Rendax": "applied: melee attacks have [Lethal Hits] against MONSTER / VEHICLE units",
}
KATAH_ENGINE_EFFECT_FAVOURED = {
    "Conservai": "tracked: the engine does not model actions",
    "Calistus": "applied: +2\" M",
    "Salvus": "applied: ranged attacks +6\" R",
    "Dacatarai": "applied: -2\" to pile-in / consolidation of engaged enemy units",
    "Kaptaris": "applied: battle-shock roll at -1 on one engaged enemy unit",
    "Rendax": "applied: mortal wounds on one engaged MONSTER / VEHICLE unit",
}


def has_martial_katah(unit: BoardUnit) -> bool:
    """ADEPTUS CUSTODES units carry Martial Ka'tah; ANATHEMA PSYKANA units do not."""
    return _unit_in_faction(unit, "adeptus-custodes", "adeptus custodes") and not any(
        str(keyword).strip().casefold() == "anathema psykana" for keyword in unit.keywords
    )


def ready_martial_katah_units(game_state: GameState, player_id: int) -> list[str]:
    """Start of the player's Command phase: friendly units with Martial Ka'tah are readied. A unit that
    never used its ka'tah stays readied (there is no limit on how long a unit can stay readied)."""
    units = game_state.player_1_units if player_id == 1 else game_state.player_2_units
    readied = []
    for unit in units:
        if unit.current_wounds > 0 and has_martial_katah(unit):
            unit.katah_readied = True
            readied.append(unit.instance_id)
    return readied


def clear_katah_effects(game_state: GameState) -> None:
    """Ka'tah effects last at most until the end of the turn; readiness carries on."""
    for unit in _all_units(game_state):
        unit.katah_active = None


def _detachment_key(detachment_id: str | None) -> str:
    return str(detachment_id or "").strip().casefold()


def is_favoured_katah(katah: str | None, detachment_id: str | None) -> bool:
    return bool(katah) and FAVOURED_KATAH.get(_detachment_key(detachment_id)) == katah


def katah_move_bonus(katah: str | None, detachment_id: str | None) -> float:
    """Solar Watch + Calistus: the unit has +2\" M."""
    return 2.0 if katah == "Calistus" and is_favoured_katah(katah, detachment_id) else 0.0


def katah_range_bonus(katah: str | None, detachment_id: str | None) -> float:
    """Aquilan Shield + Salvus: the unit's ranged attacks have +6\" R."""
    return 6.0 if katah == "Salvus" and is_favoured_katah(katah, detachment_id) else 0.0


def katah_pile_in_penalty(katah: str | None, detachment_id: str | None) -> float:
    """Dread Host + Dacatarai: -2\" to the pile-in / consolidation of enemy units engaged with the unit."""
    return 2.0 if katah == "Dacatarai" and is_favoured_katah(katah, detachment_id) else 0.0


def _player_detachment_id(game_state: GameState, team: int) -> str:
    return game_state.player_1_detachment_id if team == 1 else game_state.player_2_detachment_id


def _check_katah_timing(game_state: GameState, unit: BoardUnit, katah: str, components: list[BoardUnit]) -> None:
    own_turn = unit.team == game_state.active_player
    phase = game_state.phase
    if katah == "Conservai":
        if phase != "Command" or not own_turn:
            raise ValueError("Conservai is used in your Command phase.")
    elif katah == "Calistus":
        if phase != "Movement" or not own_turn:
            raise ValueError("Calistus is used in your Movement phase, when the unit is selected to move.")
        if any(part.has_moved for part in components):
            raise ValueError("Calistus must be selected before the unit moves.")
    elif katah == "Salvus":
        if phase != "Shooting" or not own_turn:
            raise ValueError("Salvus is used in your Shooting phase, when the unit is selected to shoot.")
        if any(part.has_shot for part in components):
            raise ValueError("Salvus must be selected before the unit shoots.")
    elif katah in ("Dacatarai", "Kaptaris"):
        if phase != "Fight" or any(other.has_fought for other in _all_units(game_state)):
            raise ValueError(f"{katah} is used at the start of the Fight phase, before any unit has fought.")
    elif katah == "Rendax":
        if (
            phase != "Fight"
            or game_state.fight_pile_in_player is not None
            or unit.team != game_state.fight_active_player
            or not any(part.instance_id in game_state.fight_available_unit_ids for part in components)
            or any(part.has_fought for part in components)
        ):
            raise ValueError("Rendax is used in the Fight phase, when the unit is selected to fight.")


def _katah_targets(game_state: GameState, target: BoardUnit) -> list[BoardUnit]:
    return game_state.attached_components(target) or [target]


def use_katah(
    game_state: GameState,
    unit: BoardUnit,
    katah: str,
    target: BoardUnit | None = None,
) -> dict[str, Any]:
    """Martial Ka'tah (11e): a readied unit selects one ka'tah ability and is no longer readied.

    `target` is the enemy unit picked for a Favoured Ka'tah effect that needs one (Emperor's Chosen +
    Rendax, Shadowkeepers + Kaptaris). Every check runs before anything changes, so a rejected selection
    leaves the unit readied. An attached unit (19) selects once for all of its components."""
    if katah not in KATAH_NAMES:
        raise ValueError(f"Unknown ka'tah '{katah}'. Choose one of: {', '.join(KATAH_NAMES)}.")
    components = game_state.attached_components(unit) or [unit]
    if not any(has_martial_katah(part) for part in components):
        raise ValueError(f"{unit.name} does not have the Martial Ka'tah ability.")
    if not any(part.katah_readied for part in components):
        raise ValueError(f"{unit.name} is not readied, so it cannot select a ka'tah.")
    _check_katah_timing(game_state, unit, katah, components)

    detachment_id = _player_detachment_id(game_state, unit.team)
    favoured = is_favoured_katah(katah, detachment_id)
    effect_type = {"Rendax": "mortal-wounds", "Kaptaris": "battle-shock"}.get(katah) if favoured else None
    target_parts: list[BoardUnit] = []
    if target is not None:
        if effect_type is None:
            raise ValueError(f"{katah} has no targeted effect for your detachment.")
        target_parts = _katah_targets(game_state, target)
        if (
            target.team == unit.team
            or not _on_battlefield(target)
            or not any(within_engagement_range(part, enemy) for part in components for enemy in target_parts)
        ):
            raise ValueError("Select an enemy unit that is engaged with your unit.")
        if katah == "Rendax" and not any(unit_has_keyword(enemy, "MONSTER", "VEHICLE") for enemy in target_parts):
            raise ValueError("Select an enemy MONSTER / VEHICLE unit engaged with your unit.")
        if katah == "Kaptaris":
            key = stratagem_phase_key(game_state.turn, game_state.active_player, game_state.phase)
            group_ids = {enemy.instance_id for enemy in target_parts}
            if any(
                entry.get("effect") == "battle-shock"
                and entry.get("target_id") in group_ids
                and stratagem_phase_key(entry.get("turn", 0), entry.get("active_player", 0), entry.get("phase", "")) == key
                for entry in game_state.katah_log
            ):
                raise ValueError("You cannot select the same enemy unit for this effect more than once per phase.")

    for part in components:
        part.katah_readied = False
        part.katah_active = katah
    effect: dict[str, Any] | None = None
    if target is not None and katah == "Rendax":
        roll = random.randint(1, 6)
        mortal_wounds = 1 if roll <= 2 else (random.randint(1, 3) if roll <= 5 else 3)
        defender = game_state.attack_target(target)
        result = inflict_mortal_wounds(defender, mortal_wounds, game_state.get_attached_leaders(defender.instance_id))
        if game_state.attached_unit_destroyed(defender):
            resolve_destruction_triggers(game_state, defender, unit.instance_id)
        effect = {
            "type": "mortal-wounds", "target_id": defender.instance_id, "roll": roll,
            "mortal_wounds": mortal_wounds, "damage": result["damage"], "damage_by_unit": result["damage_by_unit"],
        }
    elif target is not None and katah == "Kaptaris":
        defender = game_state.attack_target(target)
        rolls = [random.randint(1, 6), random.randint(1, 6)]
        total = sum(rolls) - 1
        shocked = total < max(2, defender.leadership)
        if shocked:
            for enemy in target_parts:
                set_battle_shocked(enemy, True)
            award_pain_token(game_state, defender)
        effect = {
            "type": "battle-shock", "target_id": defender.instance_id, "rolls": rolls, "modifier": -1,
            "total": total, "leadership": defender.leadership, "battle_shocked": shocked,
        }
    game_state.katah_log.append({
        "turn": game_state.turn,
        "active_player": game_state.active_player,
        "phase": game_state.phase,
        "player": unit.team,
        "unit_id": unit.instance_id,
        "unit_name": unit.name,
        "katah": katah,
        "favoured": favoured,
        "effect": effect["type"] if effect else None,
        "target_id": effect["target_id"] if effect else None,
    })
    return {
        "unit_id": unit.instance_id,
        "unit_name": unit.name,
        "katah": katah,
        "favoured": favoured,
        "favoured_effect": effect,
        "engine_effect": (KATAH_ENGINE_EFFECT_FAVOURED if favoured else KATAH_ENGINE_EFFECT)[katah],
    }


def use_smokescreen(game_state: GameState, unit: BoardUnit) -> None:
    """SMOKESCREEN (15.10): start of the opponent's Shooting phase, one SMOKE unit."""
    if game_state.phase != "Shooting" or unit.team == game_state.active_player:
        raise ValueError("Smokescreen is used at the start of your opponent's Shooting phase.")
    if any(other.has_shot for other in _all_units(game_state) if other.team == game_state.active_player):
        raise ValueError("Smokescreen must be used at the start of the Shooting phase, before any unit shoots.")
    if not unit_has_keyword(unit, "SMOKE"):
        raise ValueError("Smokescreen can only target a SMOKE unit.")
    if not _on_battlefield(unit):
        raise ValueError("Smokescreen can only target a unit on the battlefield.")
    use_stratagem(game_state, unit.team, "smokescreen", unit)


def has_smokescreen(game_state: GameState, unit_id: str) -> bool:
    return game_state.phase == "Shooting" and stratagem_active_on(game_state, "smokescreen", unit_id)


def use_explosives(game_state: GameState, attacker: BoardUnit, target: BoardUnit) -> dict[str, Any]:
    """EXPLOSIVES (15.05; the Grenade stratagem is the same stratagem)."""
    if game_state.phase != "Shooting" or attacker.team != game_state.active_player:
        raise ValueError("Explosives can only be used in your Shooting phase.")
    if not unit_has_keyword(attacker, "EXPLOSIVES", "GRENADES"):
        raise ValueError("Explosives can only target an EXPLOSIVES or GRENADES unit.")
    if not _on_battlefield(attacker) or not _on_battlefield(target) or target.team == attacker.team:
        raise ValueError("Choose one of your units on the battlefield and an enemy unit.")
    if attacker.has_shot:
        raise ValueError("That unit is not eligible to shoot (it has already shot).")
    if attacker.has_advanced:
        raise ValueError("Explosives cannot be used by a unit that made an Advance move this turn.")
    if unit_is_engaged(game_state, attacker):
        raise ValueError("Explosives must be used by an unengaged unit.")
    if unit_is_engaged(game_state, target):
        raise ValueError("Explosives must target an unengaged enemy unit.")
    if get_closest_model_distance(attacker, target) > 8:
        raise ValueError("The target unit is not within 8\" of the throwing model.")
    if not check_line_of_sight(attacker, target, game_state.terrain):
        raise ValueError("The target unit is not visible to the throwing model.")
    use_stratagem(game_state, attacker.team, "explosives", attacker)
    target = game_state.attack_target(target)
    leaders = game_state.get_attached_leaders(target.instance_id)
    result = resolve_grenade_stratagem(attacker, target, characters=leaders)
    attacker.has_shot = True
    if game_state.attached_unit_destroyed(target):
        resolve_destruction_triggers(game_state, target, attacker.instance_id)
    return result


def use_crushing_impact(
    game_state: GameState,
    unit: BoardUnit,
    target: BoardUnit,
) -> dict[str, Any]:
    """CRUSHING IMPACT (15.06; the Tank Shock stratagem is the same stratagem)."""
    if game_state.phase != "Charge" or unit.team != game_state.active_player:
        raise ValueError("Crushing Impact is used in your Charge phase.")
    if not unit_has_keyword(unit, "MONSTER", "VEHICLE"):
        raise ValueError("Crushing Impact can only target a MONSTER or VEHICLE unit.")
    if not unit.has_charged:
        raise ValueError("Crushing Impact is used just after the unit ends a charge move.")
    if target.team == unit.team or not _on_battlefield(target) or not within_engagement_range(unit, target):
        raise ValueError("Select an enemy unit engaged with your unit.")
    use_stratagem(game_state, unit.team, "crushing-impact", unit)
    rolls = [random.randint(1, 6) for _ in range(max(1, unit.toughness))]
    self_mortals = min(6, sum(roll == 1 for roll in rolls))
    enemy_mortals = min(6, sum(roll >= 5 for roll in rolls))
    target = game_state.attack_target(target)
    target_leaders = game_state.get_attached_leaders(target.instance_id)
    own_leaders = game_state.get_attached_leaders(unit.instance_id)
    enemy_result = inflict_mortal_wounds(target, enemy_mortals, target_leaders)
    self_result = inflict_mortal_wounds(unit, self_mortals, own_leaders)
    # 19.02: destroyed-triggers fire once the attached unit's last model dies.
    if game_state.attached_unit_destroyed(target):
        resolve_destruction_triggers(game_state, target, unit.instance_id)
    if game_state.attached_unit_destroyed(unit):
        resolve_destruction_triggers(game_state, unit, target.instance_id)
    return {
        "rolls": rolls,
        "enemy_mortal_wounds": enemy_mortals,
        "enemy_damage": enemy_result["damage"],
        "self_mortal_wounds": self_mortals,
        "self_damage": self_result["damage"],
        "enemy_damage_by_unit": enemy_result["damage_by_unit"],
        "self_damage_by_unit": self_result["damage_by_unit"],
        "target_current_wounds": target.current_wounds,
        "unit_current_wounds": unit.current_wounds,
    }


def use_epic_challenge(game_state: GameState, unit: BoardUnit) -> None:
    """EPIC CHALLENGE (15.03): just after a CHARACTER unit is selected to fight, one
    CHARACTER model's melee weapons gain [PRECISION] until the end of the phase."""
    if game_state.phase != "Fight":
        raise ValueError("Epic Challenge is used in the Fight phase.")
    if not unit_has_keyword(unit, "CHARACTER"):
        raise ValueError("Epic Challenge can only target a CHARACTER unit.")
    if unit.instance_id not in game_state.fight_available_unit_ids or unit.team != game_state.fight_active_player:
        raise ValueError("Epic Challenge is used just after the CHARACTER unit is selected to fight.")
    use_stratagem(game_state, unit.team, "epic-challenge", unit)
    if EPIC_CHALLENGE_BUFF not in unit.turn_buffs:
        unit.turn_buffs.append(EPIC_CHALLENGE_BUFF)


def use_counteroffensive(game_state: GameState, unit: BoardUnit) -> None:
    """COUNTEROFFENSIVE (15.12): Fight step of the opponent's Fight phase, just after an
    enemy unit resolved its attacks: the unit gains Fights First and fights next."""
    if game_state.phase != "Fight" or unit.team == game_state.active_player:
        raise ValueError("Counteroffensive is used in your opponent's Fight phase.")
    if game_state.fight_pile_in_player is not None:
        raise ValueError("Counteroffensive is used in the Fight step, after Pile-In moves.")
    if game_state.fight_last_unit_team != 3 - unit.team:
        raise ValueError("Counteroffensive is used just after an enemy unit has resolved its attacks.")
    if unit.has_fought or not _on_battlefield(unit) or not (unit_is_engaged(game_state, unit) or unit.has_charged):
        raise ValueError("Counteroffensive must target a unit that is eligible to fight.")
    use_stratagem(game_state, unit.team, "counteroffensive", unit)
    game_state.counteroffensive_unit_id = unit.instance_id
    refresh_fight_activations(game_state, preferred_player=unit.team)


def heroic_intervention_candidates(game_state: GameState, player: int) -> list[BoardUnit]:
    """Units that may be targeted by HEROIC INTERVENTION (15.11)."""
    units = game_state.player_1_units if player == 1 else game_state.player_2_units
    enemies = [unit for unit in _all_units(game_state) if unit.team != player and _on_battlefield(unit)]
    return [
        unit
        for unit in units
        if _on_battlefield(unit)
        and not unit.is_battle_shocked
        and not unit_is_engaged(game_state, unit)
        and (not unit_has_keyword(unit, "VEHICLE") or unit_has_keyword(unit, "CHARACTER", "WALKER"))
        and any(get_closest_model_distance(unit, enemy) <= 12 for enemy in enemies)
    ]


def use_heroic_intervention(
    game_state: GameState,
    unit: BoardUnit,
    target: BoardUnit,
    mode: str,
    dice_rolls: list[int] | None = None,
) -> dict[str, Any]:
    """HEROIC INTERVENTION (15.11): end of the opponent's Charge phase, the unit
    resolves a charge in one of two modes (Into the Fray costs +1CP)."""
    if mode not in HEROIC_INTERVENTION_MODES:
        raise ValueError("Choose Leap to Defend or Into the Fray.")
    if game_state.phase != "Charge" or unit.team == game_state.active_player:
        raise ValueError("Heroic Intervention is used at the end of your opponent's Charge phase.")
    if unit not in heroic_intervention_candidates(game_state, unit.team):
        raise ValueError(
            "Heroic Intervention needs an unengaged unit within 12\" of an enemy unit "
            "(VEHICLE units only if they are CHARACTER or WALKER units)."
        )
    if target.team == unit.team or not _on_battlefield(target):
        raise ValueError("Select an enemy unit as the charge target.")
    if mode == "leap-to-defend" and not target.has_charged:
        raise ValueError("Leap to Defend can only target an enemy unit that made a charge move this phase.")
    distance = get_closest_model_distance(unit, target)
    if mode == "into-the-fray" and distance > 6:
        raise ValueError("Into the Fray can only target an enemy unit within 6\".")
    use_stratagem(game_state, unit.team, "heroic-intervention", unit, HEROIC_INTERVENTION_MODES[mode])
    rolls = list(dice_rolls) if dice_rolls else [random.randint(1, 6), random.randint(1, 6)]
    total = sum(rolls)
    if mode == "into-the-fray":
        total = min(total, 6)
    success = total >= max(0, distance - ENGAGEMENT_RANGE_INCHES)
    if success:
        dx, dy = unit.x - target.x, unit.y - target.y
        separation = math.hypot(dx, dy) or 1
        translate_unit_models(
            unit,
            target.x + dx / separation * ENGAGEMENT_RANGE_INCHES - unit.x,
            target.y + dy / separation * ENGAGEMENT_RANGE_INCHES - unit.y,
        )
        unit.has_charged = True
        unit.is_in_melee = True
        target.is_in_melee = True
    return {"mode": mode, "rolls": rolls, "total": total, "success": success}


INGRESS_SETUP_DISTANCE_PX = 60          # 6" from a battlefield edge (20.04)
INGRESS_ENEMY_DISTANCE_PX = 80          # more than 8" from every enemy unit (20.04)
BATTLEFIELD_WIDTH_PX = 900
BATTLEFIELD_HEIGHT_PX = 660


def use_rapid_ingress(game_state: GameState, unit: BoardUnit, x: float, y: float) -> None:
    """RAPID INGRESS (15.07): end of the opponent's Movement phase, a unit in strategic
    reserves makes an ingress move (20.04). Not in the first battle round."""
    if game_state.phase not in ("Movement", "Overwatch") or unit.team == game_state.active_player:
        raise ValueError("Rapid Ingress is used at the end of your opponent's Movement phase.")
    if game_state.turn < 2:
        raise ValueError("Rapid Ingress cannot be used during the first battle round.")
    if not unit.is_in_reserves or unit.is_deployed or unit.current_wounds <= 0:
        raise ValueError("Rapid Ingress can only target a unit in strategic reserves.")
    if unit_has_keyword(unit, "AIRCRAFT"):
        raise ValueError("Rapid Ingress cannot target AIRCRAFT units.")
    # Same placement convention as reserve arrival: (x, y) in inches, unit centre at +4".
    center_x, center_y = x * 10 + 40, y * 10 + 40
    if not (0 <= center_x <= BATTLEFIELD_WIDTH_PX and 0 <= center_y <= BATTLEFIELD_HEIGHT_PX):
        raise ValueError("The unit must be set up on the battlefield.")
    edge_distance = min(center_x, BATTLEFIELD_WIDTH_PX - center_x, center_y, BATTLEFIELD_HEIGHT_PX - center_y)
    if edge_distance > INGRESS_SETUP_DISTANCE_PX:
        raise ValueError("An ingress move sets the unit up within 6\" of a battlefield edge.")
    for enemy in _all_units(game_state):
        if enemy.team == unit.team or not _on_battlefield(enemy):
            continue
        if math.hypot(center_x - (enemy.x * 10 + 40), center_y - (enemy.y * 10 + 40)) <= INGRESS_ENEMY_DISTANCE_PX:
            raise ValueError("An ingress move sets the unit up more than 8\" from all enemy units.")
    if game_state.turn < 3:
        zones = get_deployment_zones(game_state.deployment_map)
        enemy_zone = zones[0] if unit.team == 2 else zones[1]
        if (
            enemy_zone["x"] <= center_x <= enemy_zone["x"] + enemy_zone["width"]
            and enemy_zone["y"] <= center_y <= enemy_zone["y"] + enemy_zone["height"]
        ):
            raise ValueError("Before the third battle round, an ingress move cannot set up in your opponent's deployment zone.")
    use_stratagem(game_state, unit.team, "rapid-ingress", unit)
    translate_unit_models(unit, x - unit.x, y - unit.y)
    unit.is_deployed = True
    unit.is_in_reserves = False


def calculate_primary_score(game_state: GameState, active_player: int) -> int:
    if active_player not in (1, 2):
        raise ValueError("Primary scoring requires active player 1 or 2.")

    scoring_key = f"{game_state.turn}:{active_player}"
    if scoring_key in game_state.primary_scored:
        return 0

    units = [*game_state.player_1_units, *game_state.player_2_units]
    controlled_objectives = 0
    updated_objectives: list[dict[str, float | int]] = []
    for objective in game_state.objectives:
        oc_by_player = [0, 0, 0]
        for unit in units:
            if unit.current_wounds <= 0 or not unit.is_deployed or unit.is_battle_shocked:
                continue
            unit_center_x = unit.x * 10 + 40
            unit_center_y = unit.y * 10 + 40
            objective_x = objective["x"] * 10
            objective_y = objective["y"] * 10
            distance_pixels = (
                (unit_center_x - objective_x) ** 2
                + (unit_center_y - objective_y) ** 2
            ) ** 0.5
            if distance_pixels <= 30:
                oc_by_player[unit.team] += unit.objective_control * get_model_count(unit)

        controller = (
            1 if oc_by_player[1] > oc_by_player[2]
            else 2 if oc_by_player[2] > oc_by_player[1]
            else 0
        )
        if controller == active_player:
            controlled_objectives += 1
        updated_objectives.append({**objective, "controlled_by": controller})

    game_state.objectives = updated_objectives
    primary_vp_key = f"player_{active_player}_primary_vp"
    primary_vp = getattr(game_state, primary_vp_key)
    score = min(controlled_objectives * 5, 15, max(0, 45 - primary_vp))
    if active_player == 1:
        game_state.player_1_vp += score
    else:
        game_state.player_2_vp += score
    setattr(game_state, primary_vp_key, primary_vp + score)
    game_state.primary_scored.append(scoring_key)
    return score


def weapon_keyword_rules(
    weapon: dict[str, Any],
) -> tuple[bool, int, int, bool, bool]:
    raw_keywords = weapon.get("keywords", [])
    keywords = raw_keywords if isinstance(raw_keywords, list) else [raw_keywords]
    lethal_hits = False
    sustained_hits = 0
    rapid_fire = 0
    twin_linked = False
    devastating_wounds = False

    for keyword in keywords:
        if isinstance(keyword, dict):
            name = keyword.get("name", keyword.get("keyword_id", ""))
            parameters = keyword.get("parameters", {})
            value = parameters.get("value") if isinstance(parameters, dict) else None
            if isinstance(name, str):
                name = name.replace("-", " ")
                if isinstance(value, (str, int)) and not isinstance(value, bool):
                    name = f"{name} {value}"
        else:
            name = keyword
        if not isinstance(name, str):
            continue

        normalized = re.sub(r"\s+", " ", name.strip().casefold().replace("-", " "))
        if normalized == "lethal hits":
            lethal_hits = True
            continue
        if normalized == "twin linked":
            twin_linked = True
            continue
        if normalized == "devastating wounds":
            devastating_wounds = True
            continue
        sustained_match = re.fullmatch(r"sustained hits(?:\s+(\d+))?", normalized)
        if sustained_match:
            sustained_hits = max(sustained_hits, int(sustained_match.group(1) or "1"))
            continue
        rapid_fire_match = re.fullmatch(r"rapid fire(?:\s+(\d+))?", normalized)
        if rapid_fire_match:
            rapid_fire = max(rapid_fire, int(rapid_fire_match.group(1) or "1"))

    return lethal_hits, sustained_hits, rapid_fire, twin_linked, devastating_wounds


def dataset_keyword_name(keyword: dict[str, Any]) -> str | None:
    """Turn a wh40kdc weapon keyword dict into the text form the engine reads,
    keeping its parameters (e.g. Anti-Psyker 4+, Melta 2, Sustained Hits D3)."""
    keyword_name = keyword.get("name", keyword.get("keyword_id"))
    if not isinstance(keyword_name, str):
        return None
    parameters = keyword.get("parameters", {})
    parameters = parameters if isinstance(parameters, dict) else {}
    if keyword_name.strip().casefold() == "anti":
        target_keyword = parameters.get("target_keyword")
        threshold = parameters.get("threshold")
        if isinstance(target_keyword, str) and isinstance(threshold, int):
            return f"Anti-{target_keyword} {threshold}+"
    keyword_name = keyword_name.replace("-", " ").title()
    value = parameters.get("value")
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        keyword_name = f"{keyword_name} {value}"
    return keyword_name


ANTI_KEYWORD_PATTERN = re.compile(r"anti[- ](.+?)\s+([2-6])\+?$")


def anti_critical_wound_threshold(weapon: dict[str, Any], target: "BoardUnit") -> int:
    """Lowest unmodified wound roll that is a Critical Wound against this target
    ([ANTI-X Y+], core rules 24.03). 6 when no Anti keyword applies."""
    raw_keywords = weapon.get("keywords", [])
    keywords = raw_keywords if isinstance(raw_keywords, list) else [raw_keywords]
    target_keywords = {
        str(keyword).strip().casefold()
        for keyword in [*target.keywords, *getattr(target, "faction_keywords", [])]
    }
    threshold = 6
    for keyword in keywords:
        if not isinstance(keyword, str):
            continue
        match = ANTI_KEYWORD_PATTERN.fullmatch(re.sub(r"\s+", " ", keyword.strip().casefold()))
        if not match:
            continue
        wanted = match.group(1).strip()
        negated = wanted.startswith("non-") or wanted.startswith("non ")
        options = {part.strip() for part in (wanted[4:] if negated else wanted).split("/") if part.strip()}
        has_any = bool(options & target_keywords)
        applies = not has_any if negated else has_any
        if applies:
            threshold = min(threshold, int(match.group(2)))
    return threshold


def weapon_keyword_value(weapon: dict[str, Any], keyword_name: str) -> int | None:
    normalized_name = keyword_name.casefold()
    raw_keywords = weapon.get("keywords", [])
    keywords = raw_keywords if isinstance(raw_keywords, list) else [raw_keywords]
    for keyword in keywords:
        if not isinstance(keyword, str):
            continue
        normalized = re.sub(r"\s+", " ", keyword.strip().casefold())
        if not normalized.startswith(normalized_name):
            continue
        suffix = normalized[len(normalized_name):].strip()
        if not suffix:
            return 1
        if suffix.isdigit():
            return int(suffix)
        if re.fullmatch(r"d[36]", suffix):
            return roll_damage(suffix)
    return None


def target_has_cover(target: BoardUnit, terrain_list: list[Terrain]) -> bool:
    cover_types = {"crater", "ruin", "forest", "woods", "barricade"}
    target_x = target.x + 4
    target_y = target.y + 4
    for terrain in terrain_list:
        if terrain.type.casefold() not in cover_types:
            continue
        closest_x = min(max(target_x, terrain.x), terrain.x + terrain.width)
        closest_y = min(max(target_y, terrain.y), terrain.y + terrain.depth)
        if math.hypot(target_x - closest_x, target_y - closest_y) <= 1:
            return True
    return False


def roll_damage(damage_str: str, dice_rolls: list[int] | None = None) -> int:
    expression = damage_str.strip().upper()
    flat_match = re.fullmatch(r"\d+", expression)
    if flat_match:
        return max(1, int(expression))

    dice_match = re.fullmatch(r"(?:(\d*)D([36]))(?:([+-])(\d+))?", expression)
    if not dice_match:
        raise ValueError(f"Unsupported damage characteristic '{damage_str}'.")

    dice_count = int(dice_match.group(1) or "1")
    if not 1 <= dice_count <= 100:
        raise ValueError("Damage characteristics must roll between 1 and 100 dice.")
    dice_sides = int(dice_match.group(2))
    modifier = int(dice_match.group(4) or "0")
    if dice_match.group(3) == "-":
        modifier = -modifier

    rolls = [random.randint(1, dice_sides) for _ in range(dice_count)]
    if dice_rolls is not None:
        dice_rolls.extend(rolls)
    return max(1, sum(rolls) + modifier)


def apply_damage_by_model(
    target: BoardUnit,
    damage_values: list[int],
) -> tuple[int, list[int]]:
    wounds_per_model = max(1, target.wounds_per_model)
    remaining_wounds = max(0, target.current_wounds)
    living_models = math.ceil(remaining_wounds / wounds_per_model)
    model_wounds = [wounds_per_model] * living_models
    excess = living_models * wounds_per_model - remaining_wounds
    if model_wounds and excess:
        model_wounds[0] -= excess

    applied_values: list[int] = []
    for damage in damage_values:
        model_index = next(
            (index for index, wounds in enumerate(model_wounds) if wounds > 0),
            None,
        )
        if model_index is None:
            applied_values.append(0)
            continue
        applied = min(max(0, damage), model_wounds[model_index])
        model_wounds[model_index] -= applied
        remaining_wounds -= applied
        applied_values.append(applied)

    return target.current_wounds - remaining_wounds, applied_values


def apply_damage_by_model_with_fnp(
    target: BoardUnit,
    damage_values: list[int],
) -> tuple[int, list[int], list[int], list[bool]]:
    wounds_per_model = max(1, target.wounds_per_model)
    remaining_wounds = max(0, target.current_wounds)
    living_models = math.ceil(remaining_wounds / wounds_per_model)
    model_wounds = [wounds_per_model] * living_models
    excess = living_models * wounds_per_model - remaining_wounds
    if model_wounds and excess:
        model_wounds[0] -= excess

    applied_values: list[int] = []
    fnp_rolls: list[int] = []
    fnp_results: list[bool] = []
    for damage in damage_values:
        model_index = next(
            (index for index, wounds in enumerate(model_wounds) if wounds > 0),
            None,
        )
        if model_index is None:
            applied_values.append(0)
            continue

        damage_to_model = min(max(0, damage), model_wounds[model_index])
        rolls = (
            [random.randint(1, 6) for _ in range(damage_to_model)]
            if target.feel_no_pain is not None
            else []
        )
        results = (
            [roll >= target.feel_no_pain for roll in rolls]
            if target.feel_no_pain is not None
            else []
        )
        damage_applied = damage_to_model - sum(results)
        model_wounds[model_index] -= damage_applied
        remaining_wounds -= damage_applied
        applied_values.append(damage_applied)
        fnp_rolls.extend(rolls)
        fnp_results.extend(results)

    return (
        target.current_wounds - remaining_wounds,
        applied_values,
        fnp_rolls,
        fnp_results,
    )


def apply_devastating_mortal_wounds(
    target: BoardUnit,
    remaining_wounds: int,
    mortal_values: list[int],
    preset_fnp_rolls: list[int] | None = None,
) -> tuple[int, list[int], list[bool]]:
    """Inflict Devastating Wounds mortal wounds (core rules 24.10) on a unit that has
    `remaining_wounds` left. Each entry in `mortal_values` is one critical wound: its
    mortal wounds are lost one at a time (Feel No Pain rolled for each) against a
    single model, and whatever is left once that model is destroyed is lost.
    `preset_fnp_rolls` are Feel No Pain dice already shown to the players; they are
    used first so re-resolving an attack does not re-roll them.
    Returns (wounds lost, fnp rolls, fnp results)."""
    preset = list(preset_fnp_rolls or [])
    wounds_per_model = max(1, target.wounds_per_model)
    remaining = max(0, remaining_wounds)
    living_models = math.ceil(remaining / wounds_per_model)
    model_wounds = [wounds_per_model] * living_models
    excess = living_models * wounds_per_model - remaining
    if model_wounds and excess:
        model_wounds[0] -= excess
    lost = 0
    fnp_rolls: list[int] = []
    fnp_results: list[bool] = []
    for amount in mortal_values:
        if not model_wounds:
            break
        for _ in range(max(0, amount)):
            if target.feel_no_pain is not None:
                roll = preset.pop(0) if preset else random.randint(1, 6)
                fnp_rolls.append(roll)
                prevented = roll >= target.feel_no_pain
                fnp_results.append(prevented)
                if prevented:
                    continue
            model_wounds[0] -= 1
            lost += 1
            if model_wounds[0] <= 0:
                model_wounds.pop(0)
                break
    return lost, fnp_rolls, fnp_results


def attached_group_id(unit: BoardUnit) -> str:
    """The id an attached unit is known by: its bodyguard unit's id."""
    if unit.is_attached_leader and unit.attached_to:
        return unit.attached_to
    return unit.instance_id


def attached_unit_groups(
    bodyguard: BoardUnit,
    characters: list[BoardUnit],
    precision_character_id: str | None = None,
) -> list[BoardUnit]:
    """Allocation order for an attached unit (05.03): the bodyguard (non-CHARACTER)
    group first; CHARACTER groups last, wounded ones before unwounded ones.
    [PRECISION] (24.28): the selected CHARACTER group is allocated first."""
    living = [unit for unit in characters if unit.current_wounds > 0]
    if bodyguard.is_attached_leader:
        # Only leader units are left (19.01.01): every group is a CHARACTER group.
        living = [*([bodyguard] if bodyguard.current_wounds > 0 else []), *living]
    def wounded(unit: BoardUnit) -> bool:
        return unit.current_wounds % max(1, unit.wounds_per_model) != 0
    living.sort(key=lambda unit: not wounded(unit))
    groups = ([bodyguard] if bodyguard.current_wounds > 0 and not bodyguard.is_attached_leader else []) + living
    if precision_character_id is not None:
        chosen = [unit for unit in groups if unit.instance_id == precision_character_id]
        groups = chosen + [unit for unit in groups if unit.instance_id != precision_character_id]
    return groups


def resolve_attached_unit_allocation(
    groups: list[BoardUnit],
    save_rolls: list[int],
    weapon_ap: int,
    damage_expression: str,
    mortal_values: list[int],
    invulnerable_overrides: dict[str, int | None] | None = None,
    preset_damage: list[int | None] | None = None,
    preset_mortal_fnp: list[int] | None = None,
) -> dict[str, Any]:
    """Save rolls and damage against an attached unit (core rules 05.03, 05.04, 19).

    `groups` is the allocation order (see attached_unit_groups). Save rolls are
    resolved from the lowest result to the highest; each is checked against the
    Sv/InSv of the current allocation group, and damage goes to a model in that
    group (a wounded one first; excess damage is lost). When a group is destroyed
    the next group becomes the current group. Devastating Wounds mortal wounds
    (24.10) follow after normal damage, one model per critical wound.
    Nothing is mutated; the caller applies `damage_by_unit`.
    """
    overrides = invulnerable_overrides or {}
    model_wounds: list[list[int]] = []
    for group in groups:
        per_model = max(1, group.wounds_per_model)
        remaining = max(0, group.current_wounds)
        count = math.ceil(remaining / per_model)
        wounds = [per_model] * count
        excess = count * per_model - remaining
        if wounds and excess:
            wounds[0] -= excess
        model_wounds.append(wounds)

    def current_group() -> int | None:
        return next((index for index, wounds in enumerate(model_wounds) if wounds), None)

    def save_target(index: int) -> int:
        group = groups[index]
        armor = max(2, min(7, int(group.save) - weapon_ap))
        invulnerable = overrides.get(group.instance_id, group.invulnerable_save)
        if invulnerable is None:
            return armor
        return min(armor, max(2, min(7, int(invulnerable))))

    def lose_wounds(index: int, amount: int, fnp_rolls: list[int], fnp_results: list[bool],
                    preset: list[int] | None = None) -> int:
        """Inflict `amount` on one model of the group, wound by wound; returns wounds lost."""
        group = groups[index]
        lost = 0
        for _ in range(max(0, amount)):
            if group.feel_no_pain is not None:
                roll = preset.pop(0) if preset else random.randint(1, 6)
                fnp_rolls.append(roll)
                prevented = roll >= group.feel_no_pain
                fnp_results.append(prevented)
                if prevented:
                    continue
            model_wounds[index][0] -= 1
            lost += 1
            if model_wounds[index][0] <= 0:
                model_wounds[index].pop(0)
                break
        return lost

    count = len(save_rolls)
    save_results = [True] * count
    save_targets = [save_target(0) if groups else 7] * count
    save_allocation: list[str | None] = [None] * count
    damage_rolls: list[int | None] = [None] * count
    damage_values = [0] * count
    applied_values = [0] * count
    damage_by_unit = {group.instance_id: 0 for group in groups}
    fnp_rolls: list[int] = []
    fnp_results: list[bool] = []
    for index in sorted(range(count), key=lambda i: save_rolls[i]):
        group_index = current_group()
        if group_index is None:
            continue   # every model is destroyed: excess attacks are lost
        target_value = save_target(group_index)
        save_targets[index] = target_value
        save_allocation[index] = groups[group_index].instance_id
        roll = save_rolls[index]
        saved = roll != 1 and roll >= target_value
        save_results[index] = saved
        if saved:
            continue
        preset = preset_damage[index] if preset_damage and index < len(preset_damage) else None
        if preset:
            damage_value = int(preset)
        else:
            individual_rolls: list[int] = []
            damage_value = roll_damage(damage_expression, individual_rolls)
            damage_rolls[index] = sum(individual_rolls) if individual_rolls else None
        damage_values[index] = damage_value
        lost = lose_wounds(group_index, damage_value, fnp_rolls, fnp_results)
        applied_values[index] = lost
        damage_by_unit[groups[group_index].instance_id] += lost

    mortal_damage = 0
    mortal_fnp_rolls: list[int] = []
    mortal_fnp_results: list[bool] = []
    preset_fnp = list(preset_mortal_fnp or [])
    for amount in mortal_values:
        group_index = current_group()
        if group_index is None:
            break
        lost = lose_wounds(group_index, amount, mortal_fnp_rolls, mortal_fnp_results, preset_fnp)
        mortal_damage += lost
        damage_by_unit[groups[group_index].instance_id] += lost

    return {
        "save_results": save_results,
        "save_targets": save_targets,
        "save_allocation": save_allocation,
        "damage_rolls": damage_rolls,
        "damage_values": damage_values,
        "applied_damage_values": applied_values,
        "damage_by_unit": damage_by_unit,
        "normal_damage": sum(applied_values),
        "mortal_damage": mortal_damage,
        "fnp_rolls": fnp_rolls,
        "fnp_results": fnp_results,
        "mortal_fnp_rolls": mortal_fnp_rolls,
        "mortal_fnp_results": mortal_fnp_results,
    }


def allocate_mortal_wounds_to_attached_unit(
    bodyguard: BoardUnit,
    characters: list[BoardUnit],
    amount: int,
) -> dict[str, int]:
    """Mortal wounds (06.02) against an attached unit. Mutates the units; returns damage by unit."""
    return inflict_mortal_wounds(bodyguard, amount, characters)["damage_by_unit"]


def inflict_mortal_wounds(
    target: BoardUnit,
    amount: int,
    characters: list[BoardUnit] | None = None,
) -> dict[str, Any]:
    """Mortal wounds on a unit, or on an attached unit when CHARACTERs lead it (19).
    Same result shape as calculate_mortal_wounds plus `damage_by_unit`."""
    living = [unit for unit in characters or [] if unit.current_wounds > 0]
    if not living:
        result = calculate_mortal_wounds(target, amount)
        return {**result, "damage_by_unit": {target.instance_id: result["damage"]}}
    if amount < 0:
        raise ValueError("Mortal wounds cannot be negative.")
    groups = attached_unit_groups(target, living)
    damage_by_unit = {unit.instance_id: 0 for unit in groups}
    fnp_rolls: list[int] = []
    fnp_results: list[bool] = []
    for _ in range(amount):
        group = next((unit for unit in groups if unit.current_wounds > 0), None)
        if group is None:
            break
        if group.feel_no_pain is not None:
            roll = random.randint(1, 6)
            fnp_rolls.append(roll)
            fnp_results.append(roll >= group.feel_no_pain)
            if roll >= group.feel_no_pain:
                continue
        group.current_wounds -= 1
        damage_by_unit[group.instance_id] += 1
    for group in groups:
        set_model_count(group, math.ceil(max(0, group.current_wounds) / max(1, group.wounds_per_model)))
    return {
        "mortal_wounds": amount,
        "fnp_rolls": fnp_rolls,
        "fnp_results": fnp_results,
        "fnp_target": target.feel_no_pain,
        "damage": sum(damage_by_unit.values()),
        "current_wounds": target.current_wounds,
        "damage_by_unit": damage_by_unit,
    }


def calculate_mortal_wounds(target: BoardUnit, amount: int) -> dict[str, Any]:
    if amount < 0:
        raise ValueError("Mortal wound amount cannot be negative.")
    if target.current_wounds <= 0 or amount == 0:
        return {
            "mortal_wounds": amount,
            "fnp_rolls": [],
            "fnp_results": [],
            "fnp_target": target.feel_no_pain,
            "damage": 0,
            "current_wounds": target.current_wounds,
        }

    fnp_rolls = (
        [random.randint(1, 6) for _ in range(amount)]
        if target.feel_no_pain is not None
        else []
    )
    fnp_results = (
        [roll >= target.feel_no_pain for roll in fnp_rolls]
        if target.feel_no_pain is not None
        else []
    )
    prevented = sum(fnp_results)
    damage = min(target.current_wounds, amount - prevented)
    target.current_wounds -= damage
    set_model_count(target, math.ceil(
        target.current_wounds / max(1, target.wounds_per_model)
    ))
    return {
        "mortal_wounds": amount,
        "fnp_rolls": fnp_rolls,
        "fnp_results": fnp_results,
        "fnp_target": target.feel_no_pain,
        "damage": damage,
        "current_wounds": target.current_wounds,
    }


def resolve_grenade_stratagem(
    attacker: BoardUnit,
    target: BoardUnit,
    range_inches: float = 8,
    characters: list[BoardUnit] | None = None,
) -> dict[str, Any]:
    if attacker.team == target.team:
        raise ValueError("Grenades must target an enemy unit.")
    if attacker.current_wounds <= 0 or target.current_wounds <= 0:
        raise ValueError("Destroyed units cannot use or be targeted by Grenades.")
    if within_engagement_range(attacker, target):
        raise ValueError("Grenades cannot target a unit within Engagement Range of the throwing unit.")
    if get_closest_model_distance(attacker, target) > range_inches:
        raise ValueError("The target unit is outside Grenade range (8 inches).")

    rolls = [random.randint(1, 6) for _ in range(6)]
    mortal_wounds = sum(roll >= 4 for roll in rolls)
    mortal_result = inflict_mortal_wounds(target, mortal_wounds, characters)
    return {
        "rolls": rolls,
        "mortal_wounds": mortal_wounds,
        "damage_by_unit": mortal_result["damage_by_unit"],
        "fnp_rolls": mortal_result["fnp_rolls"],
        "fnp_results": mortal_result["fnp_results"],
        "fnp_target": mortal_result["fnp_target"],
        "damage": mortal_result["damage"],
        "target_current_wounds": mortal_result["current_wounds"],
    }


def is_ork_unit(unit: BoardUnit) -> bool:
    return bool(
        re.search(r"\borks?\b", unit.name, re.IGNORECASE)
        or any(re.search(r"\borks?\b", keyword, re.IGNORECASE) for keyword in unit.keywords)
    )


def normalized_enhancement_name(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").casefold())


def enhancement_buffs(
    name: str | None,
    enhancement_id: str | None = None,
    detachment_id: str | None = None,
    model_count: int = 1,
    dataset: Dataset | None = None,
) -> dict[str, Any]:
    """Read supported passive enhancement effects from the pinned 11e catalogue.

    Only unconditional, unit/model-local effects understood by BoardUnit are
    applied. Conditional and triggered effects remain unapplied rather than
    being flattened into misleading static bonuses.
    """
    effects: dict[str, Any] = {
        "save": None,
        "invulnerable_save": None,
        "feel_no_pain": None,
        "attacks_bonus": 0,
        "modifiers": [],
    }
    if not name and not enhancement_id:
        return effects

    catalogue = dataset or MISSION_DATASET
    collection = getattr(catalogue, "enhancements", None)
    if collection is None:
        return effects

    def raw_record(record: Any) -> dict[str, Any] | None:
        raw = getattr(record, "raw", record)
        return raw if isinstance(raw, dict) else None

    record = collection.find(enhancement_id) if enhancement_id else None
    record = raw_record(record) if record is not None else None
    if record is not None:
        if record.get("game_version", {}).get("edition") != "11th":
            return effects
        if detachment_id and record.get("detachment_id") != detachment_id:
            return effects
    else:
        if not name:
            return effects
        name_key = normalized_enhancement_name(name)
        candidates = []
        for item in collection:
            candidate = raw_record(item)
            if not candidate or candidate.get("game_version", {}).get("edition") != "11th":
                continue
            if normalized_enhancement_name(candidate.get("name")) != name_key:
                continue
            if detachment_id and candidate.get("detachment_id") != detachment_id:
                continue
            candidates.append(candidate)
        if len(candidates) != 1:
            return effects
        record = candidates[0]

    ability_id = record.get("ability_id")
    abilities = getattr(catalogue, "abilities", None)
    ability = abilities.find(ability_id) if abilities is not None and ability_id else None
    ability_raw = raw_record(ability) if ability is not None else None
    if not ability_raw or ability_raw.get("game_version", {}).get("edition") != "11th":
        return effects

    def add_static_effect(node: Any) -> None:
        if not isinstance(node, dict):
            return
        node_type = node.get("type")
        if node_type == "conditional" or node.get("condition") is not None:
            return
        if node_type == "sequence":
            for step in node.get("steps", []):
                if isinstance(step, dict) and not step.get("trigger") and not step.get("condition"):
                    add_static_effect(step)
            return
        if node_type == "ability-part":
            if not node.get("trigger") and not node.get("condition"):
                add_static_effect(node.get("effect"))
            return
        target = node.get("target")
        if target not in {"this-unit", "this-model"}:
            return
        if target == "this-model" and model_count != 1:
            return
        modifier = node.get("modifier", {})
        if not isinstance(modifier, dict):
            return
        if node_type == "stat-modifier":
            stat = str(modifier.get("stat", "")).casefold()
            value = modifier.get("value")
            operation = modifier.get("operation")
            if stat in {"sv", "save"} and operation == "set" and isinstance(value, int) and 2 <= value <= 7:
                effects["save"] = value
                effects["modifiers"].append(f"{value}+ Armour Save (Enhancement)")
            elif stat in {"a", "attacks"} and operation == "add" and isinstance(value, int) and 0 < value <= 10:
                effects["attacks_bonus"] = max(effects["attacks_bonus"], value)
                effects["modifiers"].append(f"+{value} Attack(s) (Enhancement)")
        elif node_type == "feel-no-pain":
            threshold = modifier.get("threshold")
            if isinstance(threshold, int) and 2 <= threshold <= 7:
                effects["feel_no_pain"] = min(effects["feel_no_pain"] or 7, threshold)
                effects["modifiers"].append(f"Feel No Pain {threshold}+ (Enhancement)")
        elif node_type == "invulnerable-save":
            value = modifier.get("invuln_sv")
            if isinstance(value, int) and 2 <= value <= 7:
                effects["invulnerable_save"] = min(effects["invulnerable_save"] or 7, value)
                effects["modifiers"].append(f"{value}+ Invulnerable Save (Enhancement)")

    add_static_effect(ability_raw.get("effect"))
    return effects


def apply_detachment_buffs(
    unit: BoardUnit,
    detachment_id: str,
    action_type: str,
    has_attached_character: bool = False,
) -> dict[str, Any]:
    is_attached_to_character = (
        has_attached_character
        or unit.is_attached_bodyguard
    )
    if (
        detachment_id == "awakened-dynasty"
        and action_type in {"shoot", "fight"}
        and is_attached_to_character
    ):
        return {
            "hit_bonus": 1,
            "modifiers": ["+1 to Hit (Awakened Dynasty Character leading)"],
        }
    return {"hit_bonus": 0, "modifiers": []}


def _resolve_attack_on_attached_unit(
    *,
    attacker: BoardUnit,
    target: BoardUnit,
    characters: list[BoardUnit],
    weapon: dict[str, Any],
    is_melee: bool,
    terrain_list: list[Terrain] | None,
    save_rolls: list[int],
    weapon_ap: int,
    bodyguard_invulnerable: int | None,
    damage_expression: str,
    mortal_damage_values: list[int],
    mortal_wound_dice: list[int],
    partial: dict[str, Any],
    precision_character_id: str | None = None,
) -> dict[str, Any]:
    """Finish an attack whose target unit is led by one or more CHARACTERs (19, 05.03)."""
    raw_keywords = weapon.get("keywords", [])
    raw_keywords = raw_keywords if isinstance(raw_keywords, list) else [raw_keywords]
    has_precision = any(
        isinstance(keyword, str) and keyword.strip().casefold() == "precision" for keyword in raw_keywords
    )
    precision_character = None
    if has_precision:
        # 24.28: the attacking player can select a CHARACTER group visible to the
        # attacking models (the first visible one unless they chose one).
        visible = [
            unit for unit in characters
            if is_melee or not terrain_list or check_line_of_sight(attacker, unit, terrain_list)
        ]
        precision_character = next(
            (unit for unit in visible if unit.instance_id == precision_character_id),
            visible[0] if visible else None,
        )
    groups = attached_unit_groups(
        target,
        characters,
        precision_character.instance_id if precision_character else None,
    )
    allocation = resolve_attached_unit_allocation(
        groups,
        save_rolls,
        weapon_ap,
        damage_expression,
        mortal_damage_values,
        invulnerable_overrides={target.instance_id: bodyguard_invulnerable},
    )
    damage_by_unit = allocation["damage_by_unit"]
    damage = sum(damage_by_unit.values())
    failed_saves = sum(not saved for saved in allocation["save_results"])
    modifiers = list(partial["modifiers"])
    names = ", ".join(unit.name for unit in characters)
    modifiers.append(f"Attached unit: {target.name} led by {names} (CHARACTER models are allocated attacks last)")
    if precision_character is not None:
        modifiers.append(f"Precision: attacks allocated to {precision_character.name} first")
    character_damage = ", ".join(
        f"{unit.name} {damage_by_unit.get(unit.instance_id, 0)}" for unit in characters
        if damage_by_unit.get(unit.instance_id, 0)
    )
    wound_label = "wound" if failed_saves == 1 else "wounds"
    log = (
        f"{attacker.name} caused {failed_saves} unsaved {wound_label} ({damage} damage) to "
        f"{target.name}'s attached unit"
        + (f"; {character_damage} damage to CHARACTERs." if character_damage else ".")
    )
    return {
        **partial,
        "modifiers": modifiers,
        "save_rolls": save_rolls,
        "save_results": allocation["save_results"],
        "save_target": allocation["save_targets"][0] if allocation["save_targets"] else 7,
        "save_targets": allocation["save_targets"],
        "save_allocation": allocation["save_allocation"],
        "failed_saves": failed_saves,
        "damage_rolls": allocation["damage_rolls"],
        "damage_values": allocation["damage_values"],
        "applied_damage_values": allocation["applied_damage_values"],
        "damage": damage,
        "damage_by_unit": damage_by_unit,
        "target_current_wounds": target.current_wounds - damage_by_unit.get(target.instance_id, 0),
        "mortal_damage": allocation["mortal_damage"],
        "mortal_wound_dice": mortal_wound_dice,
        "mortal_damage_values": mortal_damage_values,
        "mortal_fnp_rolls": allocation["mortal_fnp_rolls"],
        "fnp_rolls": allocation["fnp_rolls"] + allocation["mortal_fnp_rolls"],
        "fnp_results": allocation["fnp_results"] + allocation["mortal_fnp_results"],
        "fnp_target": target.feel_no_pain,
        "weapon_ap": weapon_ap,
        "attached_character_ids": [unit.instance_id for unit in characters],
        "precision_character_id": precision_character.instance_id if precision_character else None,
        "bodyguard_invulnerable_save": bodyguard_invulnerable,
        "log": log,
    }


def calculate_shooting(
    attacker: BoardUnit,
    target: BoardUnit,
    weapon: dict[str, Any],
    overwatch: bool = False,
    attached_leader: BoardUnit | None = None,
    detachment_id: str = "none",
    has_attached_character: bool = False,
    waaagh_active: bool = False,
    terrain_list: list[Terrain] | None = None,
    kata_stance: str | None = None,
    doctrina_imperative: str | None = None,
    distance: float | None = None,
    firing_models: int | None = None,
    target_smokescreen: bool = False,
    attached_characters: list[BoardUnit] | None = None,
    precision_character_id: str | None = None,
) -> dict[str, Any]:
    """Resolve one weapon profile. `distance` is the range measured when the unit chose its
    target, and `firing_models` is how many of its models carry the weapon (all by default)."""
    def characteristic(value: str | int | None, default: int) -> int:
        if isinstance(value, bool):
            return default
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            digits = value.strip().rstrip("+")
            if digits.isdigit():
                return int(digits)
        return default

    raw_mortal_wounds = weapon.get("mortal_wounds")
    keywords = weapon.get("keywords", [])
    has_mortal_wound_spec = (
        raw_mortal_wounds is not None
        and raw_mortal_wounds is not False
        and raw_mortal_wounds != 0
        and raw_mortal_wounds != ""
    )
    has_mortal_wounds_keyword = isinstance(keywords, list) and any(
        isinstance(keyword, str) and "mortal wound" in keyword.casefold()
        for keyword in keywords
    )
    if has_mortal_wound_spec or has_mortal_wounds_keyword:
        mortal_wound_spec = raw_mortal_wounds
        if isinstance(mortal_wound_spec, bool):
            mortal_wound_spec = weapon.get("damage", weapon.get("D", "1"))
        elif mortal_wound_spec is None:
            mortal_wound_spec = weapon.get("damage", weapon.get("D", "1"))
        mortal_wound_dice: list[int] = []
        mortal_wounds = roll_damage(str(mortal_wound_spec), mortal_wound_dice)
        # 19: an attached unit takes mortal wounds bodyguard first, then CHARACTERs
        # (copies: damage is applied by the caller from damage_by_unit).
        mortal_characters = [
            copy.deepcopy(unit) for unit in attached_characters or [] if unit.current_wounds > 0
        ]
        mortal_result = inflict_mortal_wounds(target, mortal_wounds, mortal_characters)
        attached_extras = (
            {
                "damage_by_unit": mortal_result["damage_by_unit"],
                "attached_character_ids": [unit.instance_id for unit in mortal_characters],
            }
            if mortal_characters
            else {}
        )
        return {
            **attached_extras,
            "attack_rolls": [],
            "hit_rolls": [],
            "hit_results": [],
            "hits": 0,
            "additional_hits": 0,
            "hit_target": 0,
            "modifiers": ["Mortal wounds bypass Hit, Wound, and Save rolls"],
            "wound_rolls": [],
            "wound_results": [],
            "wounds": 0,
            "lethal_wounds": 0,
            "devastating_wounds": 0,
            "wound_target": 0,
            "save_rolls": [],
            "save_results": [],
            "save_target": 0,
            "failed_saves": 0,
            "damage_per_wound": 1,
            "damage_characteristic": str(mortal_wound_spec),
            "damage_rolls": mortal_wound_dice,
            "damage_values": [1] * mortal_wounds,
            "applied_damage_values": [1] * mortal_result["damage"],
            "damage": mortal_result["damage"],
            "mortal_wounds": mortal_result["mortal_wounds"],
            "mortal_damage": mortal_result["damage"],
            "mortal_wound_dice": mortal_wound_dice,
            "fnp_rolls": mortal_result["fnp_rolls"],
            "fnp_results": mortal_result["fnp_results"],
            "fnp_target": mortal_result["fnp_target"],
            "target_current_wounds": mortal_result["current_wounds"],
            "log": (
                f"{attacker.name} inflicted {mortal_result['mortal_wounds']} mortal wound(s) "
                f"on {target.name}; {mortal_result['damage']} wound(s) got through."
            ),
        }

    synaptic_keyword = next(
        (
            keyword
            for aura, keyword in (
                (f"{SYNAPTIC_AURA_PREFIX}Lethal Hits", "Lethal Hits"),
                (f"{SYNAPTIC_AURA_PREFIX}Sustained Hits", "Sustained Hits 1"),
            )
            if aura in attacker.active_auras
        ),
        None,
    )
    if synaptic_keyword is not None:
        existing_keywords = keywords if isinstance(keywords, list) else [keywords]
        weapon = {**weapon, "keywords": [*existing_keywords, synaptic_keyword]}

    (
        lethal_hits,
        sustained_hits,
        rapid_fire,
        twin_linked,
        devastating_wounds,
    ) = weapon_keyword_rules(weapon)
    if isinstance(weapon.get("keywords"), list):
        detected_keywords = ", ".join(
            keyword if isinstance(keyword, str) else str(keyword)
            for keyword in weapon["keywords"]
        )
    else:
        detected_keywords = str(weapon.get("keywords", ""))
    print(f"[Weapon Keywords] {weapon.get('name', 'Weapon')}: {detected_keywords or 'none'}")

    attacks_value = weapon.get("attacks", weapon.get("A"))
    attack_rolls: list[int] = []
    if isinstance(attacks_value, str):
        attack_match = re.fullmatch(r"(?:(\d*)D([36]))(?:\+(\d+))?", attacks_value.strip().upper())
        if attack_match:
            dice_count = int(attack_match.group(1) or "1")
            dice_sides = int(attack_match.group(2))
            bonus = int(attack_match.group(3) or "0")
            if dice_count > 100:
                raise ValueError("Weapon attacks cannot roll more than 100 dice.")
            attack_rolls = [random.randint(1, dice_sides) for _ in range(dice_count)]
            weapon_attacks = sum(attack_rolls) + bonus
        else:
            weapon_attacks = characteristic(attacks_value, 1)
    else:
        weapon_attacks = characteristic(attacks_value, 1)
    if weapon_attacks < 1:
        raise ValueError("Weapon attacks must be between 1 and 100.")
    if get_model_count(attacker) < 1:
        raise ValueError("Attacking model count must be at least 1.")
    is_ork_attacker = is_ork_unit(attacker)
    waaagh_buff_active = waaagh_active and is_ork_attacker
    enhancement = enhancement_buffs(
        attacker.enhancement,
        enhancement_id=attacker.enhancement_id,
        model_count=get_model_count(attacker),
    )
    attack_bonus = max(attacker.attacks_bonus, enhancement["attacks_bonus"])
    if waaagh_buff_active:
        weapon_attacks += 1
    weapon_attacks += attack_bonus
    blast_value = weapon_keyword_value(weapon, "blast")
    if blast_value is not None:
        weapon_attacks += (get_model_count(target) // 5) * blast_value
    is_melee = str(weapon.get("range", "")).casefold() == "melee"
    if is_melee and EPIC_CHALLENGE_BUFF in attacker.turn_buffs:
        # EPIC CHALLENGE (15.03): this CHARACTER's melee weapons have [PRECISION].
        existing = weapon.get("keywords", [])
        existing = existing if isinstance(existing, list) else [existing]
        if not any(isinstance(k, str) and k.strip().casefold() == "precision" for k in existing):
            weapon = {**weapon, "keywords": [*existing, "Precision"]}
    # Rapid Fire's half range is measured from the closest models, like weapon range.
    if distance is None:
        distance = get_closest_model_distance(attacker, target)
    rapid_fire_range = re.search(r"\d+(?:\.\d+)?", str(weapon.get("range", "")))
    rapid_fire_active = False
    if rapid_fire and not is_melee and rapid_fire_range:
        weapon_range = float(rapid_fire_range.group())
        rapid_fire_active = distance <= weapon_range / 2
        if rapid_fire_active:
            weapon_attacks += rapid_fire
    living_attackers = get_model_count(attacker)
    shooting_models = (
        living_attackers
        if firing_models is None
        else max(1, min(firing_models, living_attackers))
    )
    total_attacks = int(weapon_attacks) * shooting_models
    if total_attacks > 500:
        raise ValueError("Total weapon attacks must not exceed 500 dice.")

    hit_skill = characteristic(
        weapon.get("WS" if is_melee else "BS"),
        characteristic(weapon.get("BS"), 3),
    )
    if kata_stance is None:
        kata_stance = attacker.katah_active      # the ka'tah the attacking unit selected (Martial Ka'tah)
    modifiers: list[str] = []
    if synaptic_keyword is not None:
        modifiers.append(f"Synaptic Imperative: {synaptic_keyword}")
    if lethal_hits:
        modifiers.append("Lethal Hits: Critical Hits automatically wound")
    if sustained_hits:
        modifiers.append(
            f"Sustained Hits {sustained_hits}: Critical Hits score "
            f"{sustained_hits} additional hit(s)"
        )
    if rapid_fire_active:
        modifiers.append(
            f"Rapid Fire {rapid_fire}: +{rapid_fire} attack(s) at half range"
        )
    if twin_linked:
        modifiers.append("Twin-linked: Re-roll failed Wound rolls")
    if devastating_wounds:
        modifiers.append("Devastating Wounds: Critical Wounds inflict mortal wounds")
    if waaagh_buff_active:
        modifiers.append("WAAAGH!: +1 Strength and +1 Attack")
    modifiers.extend(
        modifier
        for modifier in attacker.enhancement_modifiers or enhancement["modifiers"]
        if "Attack" in modifier
    )
    hit_bonus = 0
    if (
        not overwatch
        and attached_leader is not None
        and any(
            keyword.casefold() in {"ork", "orks"}
            for keyword in attached_leader.keywords
        )
        and "warboss" in attached_leader.name.casefold()
    ):
        hit_bonus += 1
        modifiers.append("+1 to Hit (Warboss attached)")
    wound_bonus = 0
    if (
        not overwatch
        and attached_leader is not None
        and "overlord" in attached_leader.name.casefold()
    ):
        wound_bonus += 1
        modifiers.append("+1 to Wound (Overlord attached)")
    detachment_buffs = apply_detachment_buffs(
        attacker,
        detachment_id,
        "fight" if is_melee else "shoot",
        has_attached_character,
    )
    if not overwatch:
        hit_bonus += detachment_buffs["hit_bonus"]
        modifiers.extend(detachment_buffs["modifiers"])
    if not overwatch and doctrina_imperative == "Protector" and not is_melee:
        hit_bonus += 1
        modifiers.append("Protector Imperative: +1 to ranged Hit rolls")
    elif not overwatch and doctrina_imperative == "Conqueror" and is_melee:
        hit_bonus += 1
        modifiers.append("Conqueror Imperative: +1 to melee Hit rolls")
    judgement_tokens = (
        min(MAX_JUDGEMENT_TOKENS, target.judgement_tokens)
        if is_votann_unit(attacker)
        else 0
    )
    if judgement_tokens in (1, 3) and not overwatch:
        hit_bonus += 1
        modifiers.append(f"Judgement Tokens ({judgement_tokens}): +1 to Hit")
    if judgement_tokens in (2, 3):
        wound_bonus += 1
        modifiers.append(f"Judgement Tokens ({judgement_tokens}): +1 to Wound")
    if not overwatch and not is_melee and "take-aim" in attacker.turn_buffs:
        hit_bonus += 1
        modifiers.append("Take Aim!: +1 to ranged Hit rolls")
    if not overwatch and is_melee and EMPOWER_MELEE_HIT_BUFF in attacker.turn_buffs:
        hit_bonus += 1
        modifiers.append("Empowered: +1 to melee Hit rolls")
    if is_melee and target.katah_active == "Kaptaris":
        # Martial Ka'tah, KAPTARIS (11e): melee attacks that target the unit have -1 to hit rolls.
        hit_bonus -= 1
        modifiers.append("Kaptaris Ka'tah: -1 to hit rolls against this unit")
    ignores_cover = weapon_keyword_value(weapon, "ignores cover") is not None
    in_cover = (
        not is_melee
        and not overwatch
        and not ignores_cover
        and (target_smokescreen or target_has_cover(target, terrain_list or []))
    )
    # Martial Ka'tah, SALVUS (11e): the unit's ranged attacks can ignore modifiers to BS, hit rolls and
    # wound rolls. Ignoring keeps the positive ones and drops the negative ones (02.02.02), so the
    # Benefit of Cover -1 to BS is the only penalty it removes here.
    salvus = kata_stance == "Salvus" and not is_melee
    if salvus:
        hit_bonus = max(0, hit_bonus)
        wound_bonus = max(0, wound_bonus)
    if in_cover and salvus:
        modifiers.append("Salvus Ka'tah: modifiers to BS ignored (Benefit of Cover has no effect)")
    elif in_cover:
        modifiers.append(
            "Benefit of Cover (Smokescreen): -1 Ballistic Skill"
            if target_smokescreen
            else "Benefit of Cover: -1 Ballistic Skill"
        )
    heavy = weapon_keyword_value(weapon, "heavy") is not None
    # [HEAVY] (24.16): unengaged, not set up this turn, no model moved more than 3".
    # Move distance is not tracked per unit, so only a unit that has not moved qualifies.
    if (
        heavy
        and not overwatch
        and not is_melee
        and not attacker.has_moved
        and not attacker.has_advanced
        and not attacker.is_in_melee
    ):
        hit_bonus += 1
        modifiers.append("Heavy: +1 to Hit (unit has not moved)")
    if weapon_keyword_value(weapon, "lance") is not None and attacker.has_charged:
        wound_bonus += 1
        modifiers.append("Lance: +1 to Wound (charged this turn)")
    # 02.02.01: hit modifiers are summed and the total is clamped to -1..+1.
    hit_skill = max(2, hit_skill + int(in_cover and not salvus) - max(-1, min(1, hit_bonus)))
    strength = characteristic(weapon.get("S"), 4) + int(waaagh_buff_active)
    toughness = max(1, target.toughness)
    living_leaders = [unit for unit in attached_characters or [] if unit.current_wounds > 0]
    if target.is_attached_leader and target.current_wounds > 0:
        living_leaders.append(target)
    if living_leaders and (target.current_wounds <= 0 or target.is_attached_leader):
        # 19.02: with no bodyguard models left, use the highest T of the leader models.
        toughness = max(1, max(unit.toughness for unit in living_leaders))
    if strength >= toughness * 2:
        wound_target = 2
    elif strength > toughness:
        wound_target = 3
    elif strength == toughness:
        wound_target = 4
    elif strength * 2 <= toughness:
        wound_target = 6
    else:
        wound_target = 5
    wound_target = max(2, wound_target - min(1, wound_bonus))

    torrent = not overwatch and weapon_keyword_value(weapon, "torrent") is not None
    hit_rolls = [] if torrent else [random.randint(1, 6) for _ in range(total_attacks)]
    if kata_stance == "Dacatarai" and is_melee and not torrent:
        # Martial Ka'tah, DACATARAI (11e): melee attacks against a unit that is not a MONSTER / VEHICLE
        # can re-roll hit rolls of 1 (it never adds Attacks). An attached unit (19.03) has the keywords of
        # all its living components, so one MONSTER / VEHICLE component excludes it.
        dacatarai_targets = [target, *(unit for unit in (attached_characters or []) if unit.current_wounds > 0)]
        dacatarai_excluded = any(
            {"monster", "vehicle"} & {str(keyword).strip().casefold() for keyword in unit.keywords}
            for unit in dacatarai_targets
        )
        if not dacatarai_excluded:
            dacatarai_rerolled = [index for index, roll in enumerate(hit_rolls) if roll == 1]
            for index in dacatarai_rerolled:
                hit_rolls[index] = random.randint(1, 6)
            if dacatarai_rerolled:
                modifiers.append("Dacatarai Ka'tah: re-rolled hit rolls of 1")
    # 05.01: unmodified 1 fails, unmodified 6 is always a Critical Hit.
    # 15.09 snap shooting: hits only on an unmodified 6, and those are not Critical Hits.
    hit_results = (
        [True] * total_attacks
        if torrent
        else [
            roll == 6 if overwatch else (roll == 6 or (roll != 1 and roll >= hit_skill))
            for roll in hit_rolls
        ]
    )
    critical_hits = (
        0
        if overwatch
        else sum(roll == 6 for roll in hit_rolls)
    )
    additional_hits = critical_hits * sustained_hits
    rendax_lethal_hits = False
    if kata_stance == "Rendax" and is_melee and not lethal_hits:
        # Martial Ka'tah, RENDAX (11e): the unit's melee attacks have [Lethal Hits: Monster/Vehicle].
        # An attached unit (19.03) has the keywords of all its living components.
        rendax_targets = [target, *(unit for unit in (attached_characters or []) if unit.current_wounds > 0)]
        rendax_lethal_hits = any(
            {"monster", "vehicle"}
            & {
                str(keyword).strip().casefold()
                for keyword in unit.keywords
            }
            for unit in rendax_targets
        )
        if rendax_lethal_hits:
            modifiers.append("Rendax Ka'tah: Lethal Hits against MONSTER / VEHICLE")
    lethal_wounds = critical_hits if (lethal_hits or rendax_lethal_hits) else 0
    # 19: a CHARACTER leading the target forms one attached unit with it.
    living_characters = [unit for unit in (attached_characters or []) if unit.current_wounds > 0]
    anti_target: Any = target
    if living_characters:
        # 19.03: an attached unit has all the keywords of all its component units.
        anti_target = types.SimpleNamespace(
            keywords=[keyword for unit in (target, *living_characters) for keyword in unit.keywords],
            faction_keywords=[],
        )
    critical_wound_on = anti_critical_wound_threshold(weapon, anti_target)
    if critical_wound_on < 6:
        modifiers.append(f"Anti: unmodified Wound rolls of {critical_wound_on}+ are Critical Wounds")

    def wound_succeeds(roll: int) -> bool:
        return roll >= critical_wound_on or (roll != 1 and roll >= wound_target)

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
    devastating_wound_count = (
        sum(roll >= critical_wound_on for roll in wound_rolls)
        if devastating_wounds
        else 0
    )
    wounds = lethal_wounds + sum(wound_results)
    armor_save = max(2, min(7, characteristic(target.save, 3)))
    ap_match = re.search(r"-?\d+", str(weapon.get("AP", 0)))
    weapon_ap = int(ap_match.group()) if ap_match else 0
    if ap_match:
        armor_save = max(2, min(7, armor_save - weapon_ap))
    effective_invulnerable_save = target.invulnerable_save
    if waaagh_active and is_ork_unit(target) and effective_invulnerable_save is None:
        effective_invulnerable_save = 5
    if f"{SYNAPTIC_AURA_PREFIX}Invulnerable Save" in target.active_auras:
        effective_invulnerable_save = min(
            effective_invulnerable_save or SYNAPTIC_INVULNERABLE_SAVE,
            SYNAPTIC_INVULNERABLE_SAVE,
        )
    invulnerable_save = (
        max(2, min(7, effective_invulnerable_save))
        if effective_invulnerable_save is not None
        else None
    )
    save_target = min(armor_save, invulnerable_save or armor_save)
    if invulnerable_save is not None and invulnerable_save < armor_save:
        modifiers.append(
            f"{invulnerable_save}+ Invulnerable Save (Sempiternal Weave)"
            if normalized_enhancement_name(target.enhancement) == "sempiternalweave"
            and invulnerable_save == 4
            else f"{invulnerable_save}+ Invulnerable Save (better than {armor_save}+ Armor Save)"
        )
    if (
        normalized_enhancement_name(target.enhancement) == "artificerarmour"
        and target.save == 2
    ):
        modifiers.append("2+ Armor Save (Artificer Armour)")
    save_eligible_wounds = (
        lethal_wounds + sum(wound_results) - devastating_wound_count
    )
    save_rolls = [random.randint(1, 6) for _ in range(save_eligible_wounds)]
    save_results = [roll >= save_target for roll in save_rolls]
    failed_saves = sum(not saved for saved in save_results)
    damage_expression = str(weapon.get("damage", weapon.get("D", 1))).strip()
    melta_value = weapon_keyword_value(weapon, "melta")
    if melta_value is not None and rapid_fire_range and distance <= float(rapid_fire_range.group()) / 2:
        if re.fullmatch(r"\d+", damage_expression):
            damage_expression = str(int(damage_expression) + melta_value)
        else:
            damage_expression = re.sub(
                r"^([dD][36])(?:\+([0-9]+))?$",
                lambda match: f"{match.group(1)}+{int(match.group(2) or 0) + melta_value}",
                damage_expression,
            )
    damage_per_wound = max(1, characteristic(damage_expression, 1))
    damage_rolls: list[int | None] = []
    damage_values: list[int] = []
    mortal_wound_dice: list[int] = []
    mortal_damage_values: list[int] = []
    for _ in range(devastating_wound_count):
        individual_rolls: list[int] = []
        mortal_damage_values.append(roll_damage(damage_expression, individual_rolls))
        mortal_wound_dice.extend(individual_rolls)
    mortal_wounds = sum(mortal_damage_values)
    if living_characters:
        return _resolve_attack_on_attached_unit(
            attacker=attacker,
            target=target,
            characters=living_characters,
            weapon=weapon,
            is_melee=is_melee,
            terrain_list=terrain_list,
            save_rolls=save_rolls,
            weapon_ap=weapon_ap,
            bodyguard_invulnerable=invulnerable_save,
            damage_expression=damage_expression,
            mortal_damage_values=mortal_damage_values,
            mortal_wound_dice=mortal_wound_dice,
            precision_character_id=precision_character_id,
            partial={
                "attack_rolls": attack_rolls,
                "hit_rolls": hit_rolls,
                "hit_results": hit_results,
                "hits": sum(hit_results) + additional_hits,
                "additional_hits": additional_hits,
                "hit_target": hit_skill,
                "modifiers": modifiers,
                "wound_rolls": wound_rolls,
                "wound_results": wound_results,
                "wounds": wounds,
                "lethal_wounds": lethal_wounds,
                "devastating_wounds": devastating_wound_count,
                "wound_target": wound_target,
                "critical_wound_on": critical_wound_on,
                "damage_per_wound": damage_per_wound,
                "damage_characteristic": damage_expression,
                "mortal_wounds": mortal_wounds,
                "weapon_keywords": weapon.get("keywords", []),
            },
        )
    for saved in save_results:
        if saved:
            damage_rolls.append(None)
            damage_values.append(0)
            continue
        individual_rolls: list[int] = []
        damage_value = roll_damage(damage_expression, individual_rolls)
        damage_rolls.append(sum(individual_rolls) if individual_rolls else None)
        damage_values.append(damage_value)
    (
        normal_damage,
        applied_damage_values,
        normal_fnp_rolls,
        normal_fnp_results,
    ) = apply_damage_by_model_with_fnp(target, damage_values)
    # 24.10: Devastating Wounds mortal wounds are inflicted after normal damage, and
    # each critical wound can damage at most one model; its excess is lost.
    mortal_damage, mortal_fnp_rolls, mortal_fnp_results = apply_devastating_mortal_wounds(
        target,
        target.current_wounds - normal_damage,
        mortal_damage_values,
    )
    mortal_result = {
        "damage": mortal_damage,
        "fnp_rolls": mortal_fnp_rolls,
        "fnp_results": mortal_fnp_results,
        "fnp_target": target.feel_no_pain,
    }
    target.current_wounds -= mortal_damage
    damage = mortal_result["damage"] + normal_damage
    target_current_wounds = target.current_wounds - normal_damage
    set_model_count(target, math.ceil(
        target_current_wounds / max(1, target.wounds_per_model)
    ))
    wound_label = "wound" if failed_saves == 1 else "wounds"
    combat_log = (
        f"{attacker.name} caused {failed_saves} unsaved {wound_label} "
        f"({damage} damage) to {target.name}."
        if mortal_wounds == 0
        else f"{attacker.name} caused {failed_saves} unsaved {wound_label} "
        f"and {mortal_wounds} mortal wound(s) ({damage} total damage) to {target.name}."
    )

    return {
        "attack_rolls": attack_rolls,
        "hit_rolls": hit_rolls,
        "hit_results": hit_results,
        "hits": sum(hit_results) + additional_hits,
        "additional_hits": additional_hits,
        "hit_target": hit_skill,
        "modifiers": modifiers,
        "wound_rolls": wound_rolls,
        "wound_results": wound_results,
        "wounds": wounds,
        "lethal_wounds": lethal_wounds,
        "devastating_wounds": devastating_wound_count,
        "wound_target": wound_target,
        "save_rolls": save_rolls,
        "save_results": save_results,
        "save_target": save_target,
        "failed_saves": failed_saves,
        "damage_per_wound": damage_per_wound,
        "damage_characteristic": damage_expression,
        "damage_rolls": damage_rolls,
        "damage_values": damage_values,
        "applied_damage_values": applied_damage_values,
        "damage": damage,
        "target_current_wounds": target_current_wounds,
        "mortal_wounds": mortal_wounds,
        "mortal_damage": mortal_result["damage"],
        "mortal_wound_dice": mortal_wound_dice,
        "mortal_damage_values": mortal_damage_values,
        "mortal_fnp_rolls": mortal_result["fnp_rolls"],
        "critical_wound_on": critical_wound_on,
        "fnp_rolls": normal_fnp_rolls + mortal_result["fnp_rolls"],
        "fnp_results": normal_fnp_results + mortal_result["fnp_results"],
        "fnp_target": mortal_result["fnp_target"],
        "weapon_keywords": weapon.get("keywords", []),
        "log": combat_log,
    }


def resolve_melee(
    attacker: BoardUnit,
    target: BoardUnit,
    weapon: dict[str, Any],
    attached_leader: BoardUnit | None = None,
    detachment_id: str = "none",
    has_attached_character: bool = False,
    waaagh_active: bool = False,
    kata_stance: str | None = None,
    doctrina_imperative: str | None = None,
    attached_characters: list[BoardUnit] | None = None,
    precision_character_id: str | None = None,
) -> dict[str, Any]:
    melee_weapon = {**weapon, "range": "Melee"}
    firing_models = weapon_firing_models(attacker, weapon)
    if firing_models == 0:
        # 05.04: the weapon went with its carrier.
        raise ValueError(f"No living model in this unit carries {weapon.get('name', 'that weapon')}.")
    # Legacy units (no per-model wargear) have always fought with every model.
    if not any(model.wargear for model in attacker.models):
        firing_models = None
    return calculate_shooting(
        attacker,
        target,
        melee_weapon,
        firing_models=firing_models,
        attached_leader=attached_leader,
        detachment_id=detachment_id,
        has_attached_character=has_attached_character,
        waaagh_active=waaagh_active,
        kata_stance=kata_stance,
        doctrina_imperative=doctrina_imperative,
        attached_characters=attached_characters,
        precision_character_id=precision_character_id,
    )


def is_ranged_weapon(weapon: dict[str, Any]) -> bool:
    return str(weapon.get("range", "")).strip().casefold() != "melee"


def is_big_shooter(unit: BoardUnit) -> bool:
    """MONSTERS and VEHICLES fire every weapon even while in Engagement Range."""
    return any(str(keyword).casefold() in {"monster", "vehicle"} for keyword in unit.keywords)


def is_pistol(weapon: dict[str, Any]) -> bool:
    return weapon_keyword_value(weapon, "pistol") is not None


def select_shooting_weapons(
    attacker: BoardUnit,
    weapons: list[dict[str, Any]],
    in_engagement_range: bool = False,
) -> list[dict[str, Any]]:
    """The ranged weapons a unit fires when it is selected to shoot.

    Every ranged weapon fires, Pistols included, with these exceptions:
    - A weapon with several profiles (standard / supercharge) fires its first profile only.
    - A unit in Engagement Range fires only its Pistols, unless it is a MONSTER or
      VEHICLE, which fires everything.
    Identical copies of a weapon are merged so their models roll together.
    """
    ranged = [
        weapon for weapon in weapons
        if is_ranged_weapon(weapon) and int(weapon.get("profile_index", 0) or 0) == 0
    ]
    if in_engagement_range and not is_big_shooter(attacker):
        ranged = [weapon for weapon in ranged if is_pistol(weapon)]

    merged: dict[str, dict[str, Any]] = {}
    for weapon in ranged:
        profile = {key: value for key, value in weapon.items() if key != "models_equipped"}
        key = repr(sorted(profile.items(), key=lambda item: item[0]))
        equipped = weapon.get("models_equipped")
        if key not in merged:
            merged[key] = {**profile, "models_equipped": equipped}
            continue
        existing = merged[key].get("models_equipped")
        # A copy carried by the whole unit outranks copies carried by single models.
        merged[key]["models_equipped"] = (
            None if existing is None or equipped is None else int(existing) + int(equipped)
        )
    return [
        {key: value for key, value in weapon.items() if not (key == "models_equipped" and value is None)}
        for weapon in (
            # 05.04: a limited weapon fires from the living models that carry it.
            _with_living_carriers(attacker, weapon) for weapon in merged.values()
        )
        if weapon is not None
    ]


def _with_living_carriers(attacker: BoardUnit, weapon: dict[str, Any]) -> dict[str, Any] | None:
    carriers = weapon_firing_models(attacker, weapon)
    if carriers is None or carriers == weapon.get("models_equipped"):
        return weapon
    return {**weapon, "models_equipped": carriers} if carriers > 0 else None


CONCATENATED_COMBAT_FIELDS = (
    "attack_rolls", "hit_rolls", "hit_results", "wound_rolls", "wound_results",
    "save_rolls", "save_results", "damage_rolls", "damage_values", "applied_damage_values",
    "mortal_wound_dice", "fnp_rolls", "fnp_results",
)
SUMMED_COMBAT_FIELDS = (
    "hits", "additional_hits", "wounds", "lethal_wounds", "devastating_wounds",
    "failed_saves", "damage", "mortal_wounds", "mortal_damage",
)


def combine_weapon_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge per-weapon results into one attack.

    Dice lists are joined in weapon order and totals are added up. The per-weapon
    results are kept under `weapon_results`, because each weapon has its own Hit,
    Wound and Save targets. Single-value fields such as `hit_target` come from the
    first weapon.
    """
    if not results:
        raise ValueError("An attack needs at least one weapon.")

    def unique(values: list[Any]) -> list[Any]:
        seen: list[Any] = []
        for value in values:
            if value not in seen:
                seen.append(value)
        return seen

    weapon_results = [
        {key: value for key, value in result.items() if key != "weapon_results"}
        for result in results
    ]
    combined: dict[str, Any] = dict(weapon_results[0])
    for field_name in CONCATENATED_COMBAT_FIELDS:
        combined[field_name] = [value for result in weapon_results for value in result.get(field_name, [])]
    for field_name in SUMMED_COMBAT_FIELDS:
        combined[field_name] = sum(int(result.get(field_name, 0) or 0) for result in weapon_results)
    combined["modifiers"] = unique([
        modifier for result in weapon_results for modifier in result.get("modifiers", [])
    ])
    combined["weapon_keywords"] = unique([
        keyword for result in weapon_results for keyword in result.get("weapon_keywords", [])
    ])
    combined["damage_characteristic"] = ", ".join(unique([
        str(result.get("damage_characteristic", "")) for result in weapon_results
    ]))
    combined["fnp_target"] = next(
        (result.get("fnp_target") for result in weapon_results if result.get("fnp_target") is not None),
        None,
    )
    combined["target_current_wounds"] = weapon_results[-1].get("target_current_wounds")
    combined["log"] = " ".join(
        f"{result.get('weapon_name', 'Weapon')}: {result.get('log', '')}".strip()
        for result in weapon_results
    ) if len(weapon_results) > 1 else weapon_results[0].get("log", "")
    combined.pop("weapon_name", None)
    combined["weapon_names"] = [result.get("weapon_name", "Weapon") for result in weapon_results]
    if any("damage_by_unit" in result for result in weapon_results):
        # Attacks on an attached unit (19): damage per component unit, all weapons added up.
        damage_by_unit: dict[str, int] = {}
        for result in weapon_results:
            for unit_id, amount in (result.get("damage_by_unit") or {}).items():
                damage_by_unit[unit_id] = damage_by_unit.get(unit_id, 0) + int(amount)
        combined["damage_by_unit"] = damage_by_unit
    combined["weapon_results"] = weapon_results
    return combined


def calculate_shooting_volley(
    attacker: BoardUnit,
    target: BoardUnit,
    weapons: list[dict[str, Any]],
    distance: float | None = None,
    **options: Any,
) -> dict[str, Any]:
    """Fire every given weapon at the target and return one combined result.

    Weapons resolve in order. Each one sees the target as the earlier weapons left
    it, but range is measured once, when the target was chosen. The target passed
    in is not changed.
    """
    if not weapons:
        raise ValueError("The unit has no ranged weapons to fire.")
    if distance is None:
        distance = get_closest_model_distance(attacker, target)
    remaining_target = copy.deepcopy(target)
    remaining_characters = copy.deepcopy(options.pop("attached_characters", None) or [])
    results: list[dict[str, Any]] = []
    for weapon in weapons:
        wounds_before = remaining_target.current_wounds
        equipped = weapon_firing_models(attacker, weapon)
        if equipped == 0:
            continue  # 05.04: no living model carries this weapon, so it cannot fire.
        result = calculate_shooting(
            attacker,
            remaining_target,
            {key: value for key, value in weapon.items() if key != "models_equipped"},
            distance=distance,
            firing_models=equipped,
            attached_characters=remaining_characters,
            **options,
        )
        damage_by_unit = result.get("damage_by_unit")
        if damage_by_unit is not None:
            # Attached unit (19): each weapon sees the CHARACTERs as earlier weapons left them.
            for character in remaining_characters:
                character.current_wounds = max(
                    0, character.current_wounds - int(damage_by_unit.get(character.instance_id, 0))
                )
            remaining_target.current_wounds = max(
                0, wounds_before - int(damage_by_unit.get(remaining_target.instance_id, 0))
            )
        else:
            remaining_target.current_wounds = max(0, wounds_before - int(result.get("damage", 0) or 0))
        set_model_count(
            remaining_target,
            math.ceil(remaining_target.current_wounds / max(1, remaining_target.wounds_per_model)),
        )
        result["target_current_wounds"] = remaining_target.current_wounds
        result["weapon_name"] = str(weapon.get("name", "Weapon"))
        result["models_firing"] = (
            get_model_count(attacker)
            if equipped is None
            else max(1, min(equipped, get_model_count(attacker)))
        )
        results.append(result)
    if not results:
        raise ValueError("No living model in the unit carries a weapon that can fire.")
    return combine_weapon_results(results)


def create_game_from_rosters(
    roster_1: dict[str, object],
    roster_2: dict[str, object],
    deployment_map: str = "Dawn of War",
) -> GameState:
    ds = Dataset.embedded()
    player_one_zone, player_two_zone = get_deployment_zones(deployment_map)
    objectives = get_objectives_for_map(deployment_map)
    if deployment_map == "Dawn of War":
        terrain = [
            Terrain("western-ruin", 25.0, 22.0, 16.0, 14.0, True, "ruin", height=3,
                    floors=ruin_floors(16.0, 14.0)),
            Terrain("eastern-ruin", 49.0, 30.0, 16.0, 14.0, True, "ruin", height=3,
                    floors=ruin_floors(16.0, 14.0)),
            Terrain("northwest-building", 7.0, 25.0, 10.0, 8.0, True, "building", height=3, breachable=False),
            Terrain("northeast-building", 73.0, 25.0, 10.0, 8.0, True, "building", height=3, breachable=False),
            Terrain("southwest-building", 7.0, 39.0, 10.0, 8.0, True, "building", height=3, breachable=False),
            Terrain("southeast-building", 73.0, 39.0, 10.0, 8.0, True, "building", height=3, breachable=False),
            Terrain("western-forest", 10.0, 14.0, 12.0, 9.0, False, "forest"),
            Terrain("eastern-forest", 68.0, 43.0, 12.0, 9.0, False, "forest"),
            Terrain("north-barricade", 43.0, 16.0, 6.0, 2.0, True, "barricade"),
            Terrain("south-barricade", 43.0, 48.0, 6.0, 2.0, True, "barricade"),
        ]
    elif deployment_map == "Hammer and Anvil":
        terrain = [
            Terrain("central-ruin", 35.0, 25.0, 20.0, 16.0, True, "ruin", height=3,
                    floors=ruin_floors(20.0, 16.0)),
            Terrain("top-forest", 39.0, 2.0, 12.0, 8.0, False, "forest"),
            Terrain("bottom-forest", 39.0, 56.0, 12.0, 8.0, False, "forest"),
        ]
    elif deployment_map == "Search and Destroy":
        terrain = [
            Terrain("top-right-crater", 76.0, 4.0, 9.0, 9.0, False, "crater"),
            Terrain("bottom-left-crater", 5.0, 53.0, 9.0, 9.0, False, "crater"),
            Terrain("north-barricade", 35.0, 23.0, 8.0, 2.0, False, "barricade"),
            Terrain("south-barricade", 47.0, 41.0, 8.0, 2.0, False, "barricade"),
        ]
    else:
        raise ValueError(f"Unknown deployment map '{deployment_map}'.")

    game_state = GameState(
        deployment_map=deployment_map,
        attacker_id=1,
        defender_id=2,
        player_1_detachment_id=str(roster_1.get("detachment_id", "none")),
        player_2_detachment_id=str(roster_2.get("detachment_id", "none")),
        player_1_zone=player_one_zone,
        player_2_zone=player_two_zone,
        objectives=objectives,
        terrain=terrain,
        active_army_rules=army_rules_for_rosters([
            (str(roster_1.get("faction_id", "")), 1),
            (str(roster_2.get("faction_id", "")), 2),
        ]),
        fate_dice_pool=(
            [random.randint(1, 6) for _ in range(6)]
            if normalize_army_rule_faction(str(roster_1.get("faction_id", ""))) == "aeldari"
            or normalize_army_rule_faction(str(roster_2.get("faction_id", ""))) == "aeldari"
            else []
        ),
        fate_dice_player=(
            1 if normalize_army_rule_faction(str(roster_1.get("faction_id", ""))) == "aeldari"
            else 2 if normalize_army_rule_faction(str(roster_2.get("faction_id", ""))) == "aeldari"
            else None
        ),
        blood_tithe_points=0,
        blood_tithe_player=(
            1 if normalize_army_rule_faction(str(roster_1.get("faction_id", ""))) == "world-eaters"
            else 2 if normalize_army_rule_faction(str(roster_2.get("faction_id", ""))) == "world-eaters"
            else None
        ),
        miracle_dice_player=(
            1 if normalize_army_rule_faction(str(roster_1.get("faction_id", ""))) == "adepta-sororitas"
            else 2 if normalize_army_rule_faction(str(roster_2.get("faction_id", ""))) == "adepta-sororitas"
            else None
        ),
        pain_player=(
            1 if normalize_army_rule_faction(str(roster_1.get("faction_id", ""))) == "drukhari"
            else 2 if normalize_army_rule_faction(str(roster_2.get("faction_id", ""))) == "drukhari"
            else None
        ),
    )

    def build_units(roster_dict: dict[str, object], team_id: int) -> list[BoardUnit]:
        entries = roster_dict.get("entries", [])
        if not isinstance(entries, list):
            raise ValueError("Roster 'entries' must be a list.")

        def datasheet_base_size(unit: object, datasheet_id: str) -> float:
            raw = getattr(unit, "raw", {})
            raw = raw if isinstance(raw, dict) else {}
            direct_size = raw.get("base_size", getattr(unit, "base_size", None))
            if isinstance(direct_size, (int, float)) and not isinstance(direct_size, bool):
                if math.isfinite(float(direct_size)) and direct_size > 0:
                    return float(direct_size)

            size_mm = raw.get("base_size_mm")
            if isinstance(size_mm, dict):
                diameter = size_mm.get("diameter")
                if isinstance(diameter, (int, float)) and not isinstance(diameter, bool):
                    if math.isfinite(float(diameter)) and diameter > 0:
                        return float(diameter) / 25.4
            elif isinstance(size_mm, (int, float)) and not isinstance(size_mm, bool):
                if math.isfinite(float(size_mm)) and size_mm > 0:
                    return float(size_mm) / 25.4

            name_and_keywords = " ".join(
                [
                    str(getattr(unit, "name", "")),
                    datasheet_id,
                    *(str(keyword) for keyword in getattr(unit, "keywords", [])),
                    *(str(keyword) for keyword in getattr(unit, "faction_keywords", [])),
                ]
            ).casefold()
            if "titanic" in name_and_keywords or "stompa" in name_and_keywords:
                return 6.0
            if any(
                tank_name in name_and_keywords
                for tank_name in ("land raider", "baneblade", "monolith", "gorkanaut", "morkanaut")
            ):
                return 5.0
            if "dreadnought" in name_and_keywords or "walker" in name_and_keywords:
                return 2.4
            if any(
                vehicle_name in name_and_keywords
                for vehicle_name in ("rhino", "predator", "vehicle")
            ):
                return 3.0
            if any(
                infantry_name in name_and_keywords
                for infantry_name in ("terminator", "gravis", "centurion", "heavy infantry")
            ):
                return 1.6
            if any(
                keyword in name_and_keywords
                for keyword in ("infantry", "swarm", "swarms")
            ):
                return 1.0
            return 1.0

        def weapon_name_key(name: str) -> str:
            return "".join(character for character in name.casefold() if character.isalnum())

        def weapon_profile(
            weapon: object,
            fallback_name: str | None = None,
            profile_index: int = 0,
        ) -> dict[str, Any]:
            weapon_name = getattr(weapon, "name", fallback_name)
            if not isinstance(weapon_name, str):
                raise ValueError("Weapon data must include a name.")

            weapon_data: dict[str, Any] = {
                "name": weapon_name,
                "range": 24,
                "attacks": 1,
                "S": 4,
                "AP": 0,
                "D": 1,
            }
            weapon_data["stats"] = {
                "Range": weapon_data["range"],
                "A": weapon_data["attacks"],
                "BS": "-",
                "WS": "-",
                "S": weapon_data["S"],
                "AP": weapon_data["AP"],
                "D": weapon_data["D"],
            }
            profiles = getattr(weapon, "profiles", [])
            if profiles:
                profile = profiles[profile_index]
                profile_name = profile.get("name")
                if len(profiles) > 1:
                    # Only one profile of a multi-profile weapon fires at a time.
                    weapon_data["profile_index"] = profile_index
                if len(profiles) > 1 and isinstance(profile_name, str) and profile_name:
                    weapon_data["name"] = f"{weapon_name} - {profile_name}"
                weapon_range = profile.get("range")
                if (
                    isinstance(weapon_range, (str, int))
                    and not isinstance(weapon_range, bool)
                    and str(weapon_range).strip() not in {"", "-"}
                ):
                    weapon_data["range"] = weapon_range
                stats = profile.get("stats")
                if isinstance(stats, dict):
                    for stat_key, weapon_key in (
                        ("A", "attacks"),
                        ("BS", "BS"),
                        ("WS", "WS"),
                        ("S", "S"),
                        ("AP", "AP"),
                        ("D", "D"),
                    ):
                        stat_value = stats.get(stat_key)
                        if (
                            isinstance(stat_value, (str, int))
                            and not isinstance(stat_value, bool)
                            and str(stat_value).strip() not in {"", "-"}
                        ):
                            weapon_data[weapon_key] = stat_value
                mortal_wound_value = profile.get("mortal_wounds")
                if (
                    isinstance(mortal_wound_value, (str, int, bool))
                    and not (isinstance(mortal_wound_value, str) and not mortal_wound_value.strip())
                ):
                    weapon_data["mortal_wounds"] = mortal_wound_value
                weapon_data["stats"] = {
                    "Range": weapon_data["range"],
                    "A": weapon_data["attacks"],
                    "BS": weapon_data.get("BS", "-"),
                    "WS": weapon_data.get("WS", "-"),
                    "S": weapon_data["S"],
                    "AP": weapon_data["AP"],
                    "D": weapon_data["D"],
                }
                raw_keywords = profile.get("keywords", profile.get("Keywords", []))
                if isinstance(raw_keywords, list):
                    keywords: list[str] = []
                    for keyword in raw_keywords:
                        if isinstance(keyword, str):
                            keywords.append(keyword)
                        elif isinstance(keyword, dict):
                            keyword_name = dataset_keyword_name(keyword)
                            if keyword_name is None:
                                continue
                            keywords.append(keyword_name)
                    weapon_data["keywords"] = keywords
            return weapon_data

        def weapon_profiles(weapon: object, fallback_name: str | None = None) -> list[dict[str, Any]]:
            profiles = getattr(weapon, "profiles", [])
            if not profiles:
                return [weapon_profile(weapon, fallback_name)]
            return [
                weapon_profile(weapon, fallback_name, profile_index)
                for profile_index in range(len(profiles))
            ]

        units: list[BoardUnit] = []
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                raise ValueError(f"Roster entry at index {index} must be an object.")

            datasheet_id = entry.get("datasheet_id")
            instance_id = entry.get("instance_id")
            size = entry.get("size")
            if not isinstance(datasheet_id, str) or not isinstance(instance_id, str):
                raise ValueError(
                    f"Roster entry at index {index} must include string "
                    "'datasheet_id' and 'instance_id' fields."
                )
            if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
                raise ValueError(
                    f"Roster entry '{instance_id}' must have a positive integer size."
                )

            unit = ds.units.find(datasheet_id)
            if unit is None:
                raise ValueError(f"Unknown datasheet ID '{datasheet_id}'.")
            raw_capacity = getattr(
                unit,
                "transport_capacity",
                getattr(unit, "capacity", 0),
            )
            if not isinstance(raw_capacity, int) or isinstance(raw_capacity, bool):
                raw_capacity = 0
            known_capacity = max(
                (
                    value
                    for transport_name, value in TRANSPORT_CAPACITIES_BY_NAME.items()
                    if (
                        transport_name in unit.name.casefold()
                        or transport_name in datasheet_id.casefold()
                    )
                ),
                default=0,
            )
            capacity = max(
                raw_capacity,
                known_capacity,
            )
            print(
                f'Building {unit.name} - Points: {entry.get("points")}, '
                f'Weapons: {len(unit.weapons)}'
            )

            unit_profile = unit.profile_at(0)
            movement_str = str(unit_profile.get("M", '6"'))
            try:
                movement = float(movement_str.replace('"', "").strip())
            except (TypeError, ValueError):
                movement = 0.0
            wounds_value = unit_profile.get("W")
            try:
                wounds_per_model = int(wounds_value)
            except (TypeError, ValueError) as error:
                raise ValueError(
                    f"Datasheet '{datasheet_id}' has an invalid Wounds characteristic."
                ) from error
            if wounds_per_model <= 0:
                raise ValueError(
                    f"Datasheet '{datasheet_id}' must have a positive Wounds characteristic."
                )
            try:
                toughness = int(unit_profile.get("T", 4))
            except (TypeError, ValueError):
                toughness = 4
            save_value = unit_profile.get("Sv")
            try:
                save = int(str(save_value).strip().rstrip("+"))
            except (TypeError, ValueError) as error:
                raise ValueError(
                    f"Datasheet '{datasheet_id}' has an invalid Save characteristic."
                ) from error
            if save < 2:
                raise ValueError(
                    f"Datasheet '{datasheet_id}' must have a Save characteristic of 2+ or worse."
                )
            leadership_value = unit_profile.get("Ld", 7)
            try:
                leadership = int(str(leadership_value).strip().rstrip("+"))
            except (TypeError, ValueError):
                leadership = 7
            if leadership < 2:
                leadership = 7
            unit_stats = {
                "M": str(unit_profile.get("M", movement_str)).strip().rstrip('"'),
                "T": str(unit_profile.get("T", toughness)),
                "SV": str(unit_profile.get("Sv", save)),
                "W": str(unit_profile.get("W", wounds_per_model)),
                "LD": str(unit_profile.get("Ld", leadership)),
                "OC": str(unit_profile.get("OC", 0)),
            }
            try:
                objective_control = int(str(unit_profile.get("OC", 1)).strip().rstrip("+"))
            except (TypeError, ValueError):
                objective_control = 1
            unit_keywords = list(dict.fromkeys([
                *unit.keywords,
                *unit.faction_keywords,
            ]))
            ability_keywords: list[str] = []
            for ability_collection_name in ("abilities", "core_abilities"):
                ability_collection = getattr(unit, ability_collection_name, [])
                if isinstance(ability_collection, (str, dict)):
                    ability_collection = [ability_collection]
                if not isinstance(ability_collection, (list, tuple, set)):
                    continue
                for ability in ability_collection:
                    ability_data = getattr(ability, "raw", ability)
                    if not isinstance(ability_data, dict):
                        continue
                    effect = ability_data.get("effect")
                    if not isinstance(effect, dict) or effect.get("type") != "unit-keyword":
                        continue
                    ability_name = ability_data.get("name")
                    if not isinstance(ability_name, str):
                        ability_name = getattr(ability, "name", None)
                    if isinstance(ability_name, str):
                        ability_keywords.append(ability_name)
            unit_keywords = list(dict.fromkeys([
                *unit_keywords,
                *ability_keywords,
            ]))
            base_size = datasheet_base_size(unit, datasheet_id)
            if (
                "flayed ones" in unit.name.casefold()
                and not has_infiltrators_keyword(unit_keywords)
            ):
                unit_keywords.append("Infiltrators")
            def defensive_save_value(value: object, minimum: int, maximum: int) -> int | None:
                if isinstance(value, int) and not isinstance(value, bool):
                    return value if minimum <= value <= maximum else None
                if isinstance(value, str):
                    match = re.search(r"\d+", value)
                    if match:
                        parsed = int(match.group())
                        return parsed if minimum <= parsed <= maximum else None
                return None

            invulnerable_save = entry.get("invulnerable_save")
            if invulnerable_save is None:
                for stat_name in ("invuln_sv", "InvSv", "Inv", "Invulnerable Save"):
                    invulnerable_save = defensive_save_value(
                        unit_profile.get(stat_name),
                        2,
                        7,
                    )
                    if invulnerable_save is not None:
                        break
            if invulnerable_save is None:
                for keyword in unit_keywords:
                    invulnerable_match = re.search(
                        r"(?:(\d+)\s*\+\s*(?:invulnerable|invuln)|"
                        r"(?:invulnerable|invuln)(?:\s+save)?\s*\(?\s*(\d+)\s*\+?)",
                        str(keyword),
                        re.IGNORECASE,
                    )
                    if invulnerable_match:
                        value = invulnerable_match.group(1) or invulnerable_match.group(2)
                        invulnerable_save = defensive_save_value(value, 2, 7)
                        if invulnerable_save is not None:
                            break

            feel_no_pain = defensive_save_value(
                entry.get("feel_no_pain"),
                2,
                6,
            )
            if feel_no_pain is None:
                feel_no_pain = defensive_save_value(
                    unit_profile.get("FNP", unit_profile.get("Feel No Pain")),
                    2,
                    6,
                )
            for keyword in unit_keywords:
                fnp_match = re.search(
                    r"(?:feel no pain|fnp)\s*\(?\s*(\d+)\s*\+?",
                    str(keyword),
                    re.IGNORECASE,
                )
                if fnp_match and feel_no_pain is None:
                    feel_no_pain = defensive_save_value(fnp_match.group(1), 2, 6)

            raw_wargear = entry.get("wargear", [])
            if not isinstance(raw_wargear, list):
                raise ValueError(f"Roster entry '{instance_id}' wargear must be a list.")
            selected_wargear: list[tuple[str, list[str], int]] = []
            replaced_weapon_names: set[str] = set()
            for wargear_index, selection in enumerate(raw_wargear):
                if isinstance(selection, str):
                    wargear_name = selection
                    replaced_names: list[str] = []
                elif isinstance(selection, dict):
                    wargear_name = selection.get("name")
                    replaced_value = selection.get("replaced", [])
                    quantity = selection.get("quantity", 1)
                    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
                        raise ValueError(
                            f"Roster entry '{instance_id}' wargear selection "
                            f"{wargear_index} must have a positive integer quantity."
                        )
                    if not isinstance(replaced_value, list) or not all(
                        isinstance(name, str) for name in replaced_value
                    ):
                        raise ValueError(
                            f"Roster entry '{instance_id}' wargear selection "
                            f"{wargear_index} has invalid replaced weapons."
                        )
                    replaced_names = replaced_value
                else:
                    raise ValueError(
                        f"Roster entry '{instance_id}' wargear selection "
                        f"{wargear_index} must be a string or object."
                    )
                if isinstance(selection, str):
                    quantity = 1

                if not isinstance(wargear_name, str) or not wargear_name.strip():
                    raise ValueError(
                        f"Roster entry '{instance_id}' wargear selection "
                        f"{wargear_index} must include a weapon name."
                    )
                selected_wargear.append((wargear_name, replaced_names, quantity))

            available_weapon_names = {
                weapon_name_key(weapon.name) for weapon in unit.weapons
            }
            selected_quantities = {
                weapon_name_key(wargear_name): quantity
                for wargear_name, _, quantity in selected_wargear
                if "+" not in wargear_name
            }
            for wargear_name, _, quantity in selected_wargear:
                if "+" in wargear_name:
                    for component_name in wargear_name.split("+"):
                        if component_name.strip():
                            selected_quantities[weapon_name_key(component_name.strip())] = quantity
            # How many models swapped each default weapon away.
            replaced_model_counts: dict[str, int] = {}
            for _, replaced_names, replaced_quantity in selected_wargear:
                for replaced_name in replaced_names:
                    replacement_key = weapon_name_key(replaced_name)
                    if replacement_key in available_weapon_names:
                        replaced_weapon_names.add(replacement_key)
                        replaced_model_counts[replacement_key] = (
                            replaced_model_counts.get(replacement_key, 0) + replaced_quantity
                        )
                        continue

                    suffix_matches = {
                        weapon_key
                        for weapon_key in available_weapon_names
                        if weapon_key.endswith(replacement_key)
                    }
                    if len(suffix_matches) > 1:
                        raise ValueError(
                            f"Roster entry '{instance_id}' has an ambiguous "
                            f"replacement weapon '{replaced_name}'. Use its full name."
                        )
                    replaced_weapon_names.update(suffix_matches or {replacement_key})
                    for matched_key in suffix_matches or {replacement_key}:
                        replaced_model_counts[matched_key] = (
                            replaced_model_counts.get(matched_key, 0) + replaced_quantity
                        )

            selectable_weapon_names: set[str] = set()
            replaceable_weapon_names: set[str] = set()
            for option in getattr(unit, "wargear_options", []):
                option_data = getattr(option, "raw", option)
                if not isinstance(option_data, dict):
                    continue
                option_replaces = option_data.get("replaces", [])
                if isinstance(option_replaces, list):
                    for weapon_id in option_replaces:
                        weapon = ds.weapons.find(weapon_id) if isinstance(weapon_id, str) else None
                        if weapon is not None:
                            replaceable_weapon_names.add(weapon_name_key(weapon.name))

                choices = option_data.get(
                    "replacement", option_data.get("replacement_choice", [])
                )
                if not isinstance(choices, list):
                    continue
                for choice in choices:
                    choice_ids = choice if isinstance(choice, list) else [choice]
                    for weapon_id in choice_ids:
                        weapon = ds.weapons.find(weapon_id) if isinstance(weapon_id, str) else None
                        if weapon is not None:
                            selectable_weapon_names.add(weapon_name_key(weapon.name))

            unit_weapons_by_name = {
                weapon_name_key(weapon.name): weapon for weapon in unit.weapons
            }
            weapons: list[dict[str, str | int]] = []
            limited_defaults: dict[str, int] = {}
            model_selections: list[list[str]] = []
            seen_weapon_names: set[str] = set()
            for weapon in unit.weapons:
                weapon_key = weapon_name_key(weapon.name)
                # Models that did not swap a default weapon away still carry it.
                models_still_equipped = size - replaced_model_counts.get(weapon_key, 0)
                if (
                    weapon.type not in {"ranged", "melee"}
                    or (weapon_key in replaced_weapon_names and models_still_equipped <= 0)
                    or weapon_key in selected_quantities
                    or (
                        weapon_key in selectable_weapon_names
                        and weapon_key not in replaceable_weapon_names
                    )
                    or weapon_key in seen_weapon_names
                ):
                    continue
                seen_weapon_names.add(weapon_key)
                if weapon_key in replaced_weapon_names:
                    # Limited default weapon: only the models that kept it carry it (05.04).
                    limited_defaults[weapon.name] = models_still_equipped
                    weapons.extend(
                        {**profile, "models_equipped": models_still_equipped}
                        for profile in weapon_profiles(weapon)
                    )
                else:
                    weapons.extend(weapon_profiles(weapon))

            for wargear_name, _, quantity in selected_wargear:
                component_names = [
                    component.strip()
                    for component in wargear_name.split("+")
                    if component.strip()
                ]
                resolved_weapons: list[tuple[object, str]] = []
                for component_name in component_names:
                    component_key = weapon_name_key(component_name)
                    weapon = unit_weapons_by_name.get(component_key)
                    if weapon is None:
                        weapon = ds.weapons.find(component_name)
                    if weapon is None or weapon.type not in {"ranged", "melee"}:
                        raise ValueError(
                            f"Roster entry '{instance_id}' selected unknown weapon '{component_name}'."
                        )
                    resolved_weapons.append((weapon, component_name))
                for _ in range(quantity):
                    # Each copy is carried by one model; "A + B" components share it (05.04).
                    model_selections.append([
                        str(getattr(weapon, "name", None) or component_name)
                        for weapon, component_name in resolved_weapons
                    ])
                for weapon, component_name in resolved_weapons:
                    # Each copy is carried by one model.
                    for _ in range(quantity):
                        weapons.extend(
                            {**profile, "models_equipped": 1}
                            for profile in weapon_profiles(weapon, fallback_name=component_name)
                        )
            attached_to = entry.get("attached_to")
            if attached_to is not None and not isinstance(attached_to, str):
                raise ValueError(
                    f"Roster entry '{instance_id}' has an invalid attached_to value."
                )
            enhancement = entry.get("enhancement")
            if enhancement is not None and not isinstance(enhancement, str):
                raise ValueError(
                    f"Roster entry '{instance_id}' has an invalid enhancement value."
                )
            enhancement_id = entry.get("enhancement_id")
            if enhancement_id is not None and not isinstance(enhancement_id, str):
                raise ValueError(
                    f"Roster entry '{instance_id}' has an invalid enhancement_id value."
                )
            assigned_detachment = entry.get("assigned_detachment")
            if not isinstance(assigned_detachment, str) or not assigned_detachment:
                assigned_detachment = str(roster_dict.get("detachment_id", ""))
            enhancement_effects = enhancement_buffs(
                enhancement,
                enhancement_id=enhancement_id,
                detachment_id=assigned_detachment or None,
                model_count=size,
                dataset=ds,
            )
            if enhancement_effects["save"] is not None:
                save = min(save, enhancement_effects["save"])
                unit_stats["SV"] = str(save)
            if enhancement_effects["invulnerable_save"] is not None:
                invulnerable_save = min(
                    invulnerable_save or 7,
                    enhancement_effects["invulnerable_save"],
                )
            if enhancement_effects["feel_no_pain"] is not None:
                feel_no_pain = min(
                    feel_no_pain or 7,
                    enhancement_effects["feel_no_pain"],
                )
            if invulnerable_save is not None and (
                not isinstance(invulnerable_save, int)
                or isinstance(invulnerable_save, bool)
                or not 2 <= invulnerable_save <= 7
            ):
                raise ValueError(
                    f"Roster entry '{instance_id}' has an invalid invulnerable_save value."
                )

            max_wounds = wounds_per_model * size
            point_tiers = getattr(unit, "points", [])
            default_points = next(
                (
                    tier["cost"]
                    for tier in point_tiers
                    if (
                        isinstance(tier.get("models"), int)
                        and tier["models"] <= size
                        and size <= (tier.get("models_max") or tier["models"])
                    )
                    and isinstance(tier.get("cost"), int)
                ),
                next(
                    (
                        tier["cost"]
                        for tier in point_tiers
                        if isinstance(tier.get("cost"), int)
                    ),
                    0,
                ),
            )
            points_value = entry.get("points", default_points)
            if (
                not isinstance(points_value, int)
                or isinstance(points_value, bool)
                or points_value < 0
            ):
                raise ValueError(
                    f"Roster entry '{instance_id}' must have a non-negative integer points value."
                )
            board_unit = BoardUnit(
                instance_id=instance_id,
                name=unit.name,
                team=team_id,
                faction_id=str(roster_dict.get("faction_id", "")),
                current_wounds=max_wounds,
                max_wounds=max_wounds,
                points=points_value,
                toughness=toughness,
                base_size=base_size,
                x=0.0,
                y=0.0,
                weapons=weapons,
                stats=unit_stats,
                feel_no_pain=feel_no_pain,
                attached_to=attached_to,
                keywords=unit_keywords,
                max_models=size,
                objective_control=objective_control,
                save=save,
                invulnerable_save=invulnerable_save,
                is_deployed=False,
                movement=movement,
                wounds_per_model=wounds_per_model,
                leadership=leadership,
                is_attached_leader=attached_to is not None,
                enhancement=enhancement,
                enhancement_id=enhancement_id,
                attacks_bonus=enhancement_effects["attacks_bonus"],
                enhancement_modifiers=enhancement_effects["modifiers"],
                capacity=capacity,
                has_orders_ability=any(
                    str(getattr(ability, "name", "")).casefold() == "orders"
                    for ability in getattr(unit, "abilities", [])
                ),
            )
            # 05.04: limited weapons belong to specific models, so casualties can remove them.
            assign_model_wargear(board_unit, limited_defaults, model_selections)
            units.append(board_unit)

        return units

    game_state.player_1_units.extend(build_units(roster_1, 1))
    game_state.player_2_units.extend(build_units(roster_2, 2))
    for player_units in (game_state.player_1_units, game_state.player_2_units):
        bodyguard_ids = {
            unit.attached_to for unit in player_units if unit.attached_to is not None
        }
        for unit in player_units:
            unit.is_attached_bodyguard = unit.instance_id in bodyguard_ids
    return game_state