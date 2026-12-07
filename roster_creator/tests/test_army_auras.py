from dataclasses import asdict
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from roster_creator.api import (
    EngineActivateArmyRuleRequest,
    EngineEndTurnRequest,
    EngineGrenadeRequest,
    EngineMovementOverwatchRequest,
    EngineShootRequest,
    EngineUnitDestroyedRequest,
    activate_engine_army_rule,
    end_engine_turn,
    register_engine_unit_destruction,
    resolve_engine_movement_overwatch,
    resolve_engine_grenade,
    shoot_engine_attack,
    start_engine_shooting,
)
from roster_creator.engine import state as engine_state
from roster_creator.engine.state import (
    BoardUnit,
    GameState,
    SHADOW_OF_CHAOS_AURA,
    SYNAPTIC_AURA_PREFIX,
    army_rule_for_faction,
    award_judgement_token,
    calculate_shooting,
    check_battle_shock,
    get_model_count,
    get_active_auras,
    get_units_in_range,
    register_unit_destruction,
    translate_unit_models,
)

LETHAL_AURA = f"{SYNAPTIC_AURA_PREFIX}Lethal Hits"
SUSTAINED_AURA = f"{SYNAPTIC_AURA_PREFIX}Sustained Hits"
INVULN_AURA = f"{SYNAPTIC_AURA_PREFIX}Invulnerable Save"
GUN = {"name": "Gun", "range": 24, "A": 1, "BS": 3, "S": 4, "AP": 0, "D": 1, "keywords": []}


def make_unit(instance_id: str, team: int = 1, x: float = 0.0, y: float = 0.0, **overrides) -> BoardUnit:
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


def tyranid(instance_id: str, x: float = 0.0, synapse: bool = False, **overrides) -> BoardUnit:
    return make_unit(
        instance_id,
        x=x,
        faction_id="tyranids",
        keywords=["Tyranids", "Synapse"] if synapse else ["Tyranids"],
        **overrides,
    )


def daemon(instance_id: str, x: float = 0.0, **overrides) -> BoardUnit:
    return make_unit(instance_id, x=x, faction_id="chaos-daemons", keywords=["Daemon"], **overrides)


def votann(instance_id: str = "hearthkyn", **overrides) -> BoardUnit:
    return make_unit(instance_id, faction_id="leagues-of-votann", **overrides)


def request_state(player_1=(), player_2=(), **overrides) -> dict:
    return {
        "turn": 1,
        "phase": "Command",
        "active_player": 1,
        "player_1_units": [asdict(unit) for unit in player_1],
        "player_2_units": [asdict(unit) for unit in player_2],
        **overrides,
    }


class TestGetUnitsInRange:
    def test_uses_inches_and_includes_the_exact_boundary(self):
        source = make_unit("source")
        at_limit = make_unit("at-limit", x=6.0)
        diagonal = make_unit("diagonal", x=3.0, y=4.0)
        outside = make_unit("outside", x=6.1)

        found = get_units_in_range(source, [source, at_limit, diagonal, outside], 6.0)

        assert [unit.instance_id for unit in found] == ["at-limit", "diagonal"]

    @pytest.mark.parametrize(
        "off_board",
        [
            {"current_wounds": 0},
            {"is_deployed": False},
            {"is_in_reserves": True},
            {"is_embarked": True},
        ],
    )
    def test_ignores_units_that_are_not_on_the_board(self, off_board):
        source = make_unit("source")
        unavailable = make_unit("unavailable", x=1.0, **off_board)

        assert get_units_in_range(source, [unavailable], 6.0) == []
        assert get_units_in_range(unavailable, [source], 6.0) == []


