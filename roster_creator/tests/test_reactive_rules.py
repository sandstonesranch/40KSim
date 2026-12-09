from dataclasses import asdict
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from roster_creator.api import (
    EngineChargeRequest,
    EngineDeployUnitRequest,
    EngineEndTurnRequest,
    EngineGrenadeRequest,
    EngineMovementOverwatchRequest,
    EngineTeleportAssaultRequest,
    EngineUnitDestroyedRequest,
    deploy_engine_unit,
    end_engine_turn,
    register_engine_unit_destruction,
    resolve_engine_charge,
    resolve_engine_grenade,
    resolve_engine_movement_overwatch,
    score_engine_primary,
    start_engine_fight,
    use_engine_teleport_assault,
)
from roster_creator.engine import state as engine_state
from roster_creator.engine.state import (
    BoardUnit,
    GameState,
    get_model_count,
    attempt_cult_ambush,
    calculate_primary_score,
)

GK_RULE = {"faction_id": "grey-knights", "owner_player_id": 1}
GUN = {"name": "Gun", "range": 24, "A": 1, "BS": 3, "S": 4, "AP": 0, "D": 1, "keywords": []}


def make_unit(instance_id: str, team: int = 1, x: float = 0.0, **overrides) -> BoardUnit:
    values = {
        "name": instance_id,
        "current_wounds": 10,
        "max_wounds": 10,
        "max_models": 10,
        "model_count": 10,
        "is_deployed": True,
        **overrides,
    }
    return BoardUnit(instance_id=instance_id, team=team, x=x, y=5.0, **values)


def knight(instance_id: str, x: float = 0.0, **overrides) -> BoardUnit:
    return make_unit(instance_id, x=x, faction_id="grey-knights", **overrides)


def cultist(instance_id: str = "neophytes", team: int = 1, x: float = 0.0, **overrides) -> BoardUnit:
    return make_unit(instance_id, team=team, x=x, faction_id="genestealer-cults", **overrides)


def request_state(player_1=(), player_2=(), **overrides) -> dict:
    return {
        "turn": 2,
        "phase": "Command",
        "active_player": 1,
        "player_1_units": [asdict(unit) for unit in player_1],
        "player_2_units": [asdict(unit) for unit in player_2],
        **overrides,
    }


def teleport(units, instance_ids, **overrides) -> dict:
    return use_engine_teleport_assault(EngineTeleportAssaultRequest(
        **request_state(
            units,
            active_army_rules=[GK_RULE],
            teleport_assault_available=True,
            **overrides,
        ),
        instance_ids=instance_ids,
    ))


def destroy(destroyed: BoardUnit, killer: BoardUnit, roll: int, **overrides) -> dict:
    """Report destroyed being killed by killer, with the D6 fixed to roll."""
    with patch.object(engine_state.random, "randint", return_value=roll):
        return register_engine_unit_destruction(EngineUnitDestroyedRequest(
            **request_state(
                [destroyed] if destroyed.team == 1 else [killer],
                [killer] if destroyed.team == 1 else [destroyed],
                phase="Shooting",
                active_player=killer.team,
                **overrides,
            ),
            destroyed_unit_id=destroyed.instance_id,
            destroyer_id=killer.instance_id,
        ))["game_state"]


