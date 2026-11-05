from dataclasses import dataclass, field
import math
import random
import re
from typing import Any

from wh40kdc import Dataset


MISSION_DATA = {
    "primary": {
        "take-and-hold": {
            "name": "Take and Hold",
            "desc": (
                "At the end of your Command phase, score 5 VP if you control at "
                "least one objective, and 5 VP more if you control more objectives "
                "than your opponent."
            ),
        },
        "priority-targets": {
            "name": "Priority Targets",
            "desc": (
                "Select two objective markers in No Man's Land as Priority Targets. "
                "Score primary VP for holding objectives during your Command phase, "
                "then score bonus VP at battle end for each Priority Target you control."
            ),
        },
        "purge-the-foe": {
            "name": "Purge the Foe",
            "desc": (
                "Score VP for destroying enemy units during your turn and for "
                "destroying more enemy units than your opponent during a battle round."
            ),
        },
    },
    "secondary": {
        "assassination": {
            "name": "Assassination",
            "desc": (
                "Score 4 VP each time an enemy Character model is destroyed, and "
                "an additional 4 VP at battle end if the enemy Warlord was destroyed."
            ),
        },
        "bring-it-down": {
            "name": "Bring it Down",
            "desc": (
                "Score 2 VP for each enemy Monster or Vehicle model destroyed, or "
                "4 VP if it had a Wounds characteristic of 10 or more."
            ),
        },
        "cull-the-horde": {
            "name": "Cull the Horde",
            "desc": (
                "Score 5 VP each time you destroy an enemy unit that started the "
                "battle with 20 or more models."
            ),
        },
    },
}

TRANSPORT_CAPACITIES_BY_NAME = {
    "rhino": 10,
    "trukk": 12,
}

FACTION_RULES = {
    "adeptus-astartes": {
        "name": "Combat Doctrines",
        "desc": (
            "At the start of your Command phase, select one Doctrine: Assault "
            "(Advance + Charge), Devastator (Advance + Shoot), or Tactical "
            "(Fall Back + Shoot + Charge)."
        ),
    },
    "orks": {
        "name": "WAAAGH!",
        "desc": "Once per battle...",
    },
    "necrons": {
        "name": "Reanimation Protocols",
        "desc": "Heal D3 wounds at the end of the Command phase.",
    },
}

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
        "Dawn of War": [(450, 150), (450, 330), (450, 510)],
        "Hammer and Anvil": [(150, 330), (450, 330), (750, 330)],
        "Search and Destroy": [(250, 200), (450, 330), (650, 460)],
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
class BoardUnit:
    instance_id: str
    name: str
    team: int
    current_wounds: int
    max_wounds: int
    x: float = 0.0
    y: float = 0.0
    weapons: list[dict[str, Any]] = field(default_factory=list)
    stats: dict[str, str | int] = field(default_factory=dict)
    feel_no_pain: int | None = None
    attached_to: str | None = None
    keywords: list[str] = field(default_factory=list)
    toughness: int = 4
    model_count: int = 1
    save: int = 3
    invulnerable_save: int | None = None
    is_in_melee: bool = False
    is_deployed: bool = False
    is_in_reserves: bool = False
    is_embarked: bool = False
    capacity: int = 0
    embarked_units: list[str] = field(default_factory=list)
    movement: float = 6.0
    wounds_per_model: int = 1
    leadership: int = 7
    is_attached_leader: bool = False
    is_attached_bodyguard: bool = False
    is_battle_shocked: bool = False
    has_charged: bool = False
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
    player_1_units: list[BoardUnit] = field(default_factory=list)
    player_2_units: list[BoardUnit] = field(default_factory=list)
    player_1_vp: int = 0
    player_2_vp: int = 0
    player_1_cp: int = 0
    player_2_cp: int = 0
    deployment_map: str = "Dawn of War"
    primary_mission: str = "Take and Hold"
    player_1_zone: dict[str, int] = field(
        default_factory=lambda: get_deployment_zones("Dawn of War")[0]
    )
    player_2_zone: dict[str, int] = field(
        default_factory=lambda: get_deployment_zones("Dawn of War")[1]
    )
    objectives: list[dict[str, float | int]] = field(
        default_factory=lambda: [
            {"id": 1, "x": 45.0, "y": 15.0, "controlled_by": 0},
            {"id": 2, "x": 45.0, "y": 33.0, "controlled_by": 0},
            {"id": 3, "x": 45.0, "y": 51.0, "controlled_by": 0},
        ]
    )
    primary_scored: list[str] = field(default_factory=list)
    player_1_secondaries: list[str] = field(default_factory=list)
    terrain: list[Terrain] = field(default_factory=list)
    fight_active_player: int = 1
    fight_available_unit_ids: list[str] = field(default_factory=list)
    winner: str | None = None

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
            self.player_1_cp += 1
        elif player == 2:
            self.player_2_cp += 1
        else:
            raise ValueError("Command Points can only be granted to player 1 or 2.")

    def check_battle_shock(self) -> bool:
        return check_battle_shock(self)

    def trigger_reanimation(self) -> list[dict[str, str | int]]:
        results: list[dict[str, str | int]] = []
        for unit in [*self.player_1_units, *self.player_2_units]:
            has_reanimation_rule = any(
                "reanimation protocols" in keyword.casefold()
                or "necron" in keyword.casefold()
                for keyword in unit.keywords
            )
            if not has_reanimation_rule or unit.current_wounds >= unit.max_wounds:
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


