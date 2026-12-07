from dataclasses import asdict
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from roster_creator.api import (
    EngineBattleShockRequest,
    resolve_engine_battle_shock_tests,
    EngineChargeRequest,
    EngineCombatRerollRequest,
    EngineEndTurnRequest,
    EngineIssueOrderRequest,
    EngineMiracleCombatRequest,
    EngineMoveUnitRequest,
    EngineShootRequest,
    EngineSpendMiracleDieRequest,
    EngineSpendPainTokensRequest,
    EngineUnitDestroyedRequest,
    end_engine_turn,
    finish_engine_deployment,
    issue_engine_order,
    move_engine_unit,
    register_engine_unit_destruction,
    resolve_engine_charge,
    shoot_engine_attack,
    spend_engine_miracle_die,
    spend_engine_pain_tokens,
    substitute_engine_miracle_combat_roll,
)
from roster_creator.engine import state as engine_state
from roster_creator.engine.state import BoardUnit, calculate_shooting, create_game_from_rosters

GUARD_RULE = {"faction_id": "astra-militarum", "owner_player_id": 1}
GUN = {"name": "Gun", "range": 24, "A": 1, "BS": 3, "S": 4, "AP": 0, "D": 1, "keywords": []}
SWORD = {"name": "Sword", "range": "Melee", "A": 1, "WS": 3, "S": 4, "AP": 0, "D": 1, "keywords": []}


def make_unit(instance_id: str, team: int = 1, x: float = 0.0, y: float = 5.0, **overrides) -> BoardUnit:
    values = {
        "name": instance_id,
        "current_wounds": 10,
        "max_wounds": 10,
        "max_models": 10,
        "model_count": 10,
        "is_deployed": True,
        **overrides,
    }
    return BoardUnit(instance_id=instance_id, team=team, x=x, y=y, **values)


def officer(instance_id: str = "castellan", x: float = 0.0, **overrides) -> BoardUnit:
    return make_unit(instance_id, x=x, faction_id="astra-militarum", keywords=["Infantry", "Officer"], **overrides)


def request_state(player_1=(), player_2=(), **overrides) -> dict:
    return {
        "turn": 2,
        "phase": "Command",
        "active_player": 1,
        "player_1_units": [asdict(unit) for unit in player_1],
        "player_2_units": [asdict(unit) for unit in player_2],
        **overrides,
    }


def order(units, officer_id="castellan", target_id="squad", name="Take Aim!", **overrides) -> dict:
    return issue_engine_order(EngineIssueOrderRequest(
        **request_state(units, active_army_rules=[GUARD_RULE], **overrides),
        officer_id=officer_id,
        target_id=target_id,
        order=name,
    ))


def by_id(state: dict, team: int = 1) -> dict:
    return {unit["instance_id"]: unit for unit in state[f"player_{team}_units"]}