class TestTeleportAssault:
    def test_end_of_opponents_turn_offers_it_to_grey_knights(self):
        result = end_engine_turn(EngineEndTurnRequest(**request_state(
            [knight("strikes")],
            [],
            phase="Fight",
            active_player=2,
            active_army_rules=[GK_RULE],
        )))

        assert result["active_player"] == 1
        assert result["phase"] == "Command"
        assert result["teleport_assault_available"] is True

    def test_not_offered_when_the_grey_knights_turn_ends(self):
        result = end_engine_turn(EngineEndTurnRequest(**request_state(
            [knight("strikes")],
            [],
            phase="Fight",
            active_player=1,
            active_army_rules=[GK_RULE],
        )))

        assert result["active_player"] == 2
        assert result["teleport_assault_available"] is False

    def test_not_offered_to_other_armies(self):
        result = end_engine_turn(EngineEndTurnRequest(**request_state(
            [make_unit("marines")],
            [],
            phase="Fight",
            active_player=2,
            active_army_rules=[{"faction_id": "adeptus-astartes", "owner_player_id": 1}],
        )))

        assert result["teleport_assault_available"] is False

    def test_moves_selected_units_into_reserves(self):
        result = teleport(
            [knight("a"), knight("b", x=5.0), knight("c", x=10.0), knight("stays", x=15.0)],
            ["a", "b", "c"],
        )

        by_id = {unit["instance_id"]: unit for unit in result["player_1_units"]}
        for instance_id in ("a", "b", "c"):
            assert by_id[instance_id]["is_in_reserves"] is True
            assert by_id[instance_id]["is_deployed"] is False
        assert by_id["stays"]["is_in_reserves"] is False
        assert by_id["stays"]["is_deployed"] is True
        assert result["teleport_assault_available"] is False

    def test_wounds_carry_over_into_reserves(self):
        result = teleport([knight("a", current_wounds=4, model_count=4)], ["a"])

        assert result["player_1_units"][0]["current_wounds"] == 4

    def test_declining_with_no_units_closes_the_prompt(self):
        result = teleport([knight("a")], [])

        assert result["player_1_units"][0]["is_deployed"] is True
        assert result["teleport_assault_available"] is False

    def test_cannot_be_used_twice(self):
        first = teleport([knight("a"), knight("b", x=5.0)], ["a"])
        with pytest.raises(HTTPException) as error:
            use_engine_teleport_assault(EngineTeleportAssaultRequest(
                **first,
                instance_ids=["b"],
            ))
        assert error.value.status_code == 409

    def test_moving_on_from_command_closes_the_prompt(self):
        result = score_engine_primary(EngineEndTurnRequest(**request_state(
            [knight("a")],
            active_army_rules=[GK_RULE],
            teleport_assault_available=True,
        )))["game_state"]

        assert result["teleport_assault_available"] is False

    @pytest.mark.parametrize(
        ("instance_ids", "expected"),
        [
            (["a", "b", "c", "d"], "at most 3"),
            (["a", "a"], "twice"),
            (["enemy"], "does not belong"),
            (["missing"], "does not belong"),
            (["reserves"], "not on the battlefield"),
            (["dead"], "not on the battlefield"),
            (["embarked"], "not on the battlefield"),
            (["transport"], "embarked in it"),
        ],
    )
    def test_rejects_invalid_selections(self, instance_ids, expected):
        units = [
            knight("a"),
            knight("b"),
            knight("c"),
            knight("d"),
            knight("reserves", is_in_reserves=True, is_deployed=False),
            knight("dead", current_wounds=0),
            knight("embarked", is_embarked=True),
            knight("transport", embarked_units=["embarked"]),
        ]
        with pytest.raises(HTTPException) as error:
            use_engine_teleport_assault(EngineTeleportAssaultRequest(
                **request_state(
                    units,
                    [make_unit("enemy", team=2)],
                    active_army_rules=[GK_RULE],
                    teleport_assault_available=True,
                ),
                instance_ids=instance_ids,
            ))
        assert error.value.status_code == 422
        assert expected in error.value.detail

    def test_rejects_other_armies(self):
        with pytest.raises(HTTPException) as error:
            use_engine_teleport_assault(EngineTeleportAssaultRequest(
                **request_state([make_unit("marines")], teleport_assault_available=True),
                instance_ids=["marines"],
            ))
        assert error.value.status_code == 422

    @pytest.mark.parametrize(
        "overrides",
        [{"phase": "Movement", "teleport_assault_available": True}, {"teleport_assault_available": False}],
    )
    def test_rejects_use_outside_the_handoff(self, overrides):
        with pytest.raises(HTTPException) as error:
            use_engine_teleport_assault(EngineTeleportAssaultRequest(
                **request_state([knight("a")], active_army_rules=[GK_RULE], **overrides),
                instance_ids=["a"],
            ))
        assert error.value.status_code == 409

    def test_teleported_unit_can_deep_strike_back_in(self):
        pulled = teleport([knight("a"), knight("b", x=5.0)], ["a"])

        result = deploy_engine_unit(EngineDeployUnitRequest(
            **{**pulled, "phase": "Movement"},
            unit_id="a",
            x=40.0,
            y=30.0,
        ))

        unit = result["player_1_units"][0]
        assert (unit["x"], unit["y"]) == (40.0, 30.0)
        assert unit["is_deployed"] is True
        assert unit["is_in_reserves"] is False
        assert unit["has_moved"] is True


