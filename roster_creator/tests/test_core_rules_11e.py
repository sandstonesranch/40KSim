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


# ───────────── Command Re-roll (15.02) and Re-rolls (01.05.02) ─────────────
from fastapi import HTTPException  # noqa: E402

from roster_creator.api import EngineCombatRerollRequest, reroll_engine_combat_dice  # noqa: E402


def reroll_request(**overrides) -> EngineCombatRerollRequest:
    values = {
        "stage": "hit",
        "player_1_cp": 1,
        "hit_rolls": [], "hit_results": [], "hit_target": 3,
        "wound_rolls": [], "wound_results": [], "wound_target": 4,
        "save_rolls": [], "save_results": [], "save_target": 3,
        "damage_per_wound": 1,
        "target_current_wounds": 10, "target_model_count": 1, "target_wounds_per_model": 10,
        "attacker_name": "Attacker", "target_name": "Defender",
        **overrides,
    }
    return EngineCombatRerollRequest(**values)


def reroll(request, roll: int):
    with patch("roster_creator.api.random.randint", lambda a, b: roll):
        return reroll_engine_combat_dice(request)


# 15.02: "select one of those dice to re-roll" -- never every failed die.
def test_command_reroll_rerolls_only_one_die():
    request = reroll_request(hit_rolls=[1, 1, 4], hit_results=[False, False, True])
    assert reroll(request, 5)["hit_rolls"] == [5, 1, 4]


def test_command_reroll_rerolls_the_chosen_die():
    request = reroll_request(hit_rolls=[1, 1, 4], hit_results=[False, False, True], roll_index=1)
    assert reroll(request, 5)["hit_rolls"] == [1, 5, 4]


def test_command_reroll_rejects_a_die_that_does_not_exist():
    request = reroll_request(hit_rolls=[1], hit_results=[False], roll_index=3)
    with pytest.raises(HTTPException) as error:
        reroll(request, 5)
    assert error.value.status_code == 422


# 01.05.02: a dice can never be re-rolled more than once (Twin-linked already re-rolled it).
def test_command_reroll_cannot_reroll_a_twin_linked_failed_wound():
    request = reroll_request(
        stage="wound", hit_rolls=[4], hit_results=[True],
        wound_rolls=[2], wound_results=[False], weapon_keywords=["Twin-linked"],
    )
    with pytest.raises(HTTPException) as error:
        reroll(request, 6)
    assert error.value.status_code == 409


# 05.01 applies to re-rolled dice too: an unmodified 6 hits and is a Critical Hit.
def test_rerolled_six_hits_even_when_bs_is_worse_than_six():
    request = reroll_request(hit_rolls=[1], hit_results=[False], hit_target=7, weapon_keywords=["Lethal Hits"])
    result = reroll(request, 6)
    assert result["hit_results"] == [True]
    assert result["lethal_wounds"] == 1


# 24.03 applies to re-rolled wound dice.
def test_rerolled_wound_uses_anti_critical_threshold():
    request = reroll_request(
        stage="wound", hit_rolls=[4], hit_results=[True],
        wound_rolls=[1], wound_results=[False], wound_target=6,
        critical_wound_on=4, weapon_keywords=["Devastating Wounds"],
    )
    result = reroll(request, 4)
    assert result["wound_results"] == [True]
    assert result["devastating_wounds"] == 1


# 24.10 applies to re-rolled wound dice: one model per critical wound.
def test_rerolled_devastating_wound_damages_at_most_one_model():
    request = reroll_request(
        stage="wound", hit_rolls=[4], hit_results=[True],
        wound_rolls=[1], wound_results=[False], damage_per_wound=3, damage_characteristic="3",
        weapon_keywords=["Devastating Wounds"],
        target_current_wounds=5, target_model_count=5, target_wounds_per_model=1,
    )
    result = reroll(request, 6)
    assert result["mortal_wounds"] == 3
    assert result["mortal_damage"] == 1
    assert result["target_current_wounds"] == 4


# The shot result carries what a later re-roll needs to apply the same rules.
def test_shot_result_records_critical_wound_threshold_and_mortal_values():
    target = unit("tank", 2, 20, toughness=12, keywords=["Vehicle"], save=6,
                  current_wounds=5, max_wounds=5, max_models=5, model_count=5, wounds_per_model=1)
    gun = weapon(S="3", D="2", keywords=["Anti-Vehicle 4+", "Devastating Wounds"])
    result = fire(shooter(), target, gun, roll=4)
    assert result["critical_wound_on"] == 4
    assert result["mortal_damage_values"] == [2]