class TestVoiceOfCommand:
    def test_officer_can_order_a_unit_within_six_inches(self):
        result = order([officer(), make_unit("squad", x=6.0)])

        assert by_id(result)["squad"]["turn_buffs"] == ["take-aim"]
        assert result["orders_issued"] == ["castellan"]

    def test_unit_beyond_six_inches_cannot_be_ordered(self):
        with pytest.raises(HTTPException) as error:
            order([officer(), make_unit("squad", x=6.5)])

        assert error.value.status_code == 422
        assert "within 6 inches" in error.value.detail

    def test_officer_cannot_order_itself(self):
        with pytest.raises(HTTPException) as error:
            order([officer()], target_id="castellan")

        assert "itself" in error.value.detail

    def test_orders_ability_can_issue_orders_without_the_officer_keyword(self):
        lance = make_unit("lance", has_orders_ability=True)

        result = order([lance, make_unit("squad", x=1.0)], officer_id="lance")

        assert by_id(result)["squad"]["turn_buffs"] == ["take-aim"]

    def test_cadian_command_squad_gets_voice_of_command_from_the_dataset(self):
        def roster(faction, datasheet):
            return {
                "faction_id": faction,
                "detachment_id": "none",
                "entries": [{"instance_id": "u", "datasheet_id": datasheet, "size": 1, "wargear": []}],
            }

        state = create_game_from_rosters(
            roster("astra-militarum", "cadian-command-squad"),
            roster("orks", "boyz"),
        )

        command_squad = state.player_1_units[0]
        assert command_squad.has_orders_ability is True
        assert state.player_2_units[0].has_orders_ability is False

    def test_unit_without_keyword_or_ability_cannot_give_orders(self):
        with pytest.raises(HTTPException) as error:
            order([make_unit("sergeant"), make_unit("squad", x=1.0)], officer_id="sergeant")

        assert "Officer" in error.value.detail

    def test_each_officer_gives_one_order_per_turn(self):
        with pytest.raises(HTTPException) as error:
            order(
                [officer(), make_unit("squad", x=1.0)],
                orders_issued=["castellan"],
            )

        assert "already issued" in error.value.detail

    def test_two_officers_cannot_stack_the_same_order(self):
        with pytest.raises(HTTPException) as error:
            order([officer(), make_unit("squad", x=1.0, turn_buffs=["take-aim"])])

        assert "already has" in error.value.detail

    @pytest.mark.parametrize(
        "off_board",
        [{"current_wounds": 0}, {"is_in_reserves": True, "is_deployed": False}],
    )
    def test_officer_must_be_on_the_battlefield(self, off_board):
        with pytest.raises(HTTPException) as error:
            order([officer(**off_board), make_unit("squad", x=1.0)])

        assert error.value.status_code == 422

    def test_enemy_unit_cannot_be_ordered(self):
        with pytest.raises(HTTPException):
            issue_engine_order(EngineIssueOrderRequest(
                **request_state(
                    [officer()],
                    [make_unit("enemy", team=2, x=1.0)],
                    active_army_rules=[GUARD_RULE],
                ),
                officer_id="castellan",
                target_id="enemy",
                order="Take Aim!",
            ))

    def test_other_armies_cannot_issue_orders(self):
        with pytest.raises(HTTPException) as error:
            issue_engine_order(EngineIssueOrderRequest(
                **request_state([officer(), make_unit("squad", x=1.0)]),
                officer_id="castellan",
                target_id="squad",
                order="Take Aim!",
            ))

        assert "Astra Militarum" in error.value.detail

    def test_orders_are_limited_to_the_command_phase(self):
        with pytest.raises(HTTPException) as error:
            order([officer(), make_unit("squad", x=1.0)], phase="Movement")

        assert error.value.status_code == 409

    def test_take_aim_improves_ranged_hit_rolls_only(self):
        ordered = lambda: make_unit("squad", turn_buffs=["take-aim"])

        assert calculate_shooting(ordered(), make_unit("t", team=2), dict(GUN))["hit_target"] == 2
        assert calculate_shooting(ordered(), make_unit("t", team=2), dict(SWORD))["hit_target"] == 3
        assert calculate_shooting(make_unit("squad"), make_unit("t", team=2), dict(GUN))["hit_target"] == 3

    def test_take_aim_reaches_combat_through_the_shoot_endpoint(self):
        result = shoot_engine_attack(EngineShootRequest(
            attacker_id="squad",
            attacker_name="Squad",
            attacker_turn_buffs=["take-aim"],
            target_id="t",
            target_name="T",
            target_x=5.0,
            target_current_wounds=10,
            target_max_wounds=10,
            target_model_count=10,
            weapon=dict(GUN),
        ))

        assert result["hit_target"] == 2

    def move(self, x: float, buffs=(), advance: bool = True, bonus: float = 0.0) -> dict:
        return move_engine_unit(EngineMoveUnitRequest(
            **request_state([make_unit("squad", movement=6.0, turn_buffs=list(buffs))], phase="Movement"),
            unit_id="squad",
            x=x,
            y=5.0,
            advance_move=advance,
            movement_bonus=bonus,
        ))

    def test_move_order_advance_adds_six_inches_without_a_roll(self):
        result = self.move(12.0, buffs=["move-move-move"])

        assert by_id(result)["squad"]["x"] == 12.0
        assert by_id(result)["squad"]["has_advanced"] is True

    def test_move_order_advance_stops_at_six_extra_inches(self):
        with pytest.raises(HTTPException):
            self.move(12.5, buffs=["move-move-move"])

    def test_move_order_ignores_a_submitted_advance_roll(self):
        with pytest.raises(HTTPException):
            self.move(13.0, buffs=["move-move-move"], bonus=6.0 + 3.0)

    def test_move_order_gives_nothing_on_a_normal_move(self):
        with pytest.raises(HTTPException):
            self.move(7.0, buffs=["move-move-move"], advance=False)

    def test_advancing_without_the_order_still_uses_the_roll(self):
        assert by_id(self.move(9.0, bonus=3.0))["squad"]["x"] == 9.0
        with pytest.raises(HTTPException):
            self.move(12.0, bonus=3.0)

    def test_orders_last_until_the_end_of_the_players_turn(self):
        squad = make_unit("squad", turn_buffs=["take-aim"])
        enemy = make_unit("enemy", team=2, turn_buffs=["other"])

        result = end_engine_turn(EngineEndTurnRequest(**request_state(
            [squad],
            [enemy],
            phase="Fight",
            orders_issued=["castellan"],
        )))

        assert by_id(result)["squad"]["turn_buffs"] == []
        assert by_id(result, 2)["enemy"]["turn_buffs"] == ["other"]
        assert result["orders_issued"] == []