class TestCultAmbush:
    @pytest.mark.parametrize("roll", [4, 5, 6])
    def test_returns_to_reserves_on_a_four_plus(self, roll):
        result = destroy(cultist(), make_unit("killer", team=2), roll)

        unit = result["player_1_units"][0]
        assert unit["is_in_reserves"] is True
        assert unit["is_deployed"] is False
        assert unit["current_wounds"] == 10
        assert unit["model_count"] == 10
        assert result["cult_ambush_log"] == [
            {"unit_id": "neophytes", "unit_name": "neophytes", "roll": roll},
        ]

    @pytest.mark.parametrize("roll", [1, 2, 3])
    def test_stays_dead_on_a_one_to_three(self, roll):
        result = destroy(cultist(), make_unit("killer", team=2), roll)

        unit = result["player_1_units"][0]
        assert unit["is_in_reserves"] is False
        assert unit["is_deployed"] is True
        assert result["cult_ambush_log"] == []

    def test_returns_at_full_wounds_and_models(self):
        unit = cultist(current_wounds=0, model_count=0, max_wounds=20, max_models=10, wounds_per_model=2)

        with patch.object(engine_state.random, "randint", return_value=4):
            assert attempt_cult_ambush(GameState(player_1_units=[unit]), unit) is True

        assert unit.current_wounds == 20
        assert get_model_count(unit) == 10

    def test_unit_cannot_ambush_twice(self):
        killer = make_unit("killer", team=2, x=60.0)
        first = destroy(cultist(), killer, 6)
        assert first["player_1_units"][0]["has_ambushed"] is True

        # The unit Deep Strikes back in, so the flag has to survive the round trip.
        redeployed = deploy_engine_unit(EngineDeployUnitRequest(
            **{**first, "phase": "Movement", "active_player": 1},
            unit_id="neophytes",
            x=20.0,
            y=30.0,
        ))
        assert redeployed["player_1_units"][0]["has_ambushed"] is True

        with patch.object(engine_state.random, "randint", return_value=6) as roll:
            second = register_engine_unit_destruction(EngineUnitDestroyedRequest(
                **{**redeployed, "phase": "Shooting", "active_player": 2},
                destroyed_unit_id="neophytes",
                destroyer_id="killer",
            ))["game_state"]

        roll.assert_not_called()
        unit = second["player_1_units"][0]
        assert unit["is_in_reserves"] is False
        assert unit["is_deployed"] is True
        assert second["cult_ambush_log"] == []

    def test_failed_roll_does_not_mark_the_unit_as_ambushed(self):
        result = destroy(cultist(), make_unit("killer", team=2), 3)

        assert result["player_1_units"][0]["has_ambushed"] is False

    def test_other_factions_never_roll(self):
        with patch.object(engine_state.random, "randint", return_value=6) as roll:
            assert attempt_cult_ambush(GameState(), make_unit("marines", faction_id="space-marines")) is False
        roll.assert_not_called()

    def test_returned_unit_loses_combat_state(self):
        unit = cultist(
            current_wounds=0,
            model_count=0,
            judgement_tokens=2,
            is_battle_shocked=True,
            has_charged=True,
            has_fought=True,
            is_in_melee=True,
            active_auras=["anything"],
        )
        game_state = GameState(player_1_units=[unit], fight_available_unit_ids=["neophytes", "other"])

        with patch.object(engine_state.random, "randint", return_value=4):
            assert attempt_cult_ambush(game_state, unit) is True

        assert unit.judgement_tokens == 0
        assert unit.is_battle_shocked is False
        assert unit.has_charged is False
        assert unit.has_fought is False
        assert unit.is_in_melee is False
        assert unit.active_auras == []
        assert game_state.fight_available_unit_ids == ["other"]

    def test_returned_unit_can_deep_strike_next_turn(self):
        returned = destroy(cultist(), make_unit("killer", team=2, x=60.0), 4)

        result = deploy_engine_unit(EngineDeployUnitRequest(
            **{**returned, "phase": "Movement", "active_player": 1},
            unit_id="neophytes",
            x=20.0,
            y=30.0,
        ))

        unit = result["player_1_units"][0]
        assert (unit["x"], unit["y"]) == (20.0, 30.0)
        assert unit["is_deployed"] is True
        assert unit["is_in_reserves"] is False

    def test_deep_strike_must_stay_nine_inches_from_enemies(self):
        returned = destroy(cultist(), make_unit("killer", team=2, x=20.0), 4)

        with pytest.raises(HTTPException) as error:
            deploy_engine_unit(EngineDeployUnitRequest(
                **{**returned, "phase": "Movement", "active_player": 1},
                unit_id="neophytes",
                x=25.0,
                y=5.0,
            ))
        assert error.value.status_code == 422

    def test_returned_unit_does_not_score_or_fight_from_reserves(self):
        unit = cultist(is_in_reserves=True, is_deployed=False, objective_control=5)
        enemy = make_unit("enemy", team=2)
        game_state = GameState(
            player_1_units=[unit],
            player_2_units=[enemy],
            objectives=[{"id": 1, "x": 4.0, "y": 9.0, "controlled_by": 0}],
        )

        assert calculate_primary_score(game_state, 1) == 0

        result = start_engine_fight(EngineEndTurnRequest(**request_state([unit], [enemy], phase="Charge")))
        assert result["fight_available_unit_ids"] == []

    def test_returned_unit_can_be_destroyed_and_score_blood_tithe_again(self):
        killer = make_unit("killer", team=2, faction_id="world-eaters")
        first = destroy(cultist(), killer, 4, blood_tithe_player=2)
        assert first["blood_tithe_points"] == 1
        assert first["blood_tithe_registered_destructions"] == []

        first["player_1_units"][0].update(is_deployed=True, is_in_reserves=False)
        with patch.object(engine_state.random, "randint", return_value=1):
            second = register_engine_unit_destruction(EngineUnitDestroyedRequest(
                **first,
                destroyed_unit_id="neophytes",
                destroyer_id="killer",
            ))
        assert second["blood_tithe_points"] == 2

    def test_killing_a_votann_unit_still_awards_its_token(self):
        result = destroy(
            make_unit("hearthkyn", faction_id="leagues-of-votann"),
            make_unit("killer", team=2),
            6,
        )

        assert result["player_2_units"][0]["judgement_tokens"] == 1
        assert result["cult_ambush_log"] == []

    def test_grenade_kill_triggers_it(self):
        thrower = make_unit("thrower", team=2, keywords=["Grenades"])
        victim = cultist(x=5.0, current_wounds=1, max_wounds=1, max_models=1, model_count=1)
        with patch.object(engine_state.random, "randint", return_value=6):
            result = resolve_engine_grenade(EngineGrenadeRequest(
                **request_state(
                    [victim],
                    [thrower],
                    phase="Shooting",
                    active_player=2,
                    player_2_cp=1,
                ),
                attacker_id="thrower",
                target_id="neophytes",
            ))

        unit = result["game_state"]["player_1_units"][0]
        assert unit["is_in_reserves"] is True
        assert unit["current_wounds"] == 1
        assert len(result["game_state"]["cult_ambush_log"]) == 1


