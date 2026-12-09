"""Core Stratagems through the server-authoritative game session endpoints."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException

from roster_creator.api import ACTIVE_GAMES
from test_shooting_volley import act, clear_games, make_unit, new_game  # noqa: F401 (autouse fixture)

GUN = {"name": "Gun", "range": "24\"", "A": "2", "BS": "3+", "S": "4", "AP": "0", "D": "1", "keywords": []}


def stored(game_id: str) -> dict:
    return ACTIVE_GAMES.get(game_id).state


def shooter(instance_id: str, y: float = 10.0) -> object:
    unit = make_unit(instance_id, 1, x=10, current_wounds=1, max_wounds=1, max_models=1,
                     model_count=1, weapons=[dict(GUN)])
    unit.y = y
    for model in unit.models:
        model.y = y
    return unit


def test_command_reroll_is_once_per_phase_across_attacks():
    # 15.01: each player cannot use the same Stratagem more than once in the same phase.
    game_id = new_game(shooter("squad"), make_unit("enemy", 2, x=20), player_1_cp=3)
    session = ACTIVE_GAMES.get(game_id)
    session.state["player_1_units"].append(
        {**session.state["player_1_units"][0], "instance_id": "squad-2", "name": "squad-2"}
    )
    with patch("roster_creator.engine.state.random.randint", return_value=1):
        act(game_id, "shoot", attacker_id="squad", target_id="enemy")
    with patch("roster_creator.api.random.randint", return_value=6):
        act(game_id, "combat-reroll", stage="hit")
    with patch("roster_creator.engine.state.random.randint", return_value=1):
        act(game_id, "shoot", attacker_id="squad-2", target_id="enemy")

    with pytest.raises(HTTPException) as error:
        act(game_id, "combat-reroll", stage="hit")

    assert error.value.status_code == 409
    assert "already been used this phase" in error.value.detail
    assert stored(game_id)["player_1_cp"] == 2
    assert [entry["stratagem_id"] for entry in stored(game_id)["stratagems_used"]] == ["command-re-roll"]


def test_smokescreen_is_stored_and_gives_cover_to_later_shots():
    smoke = make_unit("enemy", 2, x=20, keywords=["Vehicle", "Smoke"])
    game_id = new_game(shooter("squad"), smoke, player_2_cp=1)

    act(game_id, "smokescreen", unit_id="enemy")
    with patch("roster_creator.engine.state.random.randint", return_value=4):
        result = act(game_id, "shoot", attacker_id="squad", target_id="enemy")["combat_result"]

    assert stored(game_id)["player_2_cp"] == 0
    assert result["hit_target"] == 4
    assert any("Smokescreen" in modifier for modifier in result["modifiers"])


def test_a_player_cannot_use_a_stratagem_on_an_opponents_unit():
    game_id = new_game(shooter("squad"), make_unit("enemy", 2, x=20, keywords=["Smoke"]), player_2_cp=1)
    session = ACTIVE_GAMES.get(game_id)
    from roster_creator import api
    request = api.EngineActionRequest(game_id=game_id, player_id=1, action_data={"unit_id": "enemy"})
    with pytest.raises(HTTPException) as error:
        api.authenticated_engine_action(request, f"Bearer {session.player_tokens[1]}")
    assert error.value.status_code == 403


def test_battle_shock_step_with_insane_bravery():
    shaken = make_unit("squad", 1, x=10, current_wounds=4, model_count=4, max_models=10, leadership=7)
    game_id = new_game(
        shaken,
        make_unit("enemy", 2, x=40),
        player_1_cp=2,
        battle_shock_pending_unit_ids=["squad"],
    )
    stored(game_id)["phase"] = "Command"

    result = act(game_id, "battle-shock-tests", insane_bravery_unit_id="squad")

    assert result["battle_shock_results"][0]["insane_bravery"] is True
    assert stored(game_id)["battle_shock_pending_unit_ids"] == []
    assert stored(game_id)["player_1_cp"] == 1
    assert stored(game_id)["player_1_units"][0]["is_battle_shocked"] is False