def combat_payload(stage: str = "hit", player: int = 1, **overrides) -> dict:
    values = {
        "stage": stage,
        "rerolling_player": player,
        "player_1_cp": 3,
        "player_2_cp": 3,
        "hit_rolls": [1, 5],
        "hit_results": [False, True],
        "hit_target": 3,
        "wound_rolls": [2],
        "wound_results": [False],
        "wound_target": 4,
        "save_rolls": [],
        "save_results": [],
        "save_target": 4,
        "damage_per_wound": 1,
        "attacker_name": "A",
        "target_name": "T",
    }
    values.update(overrides)
    return values


def miracle_combat(pool, die_index=0, roll_index=0, unit_id="sisters", combat=None, **state):
    return substitute_engine_miracle_combat_roll(EngineMiracleCombatRequest(
        game_state=EngineEndTurnRequest(**request_state(
            [make_unit("sisters")],
            phase="Shooting",
            miracle_dice_player=1,
            miracle_dice_pool=pool,
            **state,
        )),
        combat=EngineCombatRerollRequest(**(combat or combat_payload())),
        die_index=die_index,
        roll_index=roll_index,
        unit_id=unit_id,
    ))


class TestActsOfFaith:
    def test_spending_removes_the_die_and_applies_its_value_to_the_roll(self):
        result = miracle_combat([2, 6, 4], die_index=1)

        assert result["value"] == 6
        assert result["game_state"]["miracle_dice_pool"] == [2, 4]
        assert result["combat_result"]["hit_rolls"] == [6, 5]
        assert result["combat_result"]["hit_results"] == [True, True]

    def test_player_chooses_which_roll_to_replace(self):
        payload = combat_payload(hit_rolls=[1, 1, 2], hit_results=[False, False, False])

        result = miracle_combat([6], roll_index=2, combat=payload)

        assert result["combat_result"]["hit_rolls"] == [1, 1, 6]
        assert result["combat_result"]["hit_results"] == [False, False, True]

    def test_a_successful_roll_can_be_replaced_to_fish_for_a_critical_hit(self):
        payload = combat_payload(
            hit_rolls=[1, 4],
            hit_results=[False, True],
            weapon_keywords=["Sustained Hits 1"],
            wound_rolls=[2],
            wound_results=[False],
        )

        result = miracle_combat([6], roll_index=1, combat=payload)["combat_result"]

        assert result["hit_rolls"] == [1, 6]
        assert result["additional_hits"] == 1
        assert result["hits"] == 2
        assert len(result["wound_rolls"]) == 2

    def test_a_critical_wound_can_be_fished_for_devastating_wounds(self):
        payload = combat_payload(
            stage="wound",
            weapon_keywords=["Devastating Wounds"],
            wound_rolls=[2, 5],
            wound_results=[False, True],
        )

        result = miracle_combat([6], roll_index=1, combat=payload)["combat_result"]

        assert result["wound_rolls"] == [2, 6]
        assert result["devastating_wounds"] == 1
        assert result["mortal_wounds"] == 1

    def test_a_low_die_can_still_fail_the_roll(self):
        result = miracle_combat([2])

        assert result["combat_result"]["hit_rolls"] == [2, 5]
        assert result["combat_result"]["hit_results"] == [False, True]

    def test_downstream_results_are_recalculated(self):
        result = miracle_combat([6])

        assert result["combat_result"]["hits"] == 2
        assert len(result["combat_result"]["wound_rolls"]) == 2

    def test_a_wound_roll_can_be_substituted_without_changing_hits(self):
        result = miracle_combat([6], combat=combat_payload(stage="wound"))

        assert result["combat_result"]["wound_rolls"] == [6]
        assert result["combat_result"]["hit_rolls"] == [1, 5]

    def test_defending_player_can_substitute_a_save(self):
        payload = combat_payload(
            stage="save",
            save_rolls=[1, 2],
            save_results=[False, False],
            save_target=3,
            wound_rolls=[6, 6],
            wound_results=[True, True],
        )
        result = miracle_combat([5], roll_index=1, combat=payload, active_player=2)

        assert result["combat_result"]["save_rolls"] == [1, 5]
        assert result["combat_result"]["save_results"] == [False, True]
        assert result["combat_result"]["failed_saves"] == 1

    def test_costs_no_command_points(self):
        result = miracle_combat([6])

        assert result["game_state"]["player_1_cp"] == 0
        assert "player_1_cp" not in result["combat_result"]

    def test_limited_to_one_act_per_phase_per_unit(self):
        first = miracle_combat([6, 6])

        with pytest.raises(HTTPException) as error:
            substitute_engine_miracle_combat_roll(EngineMiracleCombatRequest(
                game_state=EngineEndTurnRequest(**first["game_state"]),
                combat=EngineCombatRerollRequest(**combat_payload(stage="wound")),
                die_index=0,
                roll_index=0,
                unit_id="sisters",
            ))

        assert "already performed" in error.value.detail

    def test_a_different_unit_or_phase_can_still_act(self):
        first = miracle_combat([6, 6])["game_state"]

        next_phase = substitute_engine_miracle_combat_roll(EngineMiracleCombatRequest(
            game_state=EngineEndTurnRequest(**{**first, "phase": "Fight"}),
            combat=EngineCombatRerollRequest(**combat_payload()),
            die_index=0,
            roll_index=0,
            unit_id="sisters",
        ))

        assert next_phase["game_state"]["miracle_dice_pool"] == []

    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [
            ({"die_index": 5}, "outside the available pool"),
            ({"roll_index": 9}, "no hit roll"),
            ({"unit_id": "stranger"}, "friendly unit"),
        ],
    )
    def test_rejects_invalid_requests_and_keeps_the_die(self, kwargs, expected):
        with pytest.raises(HTTPException) as error:
            miracle_combat([6], **kwargs)

        assert expected in error.value.detail

    def test_other_armies_cannot_spend_them(self):
        with pytest.raises(HTTPException) as error:
            substitute_engine_miracle_combat_roll(EngineMiracleCombatRequest(
                game_state=EngineEndTurnRequest(**request_state(
                    [make_unit("sisters")],
                    miracle_dice_player=2,
                    miracle_dice_pool=[6],
                )),
                combat=EngineCombatRerollRequest(**combat_payload()),
                die_index=0,
                roll_index=0,
                unit_id="sisters",
            ))

        assert "no Miracle Dice" in error.value.detail

    def test_battle_round_one_grants_a_die(self):
        with patch.object(engine_state.random, "randint", return_value=4):
            result = finish_engine_deployment(EngineEndTurnRequest(**request_state(
                [],
                [],
                phase="Deployment",
                active_player=2,
                miracle_dice_player=1,
            )))

        assert result["miracle_dice_pool"] == [4]

    def test_each_new_battle_round_grants_a_die(self):
        with patch.object(engine_state.random, "randint", return_value=3):
            result = end_engine_turn(EngineEndTurnRequest(**request_state(
                [],
                [],
                phase="Fight",
                active_player=2,
                miracle_dice_player=1,
                miracle_dice_pool=[6],
            )))

        assert result["miracle_dice_pool"] == [6, 3]

    def test_no_die_mid_round_or_after_the_last_round(self):
        mid_round = end_engine_turn(EngineEndTurnRequest(**request_state(
            [], [], phase="Fight", active_player=1, miracle_dice_player=1,
        )))
        final = end_engine_turn(EngineEndTurnRequest(**request_state(
            [], [], turn=5, phase="Fight", active_player=2, miracle_dice_player=1,
        )))

        assert mid_round["miracle_dice_pool"] == []
        assert final["miracle_dice_pool"] == []

    def test_other_armies_never_gain_dice(self):
        result = end_engine_turn(EngineEndTurnRequest(**request_state([], [], phase="Fight", active_player=2)))

        assert result["miracle_dice_pool"] == []

    def test_create_game_assigns_resources_to_the_right_player(self):
        def roster(faction, entry):
            return {
                "faction_id": faction,
                "detachment_id": "none",
                "entries": [{"instance_id": "u", "datasheet_id": entry, "size": 10, "wargear": []}],
            }

        state = create_game_from_rosters(
            roster("Adepta Sororitas", "battle-sisters-squad"),
            roster("drukhari", "kabalite-warriors"),
        )

        assert state.miracle_dice_player == 1
        assert state.pain_player == 2

    def charge(self, die: int, roll: int = 2, attacker_id: str = "sisters", **state) -> dict:
        target = make_unit("enemy", team=2, x=5.0)
        with patch.object(engine_state.random, "randint", return_value=roll):
            return resolve_engine_charge(EngineChargeRequest(
                **request_state([make_unit(attacker_id)], [target], phase="Charge", **state),
                attacker_id=attacker_id,
                attacker_name="Sisters",
                target_id="enemy",
                target_name="Enemy",
                distance=5.0,
                fate_die=die,
            ))

    def test_miracle_die_substitutes_for_a_charge_roll(self):
        reserved = spend_engine_miracle_die(EngineSpendMiracleDieRequest(
            **request_state(
                [make_unit("sisters")],
                phase="Charge",
                miracle_dice_player=1,
                miracle_dice_pool=[6, 1],
            ),
            die_index=0,
            unit_id="sisters",
        ))

        assert reserved["value"] == 6
        state = reserved["game_state"]
        assert state["miracle_dice_pool"] == [1]

        result = self.charge(
            6,
            miracle_dice_player=1,
            fate_die_value=state["fate_die_value"],
            fate_die_roll_type=state["fate_die_roll_type"],
            miracle_die_unit_id=state["miracle_die_unit_id"],
        )

        assert result["charge_result"]["rolls"] == [6, 2]
        assert result["game_state"]["fate_die_value"] is None
        assert result["game_state"]["miracle_die_unit_id"] is None

    def test_a_die_reserved_for_one_unit_cannot_be_used_by_another(self):
        with pytest.raises(HTTPException) as error:
            self.charge(
                6,
                attacker_id="other",
                miracle_dice_player=1,
                fate_die_value=6,
                fate_die_roll_type="charge",
                miracle_die_unit_id="sisters",
            )

        assert error.value.status_code == 409

    def test_miracle_die_endpoint_is_for_charge_rolls(self):
        with pytest.raises(HTTPException) as error:
            spend_engine_miracle_die(EngineSpendMiracleDieRequest(
                **request_state([make_unit("sisters")], phase="Shooting", miracle_dice_player=1, miracle_dice_pool=[6]),
                die_index=0,
                unit_id="sisters",
            ))

        assert error.value.status_code == 409

    def test_reserved_die_does_not_carry_over_when_the_turn_ends(self):
        result = end_engine_turn(EngineEndTurnRequest(**request_state(
            [],
            [],
            phase="Charge",
            fate_die_value=6,
            fate_die_roll_type="charge",
            miracle_die_unit_id="sisters",
        )))

        assert result["fate_die_value"] is None
        assert result["miracle_die_unit_id"] is None


