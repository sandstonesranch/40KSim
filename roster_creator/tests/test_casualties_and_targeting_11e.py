"""Casualty choice, Precision choice, Lone Operative and attached-unit destruction
(Warhammer 40,000 11th edition core rules 05.04, 19.01.01, 19.02, 24.24, 24.28)."""

from dataclasses import asdict
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from roster_creator.api import ACTIVE_GAMES
from roster_creator.engine.state import BoardUnit, calculate_shooting, set_model_count
from test_shooting_volley import act, clear_games, make_unit, new_game  # noqa: F401 (autouse fixture)

GUN = {"name": "Gun", "range": "24\"", "A": "2", "BS": "3+", "S": "4", "AP": "0", "D": "1", "keywords": []}


def stored(game_id: str) -> dict:
    return ACTIVE_GAMES.get(game_id).state


def unit_by_id(game_id: str, unit_id: str) -> dict | None:
    state = stored(game_id)
    return next(
        (unit for unit in [*state["player_1_units"], *state["player_2_units"]] if unit["instance_id"] == unit_id),
        None,
    )


def living_model_ids(unit: dict) -> list[str]:
    return [model["model_id"] for model in unit["models"] if model["wounds"] > 0]


def shooter(gun: dict | None = None) -> BoardUnit:
    return make_unit("squad", 1, x=10, current_wounds=1, max_wounds=1, max_models=1, model_count=1,
                     weapons=[dict(gun or GUN)])


def captain(instance_id: str = "captain", attached_to: str = "bodyguard", **overrides) -> dict:
    values = {"current_wounds": 4, "max_wounds": 4, "max_models": 1, "model_count": 1, "wounds_per_model": 4,
              "save": 4, "keywords": ["Character", "Infantry"], "is_attached_leader": True,
              "attached_to": attached_to, **overrides}
    return asdict(make_unit(instance_id, 2, x=20, **values))


# --- 05.04: the owning player selects which models are removed -----------------

def test_set_model_count_removes_the_chosen_models_first():
    unit = BoardUnit(instance_id="squad", name="Squad", team=2, x=20, y=10, current_wounds=5, max_wounds=5,
                     max_models=5, model_count=5, is_deployed=True)
    unit.casualty_order = ["squad:model-1", "squad:model-3"]
    unit.current_wounds = 3
    set_model_count(unit, 3)

    alive = {model.model_id for model in unit.models if model.wounds > 0}
    assert alive == {"squad:model-2", "squad:model-4", "squad:model-5"}


def test_an_already_wounded_model_must_be_removed_before_the_chosen_ones():
    unit = BoardUnit(instance_id="terminators", name="T", team=2, x=20, y=10, current_wounds=5, max_wounds=6,
                     max_models=3, model_count=3, wounds_per_model=2, is_deployed=True)
    wounded = next(model for model in unit.models if model.wounds == 1)
    unit.casualty_order = [model.model_id for model in unit.models if model is not wounded][:1]
    unit.current_wounds = 2        # 3 damage: the wounded model (1) and the chosen model (2)
    set_model_count(unit, 1)

    alive = [model.model_id for model in unit.models if model.wounds > 0]
    assert wounded.model_id not in alive
    assert unit.casualty_order[0] not in alive
    assert len(alive) == 1


def test_the_defender_chooses_casualties_during_the_attack():
    game_id = new_game(shooter(), make_unit("enemy", 2, x=20, current_wounds=5, max_wounds=5, max_models=5,
                                            model_count=5))
    enemy = unit_by_id(game_id, "enemy")
    chosen = [enemy["models"][4]["model_id"], enemy["models"][0]["model_id"]]
    with patch("roster_creator.engine.state.random.randint", side_effect=[5, 5, 5, 5, 1, 1]):
        act(game_id, "shoot", attacker_id="squad", target_id="enemy")
    act(game_id, "combat-step")
    act(game_id, "combat-step")

    # Mid-attack, the defending player picks the casualties; the attack stays pending.
    act(game_id, "set-casualty-order", unit_id="enemy", model_ids=chosen)
    assert ACTIVE_GAMES.get(game_id).pending_combat is not None
    act(game_id, "apply-damage")

    alive = living_model_ids(unit_by_id(game_id, "enemy"))
    assert len(alive) == 3
    assert not set(chosen) & set(alive)


def test_casualty_order_must_name_living_models_of_your_own_unit():
    game_id = new_game(shooter(), make_unit("enemy", 2, x=20))
    with pytest.raises(HTTPException) as error:
        act(game_id, "set-casualty-order", unit_id="enemy", model_ids=["not-a-model"])
    assert error.value.status_code == 422


# --- 19.02: destroyed-triggers fire only when the attached unit's last model dies --

def test_killing_only_the_bodyguard_does_not_count_as_destroying_the_unit():
    secondary = {"id": "assassinate", "name": "Assassination", "condition_type": "destroy_character", "vp_value": 5}
    unit_card = {"id": "kill", "name": "Bring It Down", "condition_type": "destroy_unit", "vp_value": 4}
    game_id = new_game(shooter(), make_unit("bodyguard", 2, x=20, current_wounds=2, max_wounds=2, max_models=2,
                                            model_count=2),
                       player_1_secondary_hand=[unit_card, secondary])
    stored(game_id)["player_2_units"].append(captain())
    with patch("roster_creator.engine.state.random.randint", side_effect=[5, 5, 5, 5, 1, 1]):
        act(game_id, "shoot", attacker_id="squad", target_id="bodyguard")
    act(game_id, "combat-step")
    act(game_id, "combat-step")
    outcome = act(game_id, "apply-damage")

    assert unit_by_id(game_id, "bodyguard") is None
    assert unit_by_id(game_id, "captain")["current_wounds"] == 4
    assert outcome.get("secondary_objectives_completed", []) == []
    assert stored(game_id)["player_1_vp"] == 0


