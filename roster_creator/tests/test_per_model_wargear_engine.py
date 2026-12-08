"""Per-model wargear (11e 05.04): the models that carry a limited weapon decide who fires it."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from roster_creator.engine import state as engine_state
from roster_creator.engine.state import (
    BoardUnit,
    Model,
    calculate_shooting_volley,
    create_game_from_rosters,
    resolve_melee,
    select_shooting_weapons,
    set_model_count,
)

RIFLE = {"name": "Bolt rifle", "range": 24, "A": 2, "BS": 3, "S": 4, "AP": -1, "D": 1, "keywords": []}
PLASMA = {"name": "Plasma gun", "range": 24, "A": 1, "BS": 3, "S": 7, "AP": -2, "D": 2, "keywords": []}
FIST = {"name": "Power fist", "range": "Melee", "A": 3, "WS": 3, "S": 8, "AP": -2, "D": 2, "keywords": []}
SWORD = {"name": "Chainsword", "range": "Melee", "A": 3, "WS": 3, "S": 4, "AP": 0, "D": 1, "keywords": []}


def unit(instance_id="squad", team=1, x=10.0, wargear=None, count=5, **overrides) -> BoardUnit:
    """A squad of `count` one-wound models; `wargear` maps model index -> weapon names."""
    values = {
        "name": instance_id, "current_wounds": count, "max_wounds": count, "max_models": count,
        "model_count": count, "is_deployed": True, "toughness": 4, "save": 6, **overrides,
    }
    squad = BoardUnit(instance_id=instance_id, team=team, x=x, y=10.0, **values)
    for index, names in (wargear or {}).items():
        squad.models[index].wargear = list(names)
    return squad


def enemy() -> BoardUnit:
    return unit("enemy", 2, x=20.0, count=10, current_wounds=10, max_wounds=10, max_models=10)


def weapon_with(base: dict, equipped: int | None) -> dict:
    return base if equipped is None else {**base, "models_equipped": equipped}


def fire(attacker: BoardUnit, weapons: list[dict]) -> dict:
    with patch.object(engine_state.random, "randint", lambda a, b: 1):
        return calculate_shooting_volley(attacker, enemy(), weapons, distance=10.0)


def by_weapon(result: dict) -> dict[str, dict]:
    return {item["weapon_name"]: item for item in result["weapon_results"]}


# --- Model.wargear -----------------------------------------------------------------


def test_model_wargear_defaults_to_empty_list():
    assert Model(model_id="m", x=0, y=0, wounds=1).wargear == []
    # Each model gets its own list.
    first, second = Model(model_id="a", x=0, y=0, wounds=1), Model(model_id="b", x=0, y=0, wounds=1)
    first.wargear.append("Plasma gun")
    assert second.wargear == []


def test_wargear_appears_in_stored_state():
    from dataclasses import asdict

    squad = unit(wargear={0: ["Plasma gun"]})

    assert asdict(squad)["models"][0]["wargear"] == ["Plasma gun"]
    assert BoardUnit(**asdict(squad)).models[0].wargear == ["Plasma gun"]


def test_models_added_later_carry_no_limited_wargear():
    squad = unit(count=3, wargear={0: ["Plasma gun"]}, max_models=4)
    squad.current_wounds = 4

    set_model_count(squad, 4)

    assert len(squad.models) == 4
    assert squad.models[0].wargear == ["Plasma gun"]
    assert squad.models[3].wargear == []


# --- Roster assignment -------------------------------------------------------------


def roster_game(entry_extras: dict, weapons: list, replaceable: list[str], size: int = 5) -> BoardUnit:
    datasheet = SimpleNamespace(
        name="Test Squad",
        profile_at=lambda _: {"M": '6"', "W": "1", "T": "4", "Sv": "3"},
        weapons=weapons,
        keywords=[],
        faction_keywords=[],
        wargear_options=[],
        points=[{"models": size, "cost": 100}],
    )
    by_name = {weapon.name: weapon for weapon in weapons}
    dataset = SimpleNamespace(
        units=SimpleNamespace(find=lambda _: datasheet),
        weapons=SimpleNamespace(find=lambda name: by_name.get(name)),
    )
    with patch.object(engine_state.Dataset, "embedded", return_value=dataset):
        state = create_game_from_rosters(
            {"entries": [{"instance_id": "sq", "datasheet_id": "sq", "size": size, **entry_extras}]},
            {"entries": []},
        )
    return state.player_1_units[0]


def ranged(name: str, attacks: int = 1):
    return SimpleNamespace(
        name=name, type="ranged",
        profiles=[{"name": "", "range": 24, "stats": {"A": attacks, "BS": 3, "S": 4, "AP": 0, "D": 1}}],
    )


def test_unit_without_selections_has_no_limited_wargear():
    squad = roster_game({}, [ranged("Bolt rifle")], [])

    assert all(model.wargear == [] for model in squad.models)


def test_replacement_copies_go_to_the_models_after_the_default_carriers():
    rifle, plasma = ranged("Bolt rifle"), ranged("Plasma gun")
    squad = roster_game(
        {"wargear": [{"name": "Plasma gun", "replaced": ["Bolt rifle"], "quantity": 2}]},
        [rifle, plasma], [],
    )

    # 5 models, 2 swapped the rifle away: models 1-3 keep it, models 4-5 carry the plasma.
    assert [model.wargear for model in squad.models] == [
        ["Bolt rifle"], ["Bolt rifle"], ["Bolt rifle"], ["Plasma gun"], ["Plasma gun"],
    ]


def test_combined_selection_components_share_one_model():
    rifle, plasma, fist = ranged("Bolt rifle"), ranged("Plasma gun"), ranged("Grav pistol")
    squad = roster_game(
        {"wargear": [{"name": "Plasma gun + Grav pistol", "replaced": ["Bolt rifle"], "quantity": 1}]},
        [rifle, plasma, fist], [],
    )

    assert squad.models[4].wargear == ["Plasma gun", "Grav pistol"]
    assert squad.models[0].wargear == ["Bolt rifle"]
    assert [model.wargear for model in squad.models[:4]] == [["Bolt rifle"]] * 4


def test_extra_copies_beyond_the_models_land_on_the_last_model():
    rifle, plasma = ranged("Bolt rifle"), ranged("Plasma gun")
    squad = roster_game(
        {"wargear": [{"name": "Plasma gun", "replaced": ["Bolt rifle"], "quantity": 2}]},
        [rifle, plasma], [], size=2,
    )

    # Both models swapped the rifle away; nothing is left of the default carriers.
    assert [model.wargear for model in squad.models] == [["Plasma gun"], ["Plasma gun"]]

    extra = roster_game(
        {"wargear": [{"name": "Plasma gun", "quantity": 3}]},
        [rifle, plasma], [], size=2,
    )
    assert extra.models[0].wargear == ["Plasma gun"]
    assert extra.models[1].wargear == ["Plasma gun"]  # copy 2 and the overflow copy 3, listed once


def test_assignment_is_deterministic():
    rifle, plasma = ranged("Bolt rifle"), ranged("Plasma gun")
    extras = {"wargear": [{"name": "Plasma gun", "replaced": ["Bolt rifle"], "quantity": 1}]}

    first = roster_game(extras, [rifle, plasma], [])
    second = roster_game(extras, [rifle, plasma], [])

    assert [m.wargear for m in first.models] == [m.wargear for m in second.models]


# --- Firing from living carriers -----------------------------------------------------


def test_firing_models_are_the_living_carriers_of_the_weapon():
    squad = unit(wargear={3: ["Plasma gun"], 4: ["Plasma gun"]})

    result = fire(squad, [weapon_with(RIFLE, None), weapon_with(PLASMA, 2)])

    assert len(by_weapon(result)["Plasma gun"]["hit_rolls"]) == 2  # 2 carriers x 1 attack
    assert by_weapon(result)["Plasma gun"]["hit_rolls"] and result["weapon_results"][1]["models_firing"] == 2
    assert len(by_weapon(result)["Bolt rifle"]["hit_rolls"]) == 10  # 5 models x 2 attacks


def test_a_destroyed_carrier_means_its_weapon_does_not_fire():
    squad = unit(wargear={4: ["Plasma gun"]})
    squad.models[4].wounds = 0
    squad.current_wounds = 4

    result = fire(squad, [weapon_with(RIFLE, None), weapon_with(PLASMA, 1)])

    assert list(by_weapon(result)) == ["Bolt rifle"]


def test_a_lone_survivor_without_the_plasma_gun_cannot_fire_it():
    # Min(models_equipped, living) would have let the survivor fire the plasma gun too.
    squad = unit(wargear={4: ["Plasma gun"]})
    for model in squad.models[1:]:
        model.wounds = 0
    squad.current_wounds = 1

    result = fire(squad, [weapon_with(RIFLE, None), weapon_with(PLASMA, 1)])

    assert list(by_weapon(result)) == ["Bolt rifle"]


def test_select_shooting_weapons_drops_limited_weapons_without_a_living_carrier():
    squad = unit(wargear={4: ["Plasma gun"]})
    weapons = [weapon_with(RIFLE, None), weapon_with(PLASMA, 1)]
    assert [w["name"] for w in select_shooting_weapons(squad, weapons)] == ["Bolt rifle", "Plasma gun"]

    squad.models[4].wounds = 0
    squad.current_wounds = 4

    assert [w["name"] for w in select_shooting_weapons(squad, weapons)] == ["Bolt rifle"]


def test_select_shooting_weapons_counts_living_carriers_not_the_roster_count():
    squad = unit(wargear={3: ["Plasma gun"], 4: ["Plasma gun"]})
    squad.models[4].wounds = 0
    squad.current_wounds = 4

    weapons = select_shooting_weapons(squad, [weapon_with(PLASMA, 2)])

    assert weapons[0]["models_equipped"] == 1


def test_casualty_order_decides_which_special_weapon_is_lost():
    squad = unit(wargear={0: ["Plasma gun"]})
    # Defender removes the plasma carrier first (05.04).
    squad.casualty_order = [squad.models[0].model_id]
    squad.current_wounds = 4
    set_model_count(squad, 4)

    assert [w["name"] for w in select_shooting_weapons(squad, [weapon_with(RIFLE, None), weapon_with(PLASMA, 1)])] == [
        "Bolt rifle"
    ]


def test_a_multi_profile_weapon_is_carried_under_its_base_name():
    standard = {**PLASMA, "name": "Plasma gun - standard", "models_equipped": 1, "profile_index": 0}
    squad = unit(wargear={4: ["Plasma gun"]})

    assert len(select_shooting_weapons(squad, [standard])) == 1
    squad.models[4].wounds = 0
    squad.current_wounds = 4
    assert select_shooting_weapons(squad, [standard]) == []


def test_legacy_units_without_wargear_keep_min_of_equipped_and_living():
    squad = unit(count=5)

    weapons = select_shooting_weapons(squad, [weapon_with(PLASMA, 2)])
    assert weapons[0]["models_equipped"] == 2

    result = fire(squad, weapons)
    assert len(result["hit_rolls"]) == 2

    for model in squad.models[1:]:
        model.wounds = 0
    squad.current_wounds = 1
    assert len(fire(squad, weapons)["hit_rolls"]) == 1


# --- Melee ---------------------------------------------------------------------------


def test_melee_weapon_attacks_only_from_living_carriers():
    squad = unit(wargear={0: ["Power fist"]})

    with patch.object(engine_state.random, "randint", lambda a, b: 1):
        result = resolve_melee(squad, enemy(), weapon_with(FIST, 1))

    assert len(result["hit_rolls"]) == 3  # one carrier x 3 attacks, not 5 models


def test_melee_weapon_without_a_living_carrier_does_not_attack():
    squad = unit(wargear={0: ["Power fist"]})
    squad.models[0].wounds = 0
    squad.current_wounds = 4

    with pytest.raises(ValueError, match="Power fist"):
        resolve_melee(squad, enemy(), weapon_with(FIST, 1))


def test_melee_weapon_carried_by_every_model_is_unchanged():
    squad = unit(wargear={0: ["Power fist"]})

    with patch.object(engine_state.random, "randint", lambda a, b: 1):
        result = resolve_melee(squad, enemy(), weapon_with(SWORD, None))

    assert len(result["hit_rolls"]) == 15  # 5 models x 3 attacks