def play_a_full_game(attacker_id: int = 1) -> tuple[list[tuple[int, int]], dict]:
    """Run deployment and every turn through the real endpoints."""
    state = request_state(
        [],
        [],
        turn=1,
        phase="Deployment",
        active_player=attacker_id,
        attacker_id=attacker_id,
        defender_id=3 - attacker_id,
        miracle_dice_player=1,
    )
    state = finish_engine_deployment(EngineEndTurnRequest(**state))
    state = finish_engine_deployment(EngineEndTurnRequest(**state))
    turns = []
    while state["winner"] is None:
        turns.append((state["turn"], state["active_player"]))
        state = end_engine_turn(EngineEndTurnRequest(**{**state, "phase": "Fight"}))
    return turns, state


class TestTurnOrder:
    @pytest.mark.parametrize("attacker_id", [1, 2])
    def test_player_one_takes_turn_one_whoever_deploys_first(self, attacker_id):
        turns, _ = play_a_full_game(attacker_id)

        assert turns[0] == (1, 1)

    def test_both_players_get_exactly_five_turns(self):
        turns, _ = play_a_full_game()

        assert turns == [(turn, player) for turn in range(1, 6) for player in (1, 2)]

    def test_game_ends_only_after_player_two_finishes_turn_five(self):
        turns, state = play_a_full_game()

        assert turns[-1] == (5, 2)
        assert state["winner"] == "Draw"

    def test_game_continues_after_player_one_finishes_turn_five(self):
        result = end_engine_turn(EngineEndTurnRequest(**request_state(
            [], [], turn=5, phase="Fight", active_player=1,
        )))

        assert result["winner"] is None
        assert (result["turn"], result["active_player"]) == (5, 2)

    def test_both_players_gain_command_points_for_the_first_turn(self):
        state = finish_engine_deployment(EngineEndTurnRequest(**request_state(
            [], [], turn=1, phase="Deployment", active_player=2,
        )))

        assert state["player_1_cp"] == 1
        assert state["player_2_cp"] == 1

    def test_a_full_game_grants_one_miracle_die_per_round(self):
        with patch.object(engine_state.random, "randint", return_value=4):
            _, state = play_a_full_game()

        assert state["miracle_dice_pool"] == [4] * 5

    def test_miracle_die_arrives_when_player_one_starts_a_round(self):
        result = end_engine_turn(EngineEndTurnRequest(**request_state(
            [], [], turn=1, phase="Fight", active_player=2, miracle_dice_player=1,
        )))

        assert (result["turn"], result["active_player"]) == (2, 1)
        assert len(result["miracle_dice_pool"]) == 1


