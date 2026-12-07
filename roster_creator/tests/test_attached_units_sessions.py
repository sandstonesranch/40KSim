"""Attached units through the server-authoritative game session (core rules 19, 05.03)."""

from dataclasses import asdict
from unittest.mock import patch

from roster_creator.api import ACTIVE_GAMES
from test_shooting_volley import act, clear_games, make_unit, new_game  # noqa: F401 (autouse fixture)

GUN = {"name": "Gun", "range": "24\"", "A": "6", "BS": "3+", "S": "4", "AP": "0", "D": "2", "keywords": []}


def stored(game_id: str) -> dict:
    return ACTIVE_GAMES.get(game_id).state


def unit_by_id(game_id: str, unit_id: str) -> dict | None:
    state = stored(game_id)
    return next(
        (unit for unit in [*state["player_1_units"], *state["player_2_units"]] if unit["instance_id"] == unit_id),
        None,
    )


def setup(gun: dict | None = None, bodyguard_models: int = 2, **game) -> str:
    shooter = make_unit("squad", 1, x=10, current_wounds=1, max_wounds=1, max_models=1, model_count=1,
                        weapons=[dict(gun or GUN)])
    bodyguard = make_unit("bodyguard", 2, x=20, current_wounds=bodyguard_models, max_wounds=bodyguard_models,
                          max_models=bodyguard_models, model_count=bodyguard_models)
    game_id = new_game(shooter, bodyguard, **game)
    captain = make_unit("captain", 2, x=20, current_wounds=4, max_wounds=4, max_models=1, model_count=1,
                        wounds_per_model=4, save=4, keywords=["Character", "Infantry"],
                        is_attached_leader=True, attached_to="bodyguard")
    stored(game_id)["player_2_units"].append(asdict(captain))
    return game_id


def reveal_and_apply(game_id: str) -> dict:
    act(game_id, "combat-step")
    act(game_id, "combat-step")
    return act(game_id, "apply-damage")


def test_damage_spills_from_the_bodyguard_into_the_leader():
    game_id = setup()
    # 6 attacks all hit and wound (5s); every save fails (1s).
    with patch("roster_creator.engine.state.random.randint", side_effect=[5] * 12 + [1] * 6):
        result = act(game_id, "shoot", attacker_id="squad", target_id="bodyguard")["combat_result"]
    outcome = reveal_and_apply(game_id)

    assert result["revealed_stage"] == "hit"
    assert unit_by_id(game_id, "bodyguard") is None          # both 1-wound models died
    assert unit_by_id(game_id, "captain") is None             # 2 damage x 2 more wounds
    assert set(outcome["destroyed_unit_ids"]) == {"bodyguard", "captain"}
    assert outcome["damage_applied"] == 6


def test_targeting_the_leader_attacks_the_whole_attached_unit():
    game_id = setup()
    with patch("roster_creator.engine.state.random.randint", return_value=5):
        act(game_id, "shoot", attacker_id="squad", target_id="captain")
    pending = ACTIVE_GAMES.get(game_id).pending_combat
    assert pending is not None and pending.target_id == "bodyguard"
    assert pending.result["attached_character_ids"] == ["captain"]


def test_leader_keeps_its_wounds_while_bodyguard_models_remain():
    game_id = setup(bodyguard_models=10)
    with patch("roster_creator.engine.state.random.randint", side_effect=[5] * 12 + [1] * 6):
        act(game_id, "shoot", attacker_id="squad", target_id="bodyguard")
    reveal_and_apply(game_id)

    assert unit_by_id(game_id, "bodyguard")["current_wounds"] == 4
    assert unit_by_id(game_id, "captain")["current_wounds"] == 4


def test_precision_wounds_the_leader_in_a_live_game():
    game_id = setup(gun={**GUN, "A": "2", "keywords": ["Precision"]}, bodyguard_models=10)
    with patch("roster_creator.engine.state.random.randint", side_effect=[5] * 4 + [1] * 2):
        act(game_id, "shoot", attacker_id="squad", target_id="bodyguard")
    reveal_and_apply(game_id)

    assert unit_by_id(game_id, "bodyguard")["current_wounds"] == 10
    assert unit_by_id(game_id, "captain") is None


def test_command_reroll_on_a_save_re_allocates_the_attached_unit():
    game_id = setup(gun={**GUN, "A": "3"}, bodyguard_models=1, player_2_cp=1)
    # 3 hits, 3 wounds; saves 1 (bodyguard dies), 1 and 1 vs the captain's 4+.
    with patch("roster_creator.engine.state.random.randint", side_effect=[5] * 6 + [1, 1, 1]):
        act(game_id, "shoot", attacker_id="squad", target_id="bodyguard")
    act(game_id, "combat-step")
    act(game_id, "combat-step")
    pending = ACTIVE_GAMES.get(game_id).pending_combat.result
    assert pending["damage_by_unit"] == {"bodyguard": 1, "captain": 4}

    with patch("roster_creator.api.random.randint", return_value=6):
        act(game_id, "combat-reroll", stage="save", roll_index=2)
    pending = ACTIVE_GAMES.get(game_id).pending_combat.result
    # The re-rolled 6 saves one attack on the captain: 2 damage instead of 4.
    assert pending["damage_by_unit"] == {"bodyguard": 1, "captain": 2}
    act(game_id, "apply-damage")
    assert unit_by_id(game_id, "captain")["current_wounds"] == 2
