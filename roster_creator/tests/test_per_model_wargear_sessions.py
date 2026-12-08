"""Per-model wargear through the real game session endpoints (11e 05.04).

A limited weapon (`models_equipped`) fires once per *living model that carries it*, so the
defender's casualty choice decides which special weapon is lost and a lone survivor cannot
fire a weapon it does not carry.
"""

from unittest.mock import patch

import pytest
from fastapi import HTTPException

from roster_creator.api import ACTIVE_GAMES
from roster_creator.engine.state import BoardUnit
from test_shooting_volley import act, clear_games, make_unit, new_game  # noqa: F401 (autouse fixture)

RIFLE = {"name": "Bolt rifle", "range": "24\"", "A": "2", "BS": "3+", "S": "4", "AP": "-1", "D": "1",
         "keywords": [], "models_equipped": 4}
PLASMA = {"name": "Plasma gun", "range": "24\"", "A": "1", "BS": "3+", "S": "7", "AP": "-2", "D": "2",
          "keywords": [], "models_equipped": 1}
GUN = {"name": "Gun", "range": "24\"", "A": "6", "BS": "3+", "S": "4", "AP": "0", "D": "1", "keywords": []}
HIT = 5      # every die succeeds / fails the 6+ save of the target
MISS = 1


def squad(*weapons: dict, count: int = 5, wargear: dict[int, list[str]] | None = None,
          instance_id: str = "squad", team: int = 1, x: float = 10) -> BoardUnit:
    """A squad of `count` one-wound models; `wargear` maps model index -> limited weapon names."""
    unit = make_unit(instance_id, team, x=x, current_wounds=count, max_wounds=count, max_models=count,
                     model_count=count, weapons=[dict(weapon) for weapon in weapons])
    for index, names in (wargear or {}).items():
        unit.models[index].wargear = list(names)
    return unit


def special_squad(count: int = 5) -> BoardUnit:
    """Models 0-3 carry the Bolt rifle, model 4 carries the Plasma gun."""
    wargear = {index: ["Bolt rifle"] for index in range(count - 1)}
    wargear[count - 1] = ["Plasma gun"]
    return squad(RIFLE, PLASMA, count=count, wargear=wargear)


def stored(game_id: str) -> dict:
    return ACTIVE_GAMES.get(game_id).state


def unit_by_id(game_id: str, unit_id: str) -> dict | None:
    state = stored(game_id)
    return next((unit for unit in [*state["player_1_units"], *state["player_2_units"]]
                 if unit["instance_id"] == unit_id), None)


def living(unit: dict) -> list[dict]:
    return [model for model in unit["models"] if model["wounds"] > 0]


def volley(game_id: str, attacker_id: str = "squad", target_id: str = "enemy", roll: int = MISS) -> dict:
    """Shoot with every weapon through the real endpoint and return the per-weapon results by name."""
    with patch("roster_creator.engine.state.random.randint", return_value=roll):
        result = act(game_id, "shoot", attacker_id=attacker_id, target_id=target_id)["combat_result"]
    return {weapon["weapon_name"]: weapon for weapon in result["weapon_results"]}


def resolve_pending(game_id: str, roll: int) -> dict:
    """Step the pending attack through hit/wound/save with a fixed die and apply the damage."""
    with patch("roster_creator.engine.state.random.randint", return_value=roll):
        act(game_id, "combat-step")
        act(game_id, "combat-step")
    return act(game_id, "apply-damage")


# --- (a) a mixed squad fires each limited weapon from its carriers ------------------

def test_a_five_model_squad_fires_the_plasma_gun_from_one_model_and_the_rifle_from_four():
    game_id = new_game(special_squad())

    weapons = volley(game_id)

    assert len(weapons["Plasma gun"]["hit_rolls"]) == 1       # 1 carrier x A1
    assert len(weapons["Bolt rifle"]["hit_rolls"]) == 8       # 4 carriers x A2


def test_per_model_wargear_is_part_of_the_stored_game_state():
    game_id = new_game(special_squad())

    models = unit_by_id(game_id, "squad")["models"]

    assert [model["wargear"] for model in models] == [["Bolt rifle"]] * 4 + [["Plasma gun"]]


def test_the_carrier_is_what_counts_not_the_models_equipped_number():
    # Plasma gun carried by two models although `models_equipped` says 1: the models decide.
    unit = squad(RIFLE, PLASMA, wargear={0: ["Bolt rifle", "Plasma gun"], 1: ["Bolt rifle", "Plasma gun"],
                                         2: ["Bolt rifle"], 3: ["Bolt rifle"]})
    game_id = new_game(unit)

    weapons = volley(game_id)

    assert len(weapons["Plasma gun"]["hit_rolls"]) == 2
    assert len(weapons["Bolt rifle"]["hit_rolls"]) == 8


# --- (b) the defender removes the plasma model ------------------------------------

def hit_the_squad(game_id: str, plasma_model_id: str | None, damage: int = 1) -> None:
    """Team 2 shoots the squad; the squad's owner may first choose the casualty."""
    stored(game_id)["active_player"] = 2
    enemy = unit_by_id(game_id, "enemy")
    enemy["weapons"] = [{**GUN, "A": str(damage)}]
    with patch("roster_creator.engine.state.random.randint", return_value=HIT):
        act(game_id, "shoot", attacker_id="enemy", target_id="squad")
    if plasma_model_id is not None:
        act(game_id, "set-casualty-order", unit_id="squad", model_ids=[plasma_model_id])
    outcome = resolve_pending(game_id, roll=HIT)
    assert outcome["damage_applied"] == damage
    stored(game_id)["active_player"] = 1