class TestPowerFromPain:
    def destroy(self, victim_team: int = 2, **state) -> dict:
        killer_team = 3 - victim_team
        units = {
            victim_team: make_unit("victim", team=victim_team),
            killer_team: make_unit("killer", team=killer_team),
        }
        return register_engine_unit_destruction(EngineUnitDestroyedRequest(
            **request_state([units[1]], [units[2]], phase="Shooting", active_player=killer_team, **state),
            destroyed_unit_id="victim",
            destroyer_id="killer",
        ))["game_state"]

    def test_destroying_an_enemy_awards_a_token(self):
        assert self.destroy(pain_player=1)["pain_tokens"] == 1

    def test_losing_your_own_unit_awards_nothing(self):
        assert self.destroy(victim_team=1, pain_player=1)["pain_tokens"] == 0

    def test_other_armies_earn_nothing(self):
        assert self.destroy()["pain_tokens"] == 0

    def shock(self, roll: int, team: int, pain_player: int = 1) -> dict:
        wounded = make_unit("wounded", team=team, current_wounds=1, model_count=1, leadership=7)
        with patch.object(engine_state.random, "randint", return_value=roll):
            state = end_engine_turn(EngineEndTurnRequest(**request_state(
                [wounded] if team == 1 else [],
                [wounded] if team == 2 else [],
                phase="Fight",
                active_player=3 - team,
                pain_player=pain_player,
            )))
            # Tests are taken in the incoming player's Battle-shock step.
            return resolve_engine_battle_shock_tests(EngineBattleShockRequest(**state))["game_state"]

    def test_enemy_failing_battle_shock_awards_a_token(self):
        result = self.shock(roll=1, team=2)

        assert by_id(result, 2)["wounded"]["is_battle_shocked"] is True
        assert result["pain_tokens"] == 1

    def test_enemy_passing_battle_shock_awards_nothing(self):
        result = self.shock(roll=6, team=2)

        assert by_id(result, 2)["wounded"]["is_battle_shocked"] is False
        assert result["pain_tokens"] == 0

    def test_own_unit_failing_battle_shock_awards_nothing(self):
        assert self.shock(roll=1, team=1)["pain_tokens"] == 0

    def spend(self, tokens: int, buff: str, unit=None, **state) -> dict:
        return spend_engine_pain_tokens(EngineSpendPainTokensRequest(
            **request_state([unit or make_unit("wyches")], phase="Movement", pain_player=1, pain_tokens=tokens, **state),
            unit_id="wyches",
            buff=buff,
        ))

    @pytest.mark.parametrize(
        ("buff", "cost", "tag"),
        [("advance-charge", 1, "empower-advance-charge"), ("melee-hit", 2, "empower-melee-hit")],
    )
    def test_spending_deducts_the_cost_and_empowers_the_unit(self, buff, cost, tag):
        result = self.spend(3, buff)

        assert result["spent"] == cost
        assert result["game_state"]["pain_tokens"] == 3 - cost
        assert by_id(result["game_state"])["wyches"]["turn_buffs"] == [tag]

    def test_cannot_spend_more_than_you_have(self):
        with pytest.raises(HTTPException) as error:
            self.spend(1, "melee-hit")

        assert "Not enough" in error.value.detail

    def test_cannot_buy_the_same_empowerment_twice(self):
        with pytest.raises(HTTPException) as error:
            self.spend(3, "melee-hit", unit=make_unit("wyches", turn_buffs=["empower-melee-hit"]))

        assert "already has" in error.value.detail

    def test_only_the_drukhari_player_can_spend(self):
        with pytest.raises(HTTPException):
            spend_engine_pain_tokens(EngineSpendPainTokensRequest(
                **request_state([make_unit("wyches")], pain_player=2, pain_tokens=3),
                unit_id="wyches",
                buff="advance-charge",
            ))

    def test_cannot_empower_a_unit_off_the_board(self):
        with pytest.raises(HTTPException):
            self.spend(3, "advance-charge", unit=make_unit("wyches", is_in_reserves=True, is_deployed=False))

    def test_melee_empowerment_improves_melee_hit_rolls_only(self):
        empowered = lambda: make_unit("wyches", turn_buffs=["empower-melee-hit"])

        assert calculate_shooting(empowered(), make_unit("t", team=2), dict(SWORD))["hit_target"] == 2
        assert calculate_shooting(empowered(), make_unit("t", team=2), dict(GUN))["hit_target"] == 3

    def test_advance_empowerment_adds_an_inch_when_advancing_only(self):
        move = lambda x, advance: move_engine_unit(EngineMoveUnitRequest(
            **request_state(
                [make_unit("wyches", movement=6.0, turn_buffs=["empower-advance-charge"])],
                phase="Movement",
            ),
            unit_id="wyches",
            x=x,
            y=5.0,
            advance_move=advance,
            movement_bonus=2.0 if advance else 0.0,
        ))

        assert by_id(move(9.0, True))["wyches"]["x"] == 9.0
        with pytest.raises(HTTPException):
            move(7.0, False)

    def test_charge_empowerment_adds_one_to_the_charge_roll(self):
        target = make_unit("enemy", team=2, x=8.0)
        charger = make_unit("wyches", turn_buffs=["empower-advance-charge"])
        with patch.object(engine_state.random, "randint", return_value=4):
            result = resolve_engine_charge(EngineChargeRequest(
                **request_state([charger], [target], phase="Charge"),
                attacker_id="wyches",
                attacker_name="Wyches",
                target_id="enemy",
                target_name="Enemy",
                distance=8.0,
            ))

        assert result["charge_result"]["rolls"] == [4, 4]
        assert result["charge_result"]["total"] == 9

    def test_empowerment_ends_with_the_turn(self):
        result = end_engine_turn(EngineEndTurnRequest(**request_state(
            [make_unit("wyches", turn_buffs=["empower-melee-hit"])],
            [],
            phase="Fight",
        )))

        assert by_id(result)["wyches"]["turn_buffs"] == []