def check_line_of_sight(
    attacker: BoardUnit,
    target: BoardUnit,
    terrain_list: list[Terrain],
) -> bool:
    target_points = (
        (target.x, target.y),
        (target.x - 15, target.y - 15),
        (target.x + 15, target.y + 15),
    )
    blocking_terrain = [terrain for terrain in terrain_list if terrain.blocks_los]
    for terrain in blocking_terrain:
        if terrain.width < 0 or terrain.depth < 0:
            raise ValueError(f"Terrain '{terrain.id}' must have non-negative dimensions.")

    def line_blockers(end_x: float, end_y: float) -> list[Terrain]:
        start_x, start_y = attacker.x, attacker.y
        delta_x = (end_x - start_x) * 0.9
        delta_y = (end_y - start_y) * 0.9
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
            left = terrain.x + inset_x
            right = terrain.x + terrain.width - inset_x
            top = terrain.y + inset_y
            bottom = terrain.y + terrain.depth - inset_y
            lower_bound, upper_bound = 0.0, 1.0
            for origin, direction, minimum, maximum in (
                (start_x, delta_x, left, right),
                (start_y, delta_y, top, bottom),
            ):
                if direction == 0:
                    if origin < minimum or origin > maximum:
                        upper_bound = -1.0
                        break
                    continue

                entry = (minimum - origin) / direction
                exit = (maximum - origin) / direction
                if entry > exit:
                    entry, exit = exit, entry
                lower_bound = max(lower_bound, entry)
                upper_bound = min(upper_bound, exit)
                if lower_bound > upper_bound:
                    break

            if lower_bound <= upper_bound:
                blockers.append(terrain)

        return blockers

    blocked_terrain: dict[str, Terrain] = {}
    for point_x, point_y in target_points:
        blockers = line_blockers(point_x, point_y)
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
    start_x = (unit.x if origin_x is None else origin_x) + 4
    start_y = (unit.y if origin_y is None else origin_y) + 4
    end_x = destination_x + 4
    end_y = destination_y + 4
    unit_keywords = {keyword.upper() for keyword in unit.keywords}
    can_breach = (
        bool(unit_keywords & {"INFANTRY", "BEASTS"})
        and not bool(unit_keywords & {"VEHICLE", "MONSTER"})
    )

    def contains(terrain: Terrain, x: float, y: float) -> bool:
        return (
            terrain.x <= x <= terrain.x + terrain.width
            and terrain.y <= y <= terrain.y + terrain.depth
        )

    def intersects(terrain: Terrain) -> bool:
        lower = 0.0
        upper = 1.0
        for start, delta, minimum, maximum in (
            (start_x, end_x - start_x, terrain.x, terrain.x + terrain.width),
            (start_y, end_y - start_y, terrain.y, terrain.y + terrain.depth),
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

    for terrain in terrain_list:
        start_inside = contains(terrain, start_x, start_y)
        destination_inside = contains(terrain, end_x, end_y)
        if not intersects(terrain) or (start_inside and not destination_inside):
            continue
        if terrain.breachable and can_breach:
            continue
        return terrain
    return None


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
) -> dict[str, bool | list[int] | int]:
    if distance < 0:
        raise ValueError("Charge distance cannot be negative.")
    rolls = [random.randint(1, 6), random.randint(1, 6)]
    total = sum(rolls)
    return {
        "success": total >= distance,
        "rolls": rolls,
        "total": total,
    }