class TestCultAmbushDuringACharge:
    def charge(self, charger: BoardUnit, shooter: BoardUnit, roll: int = 4) -> dict:
        outcome = {"damage": charger.current_wounds, "mortal_damage": 0}
        with (
            patch("roster_creator.api.calculate_shooting_volley", return_value=outcome),
            patch.object(engine_state.random, "randint", return_value=roll),
        ):
            return resolve_engine_charge(EngineChargeRequest(
                **request_state(
                    [charger],
                    [shooter],
                    phase="Charge",
                    player_2_cp=1,
                ),
                attacker_id=charger.instance_id,
                attacker_name=charger.name,
                target_id=shooter.instance_id,
                target_name=shooter.name,
                distance=5.0,
            ))

    def test_overwatch_kill_can_return_the_charger_to_reserves(self):
        # 15.08/15.09: shooter and target must both be unengaged.
        shooter = make_unit("shooter", team=2, x=15.0, weapons=[dict(GUN)])
        charger = cultist()
        charger.has_moved = True
        outcome = {"damage": charger.current_wounds, "mortal_damage": 0}

        with (
            patch("roster_creator.api.calculate_shooting_volley", return_value=outcome),
            patch.object(engine_state.random, "randint", return_value=4),
        ):
            result = resolve_engine_movement_overwatch(EngineMovementOverwatchRequest(
                **request_state(
                    [charger],
                    [shooter],
                    phase="Overwatch",
                    player_2_cp=1,
                ),
                decision="yes",
                shooter_id=shooter.instance_id,
                target_id=charger.instance_id,
            ))

        unit = result["game_state"]["player_1_units"][0]
        assert unit["is_in_reserves"] is True
        assert unit["current_wounds"] == 10
        assert len(result["game_state"]["cult_ambush_log"]) == 1

    def test_returned_charger_cannot_finish_its_charge(self):
        shooter = make_unit("shooter", team=2, x=5.0, weapons=[dict(GUN)])
        returned = cultist(is_in_reserves=True, is_deployed=False)

        result = self.charge(returned, shooter)

        assert result["charge_result"]["success"] is False
        assert result["charge_result"]["rolls"] == []
