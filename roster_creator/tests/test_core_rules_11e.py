"""Core-rule checks for calculate_shooting against the 11th edition core rules
(Wahapedia wh40k11ed core rules, sections 05.01, 13.08, 15.09, 24.03, 24.10,
24.16, 24.21). Dice are fixed by patching the engine's random module.
"""

from unittest.mock import patch

import pytest

from roster_creator.engine import state
from roster_creator.engine.state import BoardUnit, Terrain, calculate_shooting


def unit(instance_id: str, team: int, x: float, **overrides) -> BoardUnit:
    values = {
        "name": instance_id,
        "current_wounds": 10,
        "max_wounds": 10,
        "max_models": 10,
        "model_count": 10,
        "is_deployed": True,
        "toughness": 4,
        "save": 6,
        **overrides,
    }
    return BoardUnit(instance_id=instance_id, team=team, x=x, y=10.0, **values)


def weapon(**overrides) -> dict:
    return {
        "name": "Test gun", "range": "24\"", "A": "1", "BS": "3+",
        "S": "4", "AP": "0", "D": "1", "keywords": [], **overrides,
    }


def fire(attacker, target, gun, roll: int, **kwargs) -> dict:
    with patch.object(state.random, "randint", lambda a, b: roll):
        return calculate_shooting(attacker, target, gun, distance=10.0, **kwargs)


def shooter(**overrides) -> BoardUnit:
    return unit("shooter", 1, 10, current_wounds=1, max_wounds=1, max_models=1, model_count=1, **overrides)


# 15.09 Snap shooting: hits only on an unmodified 6, and those hits are NOT critical hits.
def test_snap_shooting_hits_are_not_critical():
    gun = weapon(A="2", keywords=["Lethal Hits", "Sustained Hits 1"])
    result = fire(shooter(), unit("target", 2, 20), gun, roll=6, overwatch=True)
    assert result["hits"] == 2
    assert result["additional_hits"] == 0
    assert result["lethal_wounds"] == 0
    assert len(result["wound_rolls"]) == 2


# 05.01 Hit roll: an unmodified 6 is always a critical hit, even if BS is worsened past 6+.
def test_unmodified_six_always_hits_even_when_cover_worsens_bs_past_six():
    target = unit("target", 2, 20, keywords=["Infantry"])
    ruin = Terrain(id="r", x=target.x - 2, y=target.y - 2, width=14, depth=14, blocks_los=False, type="ruin")
    gun = weapon(BS="6+", keywords=["Lethal Hits"])
    result = fire(shooter(), target, gun, roll=6, terrain_list=[ruin])
    assert result["hit_target"] == 7          # 6+ worsened by cover
    assert result["hit_results"] == [True]
    assert result["lethal_wounds"] == 1


# 24.10 Devastating Wounds: mortal wounds from one critical wound damage at most one model.
def test_devastating_wounds_damage_at_most_one_model_per_critical_wound():
    target = unit("target", 2, 20, current_wounds=5, max_wounds=5, max_models=5,
                  model_count=5, wounds_per_model=1)
    gun = weapon(D="3", keywords=["Devastating Wounds"])
    result = fire(shooter(), target, gun, roll=6)
    assert result["devastating_wounds"] == 1
    assert result["mortal_wounds"] == 3
    assert result["damage"] == 1
    assert result["target_current_wounds"] == 4


# 24.03 Anti-X Y+: unmodified wound roll of Y+ vs a unit with keyword X is a critical wound.
def test_anti_keyword_turns_wound_roll_into_critical_wound():
    target = unit("tank", 2, 20, toughness=12, keywords=["Vehicle"], save=6)
    gun = weapon(S="3", keywords=["Anti-Vehicle 4+", "Devastating Wounds"])
    result = fire(shooter(), target, gun, roll=4)   # S3 vs T12 normally needs 6+
    assert result["wound_results"] == [True]
    assert result["devastating_wounds"] == 1


def test_anti_keyword_ignored_against_other_keywords():
    target = unit("tank", 2, 20, toughness=12, keywords=["Infantry"], save=6)
    gun = weapon(S="3", keywords=["Anti-Vehicle 4+"])
    result = fire(shooter(), target, gun, roll=4)
    assert result["wound_results"] == [False]


# 24.21 Lance: +1 to the wound roll if the attacking unit made a charge move this turn.
def test_lance_adds_one_to_wound_after_charging():
    gun = weapon(range="Melee", WS="3+", S="4", keywords=["Lance"])
    charged = shooter(has_charged=True)
    assert fire(charged, unit("t", 2, 11, toughness=4), gun, roll=4)["wound_target"] == 3
    assert fire(shooter(), unit("t", 2, 11, toughness=4), gun, roll=4)["wound_target"] == 4


# 24.16 Heavy: +1 to hit for a unit that has not moved this turn (unengaged, not just set up).
def test_heavy_adds_one_to_hit_when_unit_has_not_moved():
    gun = weapon(BS="4+", keywords=["Heavy"])
    assert fire(shooter(), unit("t", 2, 20), gun, roll=4)["hit_target"] == 3
    assert fire(shooter(has_moved=True), unit("t", 2, 20), gun, roll=4)["hit_target"] == 4


@pytest.mark.parametrize(
    "raw, expected",
    [
        ({"keyword_id": "anti", "parameters": {"target_keyword": "Psyker", "threshold": 4}}, "Anti-Psyker 4+"),
        ({"keyword_id": "melta", "parameters": {"value": 2}}, "Melta 2"),
        ({"keyword_id": "heavy"}, "Heavy"),
    ],
)
def test_dataset_keyword_conversion_keeps_parameters(raw, expected):
    assert state.dataset_keyword_name(raw) == expected