def test_removing_the_plasma_model_stops_the_plasma_gun_firing():
    game_id = new_game(special_squad(), squad(GUN, instance_id="enemy", team=2, x=20, count=1))
    plasma_model = unit_by_id(game_id, "squad")["models"][4]["model_id"]

    hit_the_squad(game_id, plasma_model)

    survivors = living(unit_by_id(game_id, "squad"))
    assert len(survivors) == 4
    assert plasma_model not in {model["model_id"] for model in survivors}

    weapons = volley(game_id)
    assert "Plasma gun" not in weapons or weapons["Plasma gun"]["hit_rolls"] == []
    assert len(weapons["Bolt rifle"]["hit_rolls"]) == 8


def test_removing_a_rifle_model_keeps_the_plasma_gun_firing():
    game_id = new_game(special_squad(), squad(GUN, instance_id="enemy", team=2, x=20, count=1))
    rifle_model = unit_by_id(game_id, "squad")["models"][0]["model_id"]

    hit_the_squad(game_id, rifle_model)

    weapons = volley(game_id)
    assert len(weapons["Plasma gun"]["hit_rolls"]) == 1
    assert len(weapons["Bolt rifle"]["hit_rolls"]) == 6       # 3 remaining carriers x A2


def test_without_a_casualty_choice_firing_still_follows_the_surviving_carriers():
    # No set-casualty-order call: whichever model the engine removes by default, the volley must
    # match the carriers that are left alive, not a bare model count.
    game_id = new_game(special_squad(), squad(GUN, instance_id="enemy", team=2, x=20, count=1))

    hit_the_squad(game_id, None)

    survivors = living(unit_by_id(game_id, "squad"))
    assert len(survivors) == 4
    plasma_carriers = sum("Plasma gun" in model["wargear"] for model in survivors)
    rifle_carriers = sum("Bolt rifle" in model["wargear"] for model in survivors)
    weapons = volley(game_id)
    assert len(weapons.get("Plasma gun", {"hit_rolls": []})["hit_rolls"]) == plasma_carriers
    assert len(weapons.get("Bolt rifle", {"hit_rolls": []})["hit_rolls"]) == 2 * rifle_carriers


# --- (c) a lone survivor fires only what it carries --------------------------------

def test_a_lone_bolt_rifle_survivor_fires_only_the_bolt_rifle():
    unit = special_squad()
    for model in unit.models[1:]:
        model.wounds = 0
    unit.current_wounds = 1
    unit.model_count = 1
    game_id = new_game(unit)

    weapons = volley(game_id)

    assert len(weapons["Bolt rifle"]["hit_rolls"]) == 2       # one carrier x A2
    assert "Plasma gun" not in weapons or weapons["Plasma gun"]["hit_rolls"] == []


def test_a_lone_plasma_survivor_fires_only_the_plasma_gun():
    unit = special_squad()
    for model in unit.models[:4]:
        model.wounds = 0
    unit.current_wounds = 1
    unit.model_count = 1
    game_id = new_game(unit)

    weapons = volley(game_id)

    assert len(weapons["Plasma gun"]["hit_rolls"]) == 1
    assert "Bolt rifle" not in weapons or weapons["Bolt rifle"]["hit_rolls"] == []


def test_a_unit_whose_only_carrier_is_dead_cannot_shoot_that_weapon_at_all():
    unit = squad(PLASMA, count=2, wargear={0: ["Plasma gun"]})
    unit.models[0].wounds = 0
    unit.current_wounds = 1
    unit.model_count = 1
    game_id = new_game(unit)

    with pytest.raises(HTTPException) as error:
        act(game_id, "shoot", attacker_id="squad", target_id="enemy")

    assert error.value.status_code == 422
    assert "no ranged weapons" in error.value.detail


# --- (d) legacy units keep min(models_equipped, living) ---------------------------

def test_a_legacy_unit_without_model_wargear_fires_min_of_models_equipped_and_living():
    unit = squad(RIFLE, PLASMA)
    assert all(model.wargear == [] for model in unit.models)
    game_id = new_game(unit)

    weapons = volley(game_id)

    assert len(weapons["Bolt rifle"]["hit_rolls"]) == 8       # min(4, 5 living) x A2
    assert len(weapons["Plasma gun"]["hit_rolls"]) == 1       # min(1, 5 living) x A1


def test_a_legacy_unit_with_fewer_living_models_than_models_equipped_fires_the_living_count():
    unit = squad(RIFLE, PLASMA)
    for model in unit.models[2:]:
        model.wounds = 0
    unit.current_wounds = 2
    unit.model_count = 2
    game_id = new_game(unit)

    weapons = volley(game_id)

    assert len(weapons["Bolt rifle"]["hit_rolls"]) == 4       # min(4, 2 living) x A2
    assert len(weapons["Plasma gun"]["hit_rolls"]) == 1       # min(1, 2 living) x A1


def test_a_legacy_unit_loses_firing_models_with_casualties_through_the_endpoints():
    game_id = new_game(squad(RIFLE, PLASMA), squad(GUN, instance_id="enemy", team=2, x=20, count=1))

    hit_the_squad(game_id, None, damage=3)

    assert len(living(unit_by_id(game_id, "squad"))) == 2
    weapons = volley(game_id)
    assert len(weapons["Bolt rifle"]["hit_rolls"]) == 4       # min(4, 2 living) x A2
    assert len(weapons["Plasma gun"]["hit_rolls"]) == 1