def test_killing_the_last_model_scores_once_for_the_whole_attached_unit():
    secondary = {"id": "assassinate", "name": "Assassination", "condition_type": "destroy_character", "vp_value": 5}
    game_id = new_game(shooter({**GUN, "A": "6"}), make_unit("bodyguard", 2, x=20, current_wounds=2, max_wounds=2,
                                                             max_models=2, model_count=2),
                       player_1_secondary_hand=[secondary])
    stored(game_id)["player_2_units"].append(captain())
    with patch("roster_creator.engine.state.random.randint", side_effect=[5] * 12 + [1] * 6):
        act(game_id, "shoot", attacker_id="squad", target_id="bodyguard")
    act(game_id, "combat-step")
    act(game_id, "combat-step")
    act(game_id, "apply-damage")

    assert unit_by_id(game_id, "captain") is None
    assert stored(game_id)["player_1_vp"] == 5


# --- 19.01.01: leaders stay one unit after their bodyguard is destroyed -----------

def test_two_leaders_remain_one_unit_after_the_bodyguard_dies():
    game_id = new_game(shooter(), make_unit("other", 2, x=60))
    stored(game_id)["player_2_units"].extend([
        captain("captain"),
        captain("lieutenant", toughness=5),
    ])
    with patch("roster_creator.engine.state.random.randint", return_value=5):
        result = act(game_id, "shoot", attacker_id="squad", target_id="lieutenant")["combat_result"]
    pending = ACTIVE_GAMES.get(game_id).pending_combat

    assert pending is not None
    assert pending.target_id == "captain"
    assert pending.result["attached_character_ids"] == ["lieutenant"]
    # Only leader models remain: the highest T among them is used (19.02).
    assert result["wound_target"] == 5


# --- 24.28: the attacking player selects which CHARACTER Precision attacks hit ---

def test_precision_attacks_go_to_the_character_the_attacker_selects():
    game_id = new_game(shooter({**GUN, "keywords": ["Precision"], "D": "2"}),
                       make_unit("bodyguard", 2, x=20))
    stored(game_id)["player_2_units"].extend([captain("captain"), captain("lieutenant")])
    with patch("roster_creator.engine.state.random.randint", side_effect=[5, 5, 5, 5, 1, 1]):
        act(game_id, "shoot", attacker_id="squad", target_id="bodyguard", precision_character_id="lieutenant")
    act(game_id, "combat-step")
    act(game_id, "combat-step")
    act(game_id, "apply-damage")

    assert unit_by_id(game_id, "lieutenant") is None
    assert unit_by_id(game_id, "captain")["current_wounds"] == 4
    assert unit_by_id(game_id, "bodyguard")["current_wounds"] == 10


def test_precision_choice_must_be_part_of_the_target_unit():
    game_id = new_game(shooter({**GUN, "keywords": ["Precision"]}), make_unit("bodyguard", 2, x=20))
    with pytest.raises(HTTPException) as error:
        act(game_id, "shoot", attacker_id="squad", target_id="bodyguard", precision_character_id="nobody")
    assert error.value.status_code == 422


# --- 24.24: Lone Operative ---------------------------------------------------------

def test_lone_operative_can_be_shot_within_12_inches():
    assassin = make_unit("assassin", 2, x=20, current_wounds=5, max_wounds=5, max_models=1, model_count=1,
                         wounds_per_model=5, keywords=["Character", "Lone Operative"])
    game_id = new_game(shooter(), assassin)
    with patch("roster_creator.engine.state.random.randint", return_value=5):
        act(game_id, "shoot", attacker_id="squad", target_id="assassin")
    assert ACTIVE_GAMES.get(game_id).pending_combat is not None


def test_lone_operative_cannot_be_shot_from_further_away():
    assassin = make_unit("assassin", 2, x=24, current_wounds=5, max_wounds=5, max_models=1, model_count=1,
                         wounds_per_model=5, keywords=["Character", "Lone Operative"])
    game_id = new_game(shooter(), assassin)
    with pytest.raises(HTTPException) as error:
        act(game_id, "shoot", attacker_id="squad", target_id="assassin")
    assert error.value.status_code == 422
    assert "Lone Operative" in error.value.detail


def test_selecting_a_leader_as_the_target_points_precision_at_it():
    game_id = new_game(shooter({**GUN, "keywords": ["Precision"], "D": "2"}),
                       make_unit("bodyguard", 2, x=20))
    stored(game_id)["player_2_units"].extend([captain("captain"), captain("lieutenant")])
    with patch("roster_creator.engine.state.random.randint", side_effect=[5, 5, 5, 5, 1, 1]):
        act(game_id, "shoot", attacker_id="squad", target_id="lieutenant")
    act(game_id, "combat-step")
    act(game_id, "combat-step")
    act(game_id, "apply-damage")

    assert unit_by_id(game_id, "lieutenant") is None
    assert unit_by_id(game_id, "bodyguard")["current_wounds"] == 10


def test_selecting_a_leader_without_precision_still_hits_the_bodyguard_first():
    game_id = new_game(shooter(), make_unit("bodyguard", 2, x=20))
    stored(game_id)["player_2_units"].append(captain("captain"))
    with patch("roster_creator.engine.state.random.randint", side_effect=[5, 5, 5, 5, 1, 1]):
        act(game_id, "shoot", attacker_id="squad", target_id="captain")
    act(game_id, "combat-step")
    act(game_id, "combat-step")
    act(game_id, "apply-damage")

    assert unit_by_id(game_id, "captain")["current_wounds"] == 4
    assert unit_by_id(game_id, "bodyguard")["current_wounds"] == 8