class TestSynapticImperatives:
    def test_tyranid_outside_six_inches_of_synapse_does_not_get_the_buff(self):
        synapse = tyranid("synapse", synapse=True)
        inside = tyranid("inside", x=6.0)
        outside = tyranid("outside", x=6.5)
        game_state = GameState(
            player_1_units=[synapse, inside, outside],
            synaptic_imperative="Lethal Hits",
        )

        get_active_auras(game_state, 1, "Command")

        assert synapse.active_auras == [LETHAL_AURA]
        assert inside.active_auras == [LETHAL_AURA]
        assert outside.active_auras == []

    def test_buff_is_lost_when_a_unit_leaves_range_before_shooting(self):
        synapse = tyranid("synapse", synapse=True)
        gaunts = tyranid("gaunts", x=5.0, active_auras=[LETHAL_AURA])
        translate_unit_models(gaunts, 15.0, 0.0)

        result = start_engine_shooting(EngineEndTurnRequest(**request_state(
            [synapse, gaunts],
            phase="Movement",
            synaptic_imperative="Lethal Hits",
        )))

        by_id = {unit["instance_id"]: unit for unit in result["player_1_units"]}
        assert result["phase"] == "Shooting"
        assert by_id["synapse"]["active_auras"] == [LETHAL_AURA]
        assert by_id["gaunts"]["active_auras"] == []

    def test_dead_synapse_unit_projects_no_aura(self):
        synapse = tyranid("synapse", synapse=True, current_wounds=0)
        gaunts = tyranid("gaunts", x=1.0)
        game_state = GameState(
            player_1_units=[synapse, gaunts],
            synaptic_imperative="Lethal Hits",
        )

        get_active_auras(game_state, 1, "Command")

        assert gaunts.active_auras == []

    def test_end_turn_prompts_the_tyranid_player(self):
        rule = {"faction_id": "tyranids", "owner_player_id": 2}
        result = end_engine_turn(EngineEndTurnRequest(**request_state(
            [],
            [],
            phase="Fight",
            active_army_rules=[rule],
            synaptic_imperative="Lethal Hits",
        )))

        assert result["synaptic_imperative"] is None
        assert result["pending_army_rule_choices"] == [{
            "faction_id": "tyranids",
            "rule_name": "Synaptic Imperatives",
            "choice_key": "synaptic_imperative",
            "choices": list(army_rule_for_faction("tyranids").choices),
            "player_id": 2,
        }]

    def test_choosing_an_imperative_applies_it_and_clears_the_prompt(self):
        synapse = tyranid("synapse", synapse=True)
        pending = {"faction_id": "tyranids", "player_id": 1}
        result = activate_engine_army_rule(EngineActivateArmyRuleRequest(
            **request_state([synapse], pending_army_rule_choices=[pending]),
            army_rule="synaptic-imperatives",
            choice="Sustained Hits",
        ))

        assert result["synaptic_imperative"] == "Sustained Hits"
        assert result["pending_army_rule_choices"] == []
        assert result["player_1_units"][0]["active_auras"] == [SUSTAINED_AURA]

    def test_rejects_an_unknown_imperative(self):
        with pytest.raises(HTTPException) as error:
            activate_engine_army_rule(EngineActivateArmyRuleRequest(
                **request_state([tyranid("synapse", synapse=True)]),
                army_rule="synaptic-imperatives",
                choice="Waaagh",
            ))
        assert error.value.status_code == 422

    def test_buff_lasts_through_the_opponents_turn(self):
        synapse = tyranid("synapse", synapse=True, active_auras=[INVULN_AURA])

        result = end_engine_turn(EngineEndTurnRequest(**request_state([synapse], [], phase="Fight")))

        assert result["active_player"] == 2
        assert result["player_1_units"][0]["active_auras"] == [INVULN_AURA]

    def test_buff_clears_at_own_command_phase_until_a_new_choice_is_made(self):
        synapse = tyranid("synapse", synapse=True, active_auras=[INVULN_AURA])

        result = end_engine_turn(EngineEndTurnRequest(**request_state(
            [synapse],
            [],
            phase="Fight",
            active_player=2,
            synaptic_imperative="Invulnerable Save",
        )))

        assert result["active_player"] == 1
        assert result["player_1_units"][0]["active_auras"] == []

    @pytest.mark.parametrize(
        ("aura", "expected_keyword"),
        [(LETHAL_AURA, "Lethal Hits"), (SUSTAINED_AURA, "Sustained Hits 1")],
    )
    def test_attack_keywords_come_from_the_aura(self, aura, expected_keyword):
        attacker = tyranid("gaunts", active_auras=[aura])

        result = calculate_shooting(attacker, make_unit("target", team=2), dict(GUN))

        assert expected_keyword in result["weapon_keywords"]
        assert GUN["keywords"] == []

    def test_invulnerable_imperative_sets_the_save(self):
        weapon = {**GUN, "AP": -4}
        buffed = tyranid("gaunts", team=2, active_auras=[INVULN_AURA])

        assert calculate_shooting(make_unit("a"), tyranid("plain", team=2), dict(weapon))["save_target"] == 7
        assert calculate_shooting(make_unit("a"), buffed, dict(weapon))["save_target"] == 5

    def test_invulnerable_imperative_keeps_a_better_existing_save(self):
        buffed = tyranid("tyrant", active_auras=[INVULN_AURA], invulnerable_save=4)

        result = calculate_shooting(make_unit("a"), buffed, {**GUN, "AP": -4})

        assert result["save_target"] == 4


