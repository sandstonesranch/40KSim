"""Engagement Range is measured model to model, base edge to base edge, everywhere:
who can fight, who they can hit, charges, Heroic Interventions, shooting and moves."""
from dataclasses import asdict

import pytest
from fastapi import HTTPException

import roster_creator.api as api
from roster_creator.api import ACTIVE_GAMES, EngineActionRequest, EngineEndTurnRequest, app
from roster_creator.engine.state import (
    BoardUnit,
    GameState,
    Model,
    get_closest_model_distance,
    refresh_fight_activations,
    within_engagement_range,
)

SWORD = {"name": "Sword", "range": "Melee", "A": 2, "WS": 3, "S": 4, "AP": 0, "D": 1, "keywords": []}
PISTOL = {"name": "Pistol", "range": 12, "A": 1, "BS": 3, "S": 4, "AP": 0, "D": 1, "keywords": ["Pistol"]}
ENDPOINTS = {route.path: route.endpoint for route in app.routes if hasattr(route, "endpoint")}


@pytest.fixture(autouse=True)
def clear_games():
    persistence_path = ACTIVE_GAMES.persistence_path
    ACTIVE_GAMES.persistence_path = None
    ACTIVE_GAMES.clear()
    yield
    ACTIVE_GAMES.clear()
    ACTIVE_GAMES.persistence_path = persistence_path


def strung_out(instance_id: str, team: int, xs: list[float]) -> BoardUnit:
    """A unit of 1" based models in a line along y = 10."""
    return BoardUnit(
        instance_id=instance_id,
        name=instance_id,
        team=team,
        current_wounds=len(xs),
        max_wounds=len(xs),
        max_models=len(xs),
        is_deployed=True,
        weapons=[dict(SWORD), dict(PISTOL)],
        models=[Model(model_id=f"{instance_id}-{index}", x=x, y=10, wounds=1, base_size=1.0) for index, x in enumerate(xs)],
    )


def units_at_gap(gap: float) -> tuple[BoardUnit, BoardUnit]:
    """Unit A's front model and unit B's nearest model are `gap` inches apart, base to
    base. Each unit's other model trails far behind, so the unit centres are 10" apart
    when the gap is 1.9"."""
    front_b = 1 + 1 + gap  # A's front model at x=1, plus a base radius each side.
    unit_a = strung_out("a", 1, [0, 1])
    unit_b = strung_out("b", 2, [front_b, 20 - front_b + 1])
    return unit_a, unit_b


class TestTheMeasurement:
    def test_unit_centres_10_inches_apart_with_models_1_9_inches_apart(self):
        unit_a, unit_b = units_at_gap(1.9)

        assert unit_b.x - unit_a.x == pytest.approx(10.0)
        assert get_closest_model_distance(unit_a, unit_b) == pytest.approx(1.9)
        assert within_engagement_range(unit_a, unit_b) is True

    def test_2_1_inches_between_the_closest_bases_is_not_engaged(self):
        assert within_engagement_range(*units_at_gap(2.1)) is False


class TestFightEligibility:
    def test_units_1_9_inches_apart_are_eligible_to_fight_even_with_centres_10_inches_apart(self):
        unit_a, unit_b = units_at_gap(1.9)
        game_state = GameState(phase="Fight", active_player=1, player_1_units=[unit_a], player_2_units=[unit_b])

        refresh_fight_activations(game_state, preferred_player=1)

        assert set(game_state.fight_available_unit_ids) == {"a", "b"}
        assert unit_a.is_in_melee is True
        assert unit_b.is_in_melee is True

    def test_units_2_1_inches_apart_are_not_eligible_to_fight(self):
        unit_a, unit_b = units_at_gap(2.1)
        game_state = GameState(phase="Fight", active_player=1, player_1_units=[unit_a], player_2_units=[unit_b])

        refresh_fight_activations(game_state, preferred_player=1)

        assert game_state.fight_available_unit_ids == []
        assert unit_a.is_in_melee is False


def fight_game(gap: float, **overrides) -> str:
    unit_a, unit_b = units_at_gap(gap)
    state = EngineEndTurnRequest(**{
        "turn": 2,
        "phase": "Fight",
        "active_player": 1,
        "player_1_units": [asdict(unit_a)],
        "player_2_units": [asdict(unit_b)],
        "fight_available_unit_ids": ["a"],
        "fight_active_player": 1,
        **overrides,
    }).model_dump()
    session = ACTIVE_GAMES.create(state, {1: "astra-militarum", 2: "orks"})
    session.issue_player_token(2)
    session.player_2_joined = True
    return session.game_id


def act(game_id: str, action: str, **action_data) -> dict:
    session = ACTIVE_GAMES.get(game_id)
    actor_id = action_data.get("attacker_id") or action_data.get("unit_id")
    actor = next(
        (unit for unit in [*session.state["player_1_units"], *session.state["player_2_units"]]
         if unit.get("instance_id") == actor_id),
        None,
    )
    player_id = int(actor["team"]) if actor is not None else int(session.state.get("active_player", 1))
    request = EngineActionRequest(game_id=game_id, player_id=player_id, action_data=action_data)
    api.authenticated_engine_action(request, f"Bearer {session.player_tokens[player_id]}")
    return ENDPOINTS[f"/api/engine/{action}"](request)


class TestMeleeTargets:
    def test_a_unit_can_make_melee_attacks_against_an_enemy_1_9_inches_away(self):
        game_id = fight_game(1.9)

        result = act(game_id, "shoot", attacker_id="a", target_id="b", weapon_index=0)["combat_result"]

        assert result["weapon_names"] == ["Sword"]

    def test_an_enemy_2_1_inches_away_cannot_be_attacked_in_melee(self):
        game_id = fight_game(2.1)

        with pytest.raises(HTTPException, match="not within Engagement Range"):
            act(game_id, "shoot", attacker_id="a", target_id="b", weapon_index=0)


class TestEveryPhaseAgrees:
    def test_pile_in_eligibility_uses_the_same_measurement(self):
        game_id = fight_game(1.9, phase="Charge", fight_available_unit_ids=[], fight_active_player=1)

        state = act(game_id, "start-fight")["game_state"]

        assert set(state["fight_pile_in_unit_ids"]) == {"a", "b"}

    def test_shooting_treats_the_same_units_as_engaged(self):
        # 1.9" apart: the shooting unit is engaged, so it may only fire Pistols at b.
        game_id = fight_game(1.9, phase="Shooting", fight_available_unit_ids=[], fight_active_player=1)

        result = act(game_id, "shoot", attacker_id="a", target_id="b")["combat_result"]

        assert result["weapon_names"] == ["Pistol"]

    def test_a_move_cannot_end_where_the_fight_phase_would_count_it_as_engaged(self):
        unit_a, unit_b = units_at_gap(3.0)
        state = EngineEndTurnRequest(
            turn=2, phase="Movement", active_player=1,
            player_1_units=[asdict(unit_a)], player_2_units=[asdict(unit_b)],
        ).model_dump()
        game_id = ACTIVE_GAMES.create(state, {1: "astra-militarum", 2: "orks"}).game_id
        start_x = ACTIVE_GAMES.get(game_id).state["player_1_units"][0]["x"]

        # Moving 1.1" forward would leave 1.9" between the closest bases.
        with pytest.raises(HTTPException, match="Engagement Range"):
            act(game_id, "move-unit", unit_id="a", x=start_x + 1.1, y=10)