# Martial Ka'tah (Adeptus Custodes army rule, 11e): RENDAX = "Your unit's melee attacks have
# [Lethal Hits: Monster/Vehicle]". It never changes AP (the pre-11e stance did, and with the
# wrong sign: weapon_ap += 1 made AP -2 into -1).
def melee_weapon(**overrides) -> dict:
    return weapon(range="Melee", WS="3+", AP="-2", **overrides)


def test_rendax_katah_does_not_change_melee_ap():
    target = unit("target", 2, 20, save=3, keywords=["Infantry"])
    plain = fire(shooter(), target, melee_weapon(), roll=1)
    rendax = fire(shooter(), target, melee_weapon(), roll=1, kata_stance="Rendax")
    assert plain["save_target"] == 5
    assert rendax["save_target"] == plain["save_target"]
    assert not any("AP" in text for text in rendax["modifiers"])


@pytest.mark.parametrize("keywords", [["Vehicle"], ["Monster"]])
def test_rendax_katah_gives_lethal_hits_against_monster_and_vehicle(keywords):
    target = unit("target", 2, 20, keywords=keywords)
    result = fire(shooter(), target, melee_weapon(), roll=6, kata_stance="Rendax")
    assert result["lethal_wounds"] == 1


def test_rendax_katah_gives_no_lethal_hits_against_other_targets():
    target = unit("target", 2, 20, keywords=["Infantry"])
    result = fire(shooter(), target, melee_weapon(), roll=6, kata_stance="Rendax")
    assert result["lethal_wounds"] == 0


def test_rendax_katah_does_not_apply_to_ranged_attacks():
    target = unit("target", 2, 20, keywords=["Vehicle"])
    result = fire(shooter(), target, weapon(), roll=6, kata_stance="Rendax")
    assert result["lethal_wounds"] == 0


# Martial Ka'tah, DACATARAI (11e): "Your unit's melee attacks that target an enemy unit (excluding
# MONSTER / VEHICLE units) can re-roll hit rolls of 1." It never adds Attacks (the pre-11e stance did).
def fire_sequence(attacker, target, gun, rolls, **kwargs) -> dict:
    queue = list(rolls)
    with patch.object(state.random, "randint", lambda a, b: queue.pop(0) if queue else 3):
        return calculate_shooting(attacker, target, gun, distance=10.0, **kwargs)


def test_dacatarai_katah_does_not_add_attacks():
    target = unit("target", 2, 20, keywords=["Infantry"])
    result = fire(shooter(), target, melee_weapon(A="2"), roll=1, kata_stance="Dacatarai")
    assert len(result["hit_rolls"]) == 2


def test_dacatarai_katah_rerolls_hit_rolls_of_one_in_melee():
    target = unit("target", 2, 20, keywords=["Infantry"])
    # First hit die is a 1 and is re-rolled into a 6.
    result = fire_sequence(shooter(), target, melee_weapon(), [1, 6, 3, 3], kata_stance="Dacatarai")
    assert result["hit_rolls"] == [6]
    assert result["hits"] == 1


def test_dacatarai_katah_rerolls_a_one_only_once():
    target = unit("target", 2, 20, keywords=["Infantry"])
    result = fire_sequence(shooter(), target, melee_weapon(), [1, 1, 6, 6], kata_stance="Dacatarai")
    assert result["hit_rolls"] == [1]
    assert result["hits"] == 0


def test_dacatarai_katah_does_not_reroll_other_failed_hits():
    target = unit("target", 2, 20, keywords=["Infantry"])
    result = fire_sequence(shooter(), target, melee_weapon(), [2, 6, 6], kata_stance="Dacatarai")
    assert result["hit_rolls"] == [2]
    assert result["hits"] == 0


@pytest.mark.parametrize("keywords", [["Vehicle"], ["Monster"]])
def test_dacatarai_katah_does_not_reroll_against_monster_and_vehicle(keywords):
    target = unit("target", 2, 20, keywords=keywords)
    result = fire_sequence(shooter(), target, melee_weapon(), [1, 6, 6, 6], kata_stance="Dacatarai")
    assert result["hit_rolls"] == [1]


def test_dacatarai_katah_respects_keywords_of_attached_character():
    # 19.03: an attached unit has the keywords of all its components, so a Vehicle leader excludes it.
    target = unit("target", 2, 20, keywords=["Infantry"])
    leader = unit("leader", 2, 20, keywords=["Character", "Vehicle"])
    result = fire_sequence(
        shooter(), target, melee_weapon(), [1, 6, 6, 6],
        kata_stance="Dacatarai", attached_characters=[leader],
    )
    assert result["hit_rolls"] == [1]


def test_dacatarai_katah_does_not_apply_to_ranged_attacks():
    target = unit("target", 2, 20, keywords=["Infantry"])
    result = fire_sequence(shooter(), target, weapon(), [1, 6, 6, 6], kata_stance="Dacatarai")
    assert result["hit_rolls"] == [1]