def get_heroic_intervention_candidates(
    game_state: GameState,
    charged_unit: BoardUnit,
    charging_unit: BoardUnit | None = None,
) -> list[BoardUnit]:
    defender_cp = (
        game_state.player_1_cp if charged_unit.team == 1 else game_state.player_2_cp
    )
    if defender_cp < 1:
        return []

    defending_units = (
        game_state.player_1_units
        if charged_unit.team == 1
        else game_state.player_2_units
    )
    return [
        unit
        for unit in defending_units
        if unit.current_wounds > 0
        and unit.is_deployed
        and not unit.is_embarked
        and any("CHARACTER" in keyword.upper() for keyword in unit.keywords)
        and math.hypot(
            unit.x - (charging_unit or charged_unit).x,
            unit.y - (charging_unit or charged_unit).y,
        ) <= 6
        and (
            charging_unit is None
            or math.hypot(unit.x - charging_unit.x, unit.y - charging_unit.y) > 1
        )
    ]


def apply_heroic_intervention(
    game_state: GameState,
    character: BoardUnit,
    charged_unit: BoardUnit,
    charging_unit: BoardUnit,
) -> None:
    if character.team != charged_unit.team or character.team == charging_unit.team:
        raise ValueError("Heroic Intervention must be made by the defending player.")
    if math.hypot(
        charged_unit.x - charging_unit.x,
        charged_unit.y - charging_unit.y,
    ) > 1:
        raise ValueError("The charged unit is not within Engagement Range.")
    if character not in get_heroic_intervention_candidates(
        game_state,
        charged_unit,
        charging_unit,
    ):
        raise ValueError("This Character is not eligible for Heroic Intervention.")

    dx = charging_unit.x - charged_unit.x
    dy = charging_unit.y - charged_unit.y
    separation = math.hypot(dx, dy)
    if separation == 0:
        dx, dy, separation = 1, 0, 1
    character.x = charging_unit.x + dx / separation
    character.y = charging_unit.y + dy / separation
    character.has_charged = True
    character.is_in_melee = True
    charging_unit.is_in_melee = True
    if character.team == 1:
        game_state.player_1_cp -= 1
    else:
        game_state.player_2_cp -= 1


def refresh_fight_activations(
    game_state: GameState,
    preferred_player: int | None = None,
) -> None:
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
            and ((unit.x - enemy.x) ** 2 + (unit.y - enemy.y) ** 2) ** 0.5 <= 1
            for enemy in units
        )
        unit.is_in_melee = engaged
        if engaged and not unit.has_fought:
            engaged_units.append(unit)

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
    if unit_id not in game_state.fight_available_unit_ids:
        raise ValueError("Unit is not eligible to fight right now.")
    units = [*game_state.player_1_units, *game_state.player_2_units]
    unit = next(unit for unit in units if unit.instance_id == unit_id)
    if unit.team != game_state.fight_active_player:
        raise ValueError("Select an eligible unit for the active fight player.")

    unit.has_fought = True
    refresh_fight_activations(game_state, preferred_player=3 - unit.team)