class TestShadowOfChaos:
    def test_daemon_in_the_shadow_heals_d3_wounds(self):
        wounded = daemon("wounded", current_wounds=4)
        nearby = daemon("nearby", x=6.0)
        game_state = GameState(player_1_units=[wounded, nearby])

        with patch.object(engine_state.random, "randint", return_value=2) as roll:
            log = get_active_auras(game_state, 1, "Command")

        roll.assert_called_once_with(1, 3)
        assert wounded.current_wounds == 6
        assert wounded.active_auras == [SHADOW_OF_CHAOS_AURA]
        assert log == [{
            "aura": "Shadow of Chaos",
            "unit_id": "wounded",
            "unit_name": "wounded",
            "healed": 2,
            "new_wounds": 6,
        }]

    def test_healing_stops_at_maximum_wounds(self):
        wounded = daemon("wounded", current_wounds=9)
        game_state = GameState(player_1_units=[wounded, daemon("nearby", x=1.0)])

        with patch.object(engine_state.random, "randint", return_value=3):
            log = get_active_auras(game_state, 1, "Command")

        assert wounded.current_wounds == 10
        assert log[0]["healed"] == 1

    def test_healing_restores_models_to_match_wounds(self):
        wounded = daemon("wounded", current_wounds=2, model_count=2, wounds_per_model=1)
        game_state = GameState(player_1_units=[wounded, daemon("nearby", x=1.0)])

        with patch.object(engine_state.random, "randint", return_value=3):
            get_active_auras(game_state, 1, "Command")

        assert get_model_count(wounded) == 5

    def test_daemon_outside_the_shadow_does_not_heal(self):
        wounded = daemon("wounded", current_wounds=4)
        game_state = GameState(player_1_units=[wounded, daemon("distant", x=6.5)])

        assert get_active_auras(game_state, 1, "Command") == []
        assert wounded.current_wounds == 4
        assert wounded.active_auras == []

    def test_a_lone_daemon_does_not_create_its_own_shadow(self):
        wounded = daemon("wounded", current_wounds=4)

        get_active_auras(GameState(player_1_units=[wounded]), 1, "Command")

        assert wounded.current_wounds == 4

    def test_shooting_phase_refresh_does_not_heal(self):
        wounded = daemon("wounded", current_wounds=4)
        game_state = GameState(player_1_units=[wounded, daemon("nearby", x=1.0)])

        assert get_active_auras(game_state, 1, "Shooting") == []
        assert wounded.current_wounds == 4
        assert wounded.active_auras == [SHADOW_OF_CHAOS_AURA]

    def test_daemon_keyword_alone_does_not_count_as_chaos_daemons(self):
        forgefiend = make_unit(
            "forgefiend",
            faction_id="chaos-space-marines",
            keywords=["Daemon"],
            current_wounds=4,
        )
        other = make_unit("other", x=1.0, faction_id="chaos-space-marines", keywords=["Daemon"])

        get_active_auras(GameState(player_1_units=[forgefiend, other]), 1, "Command")

        assert forgefiend.current_wounds == 4
        assert forgefiend.active_auras == []

    def test_shadow_adds_one_to_battle_shock_tests(self):
        below_half = {"current_wounds": 1, "model_count": 1, "leadership": 7}
        rolls = [3, 3]  # 6 fails Leadership 7 without the bonus.
        plain = daemon("plain", **below_half)
        shadowed = daemon("shadowed", active_auras=[SHADOW_OF_CHAOS_AURA], **below_half)

        with patch.object(engine_state.random, "randint", side_effect=rolls):
            assert check_battle_shock(plain) is True
        with patch.object(engine_state.random, "randint", side_effect=rolls):
            assert check_battle_shock(shadowed) is False

    def test_end_turn_heals_and_logs_at_the_incoming_command_phase(self):
        wounded = daemon("wounded", current_wounds=8)
        nearby = daemon("nearby", x=1.0)

        with patch.object(engine_state.random, "randint", return_value=2):
            result = end_engine_turn(EngineEndTurnRequest(**request_state(
                [wounded, nearby],
                [],
                phase="Fight",
                active_player=2,
            )))

        assert result["player_1_units"][0]["current_wounds"] == 10
        assert result["aura_log"][0]["healed"] == 2