def check_battle_shock(unit: BoardUnit) -> bool:
    if unit.max_wounds <= 0:
        raise ValueError("A unit must have positive maximum wounds to test Battle-shock.")
    if unit.current_wounds <= 0 or unit.current_wounds * 2 >= unit.max_wounds:
        return unit.is_battle_shocked

    leadership = max(2, unit.leadership)
    test_result = random.randint(1, 6) + random.randint(1, 6)
    unit.is_battle_shocked = test_result < leadership
    return unit.is_battle_shocked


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
        models_by_player = [0, 0, 0]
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
                models_by_player[unit.team] += unit.model_count

        controller = (
            1 if models_by_player[1] > models_by_player[2]
            else 2 if models_by_player[2] > models_by_player[1]
            else 0
        )
        if controller == active_player:
            controlled_objectives += 1
        updated_objectives.append({**objective, "controlled_by": controller})

    game_state.objectives = updated_objectives
    score = controlled_objectives * 5
    if active_player == 1:
        game_state.player_1_vp += score
    else:
        game_state.player_2_vp += score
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
    target.model_count = math.ceil(
        target.current_wounds / max(1, target.wounds_per_model)
    )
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
) -> dict[str, Any]:
    if attacker.team == target.team:
        raise ValueError("Grenades must target an enemy unit.")
    if attacker.current_wounds <= 0 or target.current_wounds <= 0:
        raise ValueError("Destroyed units cannot use or be targeted by Grenades.")
    if math.hypot(attacker.x - target.x, attacker.y - target.y) > range_inches:
        raise ValueError("The target unit is outside Grenade range (8 inches).")

    rolls = [random.randint(1, 6) for _ in range(target.model_count)]
    mortal_wounds = sum(roll == 6 for roll in rolls)
    mortal_result = calculate_mortal_wounds(target, mortal_wounds)
    return {
        "rolls": rolls,
        "mortal_wounds": mortal_wounds,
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


def enhancement_buffs(name: str | None) -> dict[str, Any]:
    normalized_name = normalized_enhancement_name(name)
    if normalized_name == "artificerarmour":
        return {
            "save": 2,
            "invulnerable_save": None,
            "feel_no_pain": None,
            "attacks_bonus": 0,
            "modifiers": ["2+ Armor Save (Artificer Armour)"],
        }
    if normalized_name == "sempiternalweave":
        return {
            "save": None,
            "invulnerable_save": 4,
            "feel_no_pain": None,
            "attacks_bonus": 0,
            "modifiers": ["4+ Invulnerable Save (Sempiternal Weave)"],
        }
    if normalized_name == "thehonourvehement":
        return {
            "save": None,
            "invulnerable_save": None,
            "feel_no_pain": None,
            "attacks_bonus": 1,
            "modifiers": ["+1 Attack (The Honour Vehement)"],
        }
    return {
        "save": None,
        "invulnerable_save": None,
        "feel_no_pain": None,
        "attacks_bonus": 0,
        "modifiers": [],
    }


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


def calculate_shooting(
    attacker: BoardUnit,
    target: BoardUnit,
    weapon: dict[str, Any],
    overwatch: bool = False,
    attached_leader: BoardUnit | None = None,
    detachment_id: str = "none",
    has_attached_character: bool = False,
    waaagh_active: bool = False,
) -> dict[str, Any]:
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
        mortal_result = calculate_mortal_wounds(target, mortal_wounds)
        return {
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
    if attacker.model_count < 1:
        raise ValueError("Attacking model count must be at least 1.")
    is_ork_attacker = is_ork_unit(attacker)
    waaagh_buff_active = waaagh_active and is_ork_attacker
    enhancement = enhancement_buffs(attacker.enhancement)
    attack_bonus = max(attacker.attacks_bonus, enhancement["attacks_bonus"])
    if waaagh_buff_active:
        weapon_attacks += 1
    weapon_attacks += attack_bonus
    is_melee = str(weapon.get("range", "")).casefold() == "melee"
    rapid_fire_range = re.search(r"\d+(?:\.\d+)?", str(weapon.get("range", "")))
    rapid_fire_active = False
    if rapid_fire and not is_melee and rapid_fire_range:
        weapon_range = float(rapid_fire_range.group())
        distance = ((attacker.x - target.x) ** 2 + (attacker.y - target.y) ** 2) ** 0.5
        rapid_fire_active = distance <= weapon_range / 2
        if rapid_fire_active:
            weapon_attacks += rapid_fire
    total_attacks = int(weapon_attacks) * attacker.model_count
    if total_attacks > 100:
        raise ValueError("Total weapon attacks must not exceed 100 dice.")

    hit_skill = characteristic(
        weapon.get("WS" if is_melee else "BS"),
        characteristic(weapon.get("BS"), 3),
    )
    modifiers: list[str] = []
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
    hit_skill = max(2, hit_skill - min(1, hit_bonus))
    strength = characteristic(weapon.get("S"), 4) + int(waaagh_buff_active)
    toughness = max(1, target.toughness)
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

    hit_rolls = [random.randint(1, 6) for _ in range(total_attacks)]
    hit_results = [
        roll == 6 if overwatch else roll >= hit_skill
        for roll in hit_rolls
    ]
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
            random.randint(1, 6) if roll < wound_target else roll
            for roll in wound_rolls
        ]
    wound_results = [roll >= wound_target for roll in wound_rolls]
    devastating_wound_count = (
        sum(roll == 6 and succeeded for roll, succeeded in zip(wound_rolls, wound_results))
        if devastating_wounds
        else 0
    )
    wounds = lethal_wounds + sum(wound_results)
    armor_save = max(2, min(7, characteristic(target.save, 3)))
    ap_match = re.search(r"-?\d+", str(weapon.get("AP", 0)))
    if ap_match:
        armor_save = max(2, min(7, armor_save - int(ap_match.group())))
    effective_invulnerable_save = target.invulnerable_save
    if waaagh_active and is_ork_unit(target) and effective_invulnerable_save is None:
        effective_invulnerable_save = 5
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
    damage_per_wound = max(1, characteristic(damage_expression, 1))
    damage_rolls: list[int | None] = []
    damage_values: list[int] = []
    mortal_wound_dice: list[int] = []
    mortal_damage_values: list[int] = []
    for _ in range(devastating_wound_count):
        individual_rolls: list[int] = []
        mortal_damage_values.append(roll_damage(damage_expression, individual_rolls))
        mortal_wound_dice.extend(individual_rolls)
    for saved in save_results:
        if saved:
            damage_rolls.append(None)
            damage_values.append(0)
            continue
        individual_rolls: list[int] = []
        damage_value = roll_damage(damage_expression, individual_rolls)
        damage_rolls.append(sum(individual_rolls) if individual_rolls else None)
        damage_values.append(damage_value)
    mortal_wounds = sum(mortal_damage_values)
    mortal_result = calculate_mortal_wounds(target, mortal_wounds)
    (
        normal_damage,
        applied_damage_values,
        normal_fnp_rolls,
        normal_fnp_results,
    ) = apply_damage_by_model_with_fnp(target, damage_values)
    damage = mortal_result["damage"] + normal_damage
    target_current_wounds = target.current_wounds - normal_damage
    target.model_count = math.ceil(
        target_current_wounds / max(1, target.wounds_per_model)
    )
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
        "fnp_rolls": mortal_result["fnp_rolls"] + normal_fnp_rolls,
        "fnp_results": mortal_result["fnp_results"] + normal_fnp_results,
        "fnp_target": mortal_result["fnp_target"],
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
) -> dict[str, int | str | list[int] | list[bool] | list[str]]:
    melee_weapon = {**weapon, "range": "Melee"}
    return calculate_shooting(
        attacker,
        target,
        melee_weapon,
        attached_leader=attached_leader,
        detachment_id=detachment_id,
        has_attached_character=has_attached_character,
        waaagh_active=waaagh_active,
    )