class TestJudgementTokens:
    @pytest.mark.parametrize(
        ("tokens", "hit_target", "wound_target"),
        [(0, 3, 4), (1, 2, 4), (2, 3, 3), (3, 2, 3)],
    )
    def test_buff_depends_on_token_count(self, tokens, hit_target, wound_target):
        target = make_unit("target", team=2, judgement_tokens=tokens)

        result = calculate_shooting(votann(), target, dict(GUN))

        assert result["hit_target"] == hit_target
        assert result["wound_target"] == wound_target

    def test_votann_attack_on_three_tokens_gets_hit_and_wound_through_the_api(self):
        result = shoot_engine_attack(EngineShootRequest(
            attacker_id="hearthkyn",
            attacker_name="Hearthkyn",
            attacker_faction_id="Leagues of Votann",
            target_id="target",
            target_name="Target",
            target_x=5.0,
            target_current_wounds=10,
            target_max_wounds=10,
            target_model_count=10,
            target_judgement_tokens=3,
            weapon=dict(GUN),
        ))

        assert result["hit_target"] == 2
        assert result["wound_target"] == 3

    def test_other_factions_get_no_token_buff(self):
        target = make_unit("target", team=2, judgement_tokens=3)

        result = calculate_shooting(make_unit("marine", faction_id="space-marines"), target, dict(GUN))

        assert result["hit_target"] == 3
        assert result["wound_target"] == 4

    def test_killer_receives_the_token_not_a_bystander(self):
        destroyed = votann("destroyed", x=10.0)
        killer = make_unit("killer", team=2, x=60.0)
        bystander = make_unit("bystander", team=2, x=11.0)
        game_state = GameState(player_1_units=[destroyed], player_2_units=[killer, bystander])

        marked = award_judgement_token(game_state, "killer", destroyed)

        assert marked is killer
        assert killer.judgement_tokens == 1
        assert bystander.judgement_tokens == 0

    def test_tokens_accumulate_on_the_killer_and_stop_at_three(self):
        killer = make_unit("killer", team=2)
        game_state = GameState(
            player_1_units=[votann(f"victim-{index}") for index in range(4)],
            player_2_units=[killer],
        )

        counts = []
        for victim in game_state.player_1_units:
            award_judgement_token(game_state, "killer", victim)
            counts.append(killer.judgement_tokens)

        assert counts == [1, 2, 3, 3]

    def test_destroying_a_non_votann_unit_gives_no_token(self):
        destroyed = make_unit("marines", faction_id="space-marines")
        killer = make_unit("killer", team=2)
        game_state = GameState(player_1_units=[destroyed], player_2_units=[killer])

        assert award_judgement_token(game_state, "killer", destroyed) is None
        assert killer.judgement_tokens == 0

    def test_a_votann_kill_gives_the_votann_unit_no_token(self):
        victim = make_unit("orks", team=2, faction_id="orks")
        hearthkyn = votann()
        game_state = GameState(player_1_units=[hearthkyn], player_2_units=[victim])

        assert award_judgement_token(game_state, "hearthkyn", victim) is None
        assert hearthkyn.judgement_tokens == 0

    @pytest.mark.parametrize("destroyer_id", [None, "missing", "friendly", "dead-killer"])
    def test_invalid_destroyers_get_no_token(self, destroyer_id):
        destroyed = votann("destroyed")
        friendly = votann("friendly", x=1.0)
        dead_killer = make_unit("dead-killer", team=2, current_wounds=0)
        game_state = GameState(player_1_units=[destroyed, friendly], player_2_units=[dead_killer])

        assert award_judgement_token(game_state, destroyer_id, destroyed) is None
        assert friendly.judgement_tokens == 0
        assert dead_killer.judgement_tokens == 0

    def test_destruction_handler_accepts_the_destroyer_id(self):
        destroyed = votann("destroyed")
        killer = make_unit("killer", team=2)
        game_state = GameState(player_1_units=[destroyed], player_2_units=[killer])

        register_unit_destruction(
            game_state,
            2,
            destroyed.faction_id,
            destroyed.instance_id,
            destroyer_id="killer",
        )

        assert killer.judgement_tokens == 1

    def test_destruction_endpoint_awards_the_token_to_the_killer(self):
        result = register_engine_unit_destruction(EngineUnitDestroyedRequest(
            **request_state(
                [votann("destroyed")],
                [make_unit("killer", team=2, x=60.0), make_unit("bystander", team=2, x=1.0)],
                phase="Shooting",
                active_player=2,
            ),
            destroyed_unit_id="destroyed",
            destroyer_id="killer",
        ))

        by_id = {unit["instance_id"]: unit for unit in result["game_state"]["player_2_units"]}
        assert by_id["killer"]["judgement_tokens"] == 1
        assert by_id["bystander"]["judgement_tokens"] == 0

    def test_a_blood_tithe_kill_still_scores_and_awards_a_token(self):
        result = register_engine_unit_destruction(EngineUnitDestroyedRequest(
            **request_state(
                [votann("destroyed")],
                [make_unit("killer", team=2, faction_id="world-eaters")],
                phase="Fight",
                active_player=2,
                blood_tithe_player=2,
            ),
            destroyed_unit_id="destroyed",
            destroyer_id="killer",
        ))

        assert result["blood_tithe_points"] == 1
        assert result["game_state"]["player_2_units"][0]["judgement_tokens"] == 1


def overwatch(charger: BoardUnit, shooter: BoardUnit, damage: int) -> dict:
    """Resolve Movement-phase Overwatch from Player 2 at a moved Player 1 unit."""
    shooter.weapons = [dict(GUN)]
    charger.has_moved = True
    bystander = make_unit("bystander", team=2, x=7.0)
    outcome = {"damage": damage, "mortal_damage": 0}
    with patch("roster_creator.api.calculate_shooting_volley", return_value=outcome):
        result = resolve_engine_movement_overwatch(EngineMovementOverwatchRequest(
            **request_state(
                [charger],
                [shooter, bystander],
                phase="Overwatch",
                player_2_cp=1,
            ),
            decision="yes",
            shooter_id=shooter.instance_id,
            target_id=charger.instance_id,
        ))
    return {unit["instance_id"]: unit for unit in result["game_state"]["player_2_units"]}


class TestOverwatchJudgementTokens:
    def test_overwatch_kill_gives_the_shooter_the_token(self):
        by_id = overwatch(
            votann("charger", current_wounds=1, model_count=1),
            make_unit("shooter", team=2, x=5.0),
            damage=1,
        )

        assert by_id["shooter"]["judgement_tokens"] == 1
        assert by_id["bystander"]["judgement_tokens"] == 0

    def test_overwatch_kill_respects_the_cap(self):
        by_id = overwatch(
            votann("charger", current_wounds=1, model_count=1),
            make_unit("shooter", team=2, x=5.0, judgement_tokens=3),
            damage=1,
        )

        assert by_id["shooter"]["judgement_tokens"] == 3

    def test_overwatch_that_does_not_kill_gives_no_token(self):
        # 15.08/15.09: shooter and target must both be unengaged, so keep them 15" apart.
        by_id = overwatch(
            votann("charger", current_wounds=5),
            make_unit("shooter", team=2, x=15.0),
            damage=1,
        )

        assert by_id["shooter"]["judgement_tokens"] == 0

    def test_overwatch_kill_of_a_non_votann_charger_gives_no_token(self):
        by_id = overwatch(
            make_unit("charger", faction_id="necrons", current_wounds=1, model_count=1),
            make_unit("shooter", team=2, x=5.0),
            damage=1,
        )

        assert by_id["shooter"]["judgement_tokens"] == 0


class TestGrenadeJudgementTokens:
    def test_grenade_kill_gives_the_thrower_the_token(self):
        thrower = make_unit("thrower", team=1, keywords=["Grenades"])
        # 15.05: thrower and target must both be unengaged, and within 8".
        victim = votann("victim", team=2, x=9.0, current_wounds=1, max_wounds=1, model_count=1)
        with patch.object(engine_state.random, "randint", return_value=6):
            result = resolve_engine_grenade(EngineGrenadeRequest(
                **request_state(
                    [thrower],
                    [victim, make_unit("bystander", team=2, x=12.0)],
                    phase="Shooting",
                    player_1_cp=1,
                ),
                attacker_id="thrower",
                target_id="victim",
            ))

        assert result["game_state"]["player_1_units"][0]["judgement_tokens"] == 1
        by_id = {unit["instance_id"]: unit for unit in result["game_state"]["player_2_units"]}
        assert by_id["bystander"]["judgement_tokens"] == 0