def create_game_from_rosters(
    roster_1: dict[str, object],
    roster_2: dict[str, object],
    deployment_map: str = "Dawn of War",
) -> GameState:
    ds = Dataset.embedded()
    player_one_zone, player_two_zone = get_deployment_zones(deployment_map)
    if deployment_map == "Dawn of War":
        objectives = [
            {"id": 1, "x": 45.0, "y": 15.0, "controlled_by": 0},
            {"id": 2, "x": 45.0, "y": 33.0, "controlled_by": 0},
            {"id": 3, "x": 45.0, "y": 51.0, "controlled_by": 0},
        ]
        terrain = [
            Terrain("western-ruin", 25.0, 22.0, 16.0, 14.0, True, "ruin", height=3),
            Terrain("eastern-ruin", 49.0, 30.0, 16.0, 14.0, True, "ruin", height=3),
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
        objectives = [
            {"id": 1, "x": 15.0, "y": 33.0, "controlled_by": 0},
            {"id": 2, "x": 45.0, "y": 33.0, "controlled_by": 0},
            {"id": 3, "x": 75.0, "y": 33.0, "controlled_by": 0},
        ]
        terrain = [
            Terrain("central-ruin", 35.0, 25.0, 20.0, 16.0, True, "ruin", height=3),
            Terrain("top-forest", 39.0, 2.0, 12.0, 8.0, False, "forest"),
            Terrain("bottom-forest", 39.0, 56.0, 12.0, 8.0, False, "forest"),
        ]
    elif deployment_map == "Search and Destroy":
        objectives = [
            {"id": 1, "x": 25.0, "y": 20.0, "controlled_by": 0},
            {"id": 2, "x": 45.0, "y": 33.0, "controlled_by": 0},
            {"id": 3, "x": 65.0, "y": 46.0, "controlled_by": 0},
        ]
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
    )

    def build_units(roster_dict: dict[str, object], team_id: int) -> list[BoardUnit]:
        entries = roster_dict.get("entries", [])
        if not isinstance(entries, list):
            raise ValueError("Roster 'entries' must be a list.")

        def weapon_name_key(name: str) -> str:
            return "".join(character for character in name.casefold() if character.isalnum())

        def weapon_profile(weapon: object, fallback_name: str | None = None) -> dict[str, Any]:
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
                profile = profiles[0]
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
                            keyword_name = keyword.get("name", keyword.get("keyword_id"))
                            if not isinstance(keyword_name, str):
                                continue
                            keyword_name = keyword_name.replace("-", " ").title()
                            parameters = keyword.get("parameters", {})
                            value = parameters.get("value") if isinstance(parameters, dict) else None
                            if isinstance(value, (str, int)) and not isinstance(value, bool):
                                keyword_name = f"{keyword_name} {value}"
                            keywords.append(keyword_name)
                    weapon_data["keywords"] = keywords
            return weapon_data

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
                for stat_name in ("InvSv", "Inv", "Invulnerable Save"):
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
            selected_wargear: list[tuple[str, list[str]]] = []
            replaced_weapon_names: set[str] = set()
            for wargear_index, selection in enumerate(raw_wargear):
                if isinstance(selection, str):
                    wargear_name = selection
                    replaced_names: list[str] = []
                elif isinstance(selection, dict):
                    wargear_name = selection.get("name")
                    replaced_value = selection.get("replaced", [])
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

                if not isinstance(wargear_name, str) or not wargear_name.strip():
                    raise ValueError(
                        f"Roster entry '{instance_id}' wargear selection "
                        f"{wargear_index} must include a weapon name."
                    )
                selected_wargear.append((wargear_name, replaced_names))

            available_weapon_names = {
                weapon_name_key(weapon.name) for weapon in unit.weapons
            }
            for _, replaced_names in selected_wargear:
                for replaced_name in replaced_names:
                    replacement_key = weapon_name_key(replaced_name)
                    if replacement_key in available_weapon_names:
                        replaced_weapon_names.add(replacement_key)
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
            seen_weapon_names: set[str] = set()
            for weapon in unit.weapons:
                weapon_key = weapon_name_key(weapon.name)
                if (
                    weapon.type not in {"ranged", "melee"}
                    or weapon_key in replaced_weapon_names
                    or (
                        weapon_key in selectable_weapon_names
                        and weapon_key not in replaceable_weapon_names
                    )
                    or weapon_key in seen_weapon_names
                ):
                    continue
                seen_weapon_names.add(weapon_key)
                weapons.append(weapon_profile(weapon))

            for wargear_name, _ in selected_wargear:
                weapon_key = weapon_name_key(wargear_name)
                weapon = unit_weapons_by_name.get(weapon_key)
                if weapon is None:
                    weapon = ds.weapons.find(wargear_name)
                if weapon is not None and weapon.type not in {"ranged", "melee"}:
                    weapon = None
                output_name = weapon.name if weapon is not None else wargear_name
                weapon_key = weapon_name_key(output_name)
                if weapon_key in seen_weapon_names:
                    continue
                seen_weapon_names.add(weapon_key)
                weapons.append(
                    weapon_profile(weapon, fallback_name=wargear_name)
                    if weapon is not None
                    else {
                        "name": wargear_name,
                        "range": 24,
                        "attacks": 1,
                        "S": 4,
                        "AP": 0,
                        "D": 1,
                        "stats": {
                            "Range": 24,
                            "A": 1,
                            "BS": "-",
                            "WS": "-",
                            "S": 4,
                            "AP": 0,
                            "D": 1,
                        },
                    }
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
            enhancement_effects = enhancement_buffs(enhancement)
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
            units.append(
                BoardUnit(
                    instance_id=instance_id,
                    name=unit.name,
                    team=team_id,
                    current_wounds=max_wounds,
                    max_wounds=max_wounds,
                    points=points_value,
                    toughness=toughness,
                    x=0.0,
                    y=0.0,
                    weapons=weapons,
                    stats=unit_stats,
                    feel_no_pain=feel_no_pain,
                    attached_to=attached_to,
                    keywords=unit_keywords,
                    model_count=size,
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
                )
            )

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