"""Martial Ka'tah, the Adeptus Custodes army rule in 11th edition (Wahapedia wh40k11ed
factions/adeptus-custodes, Army Rules).

At the start of your Command phase friendly ADEPTUS CUSTODES units with the ability are readied.
While readied, a unit can select one ka'tah ability; doing so un-readies it. Six ka'tah, each with
its own timing, and every Shield Host detachment names a Favoured Ka'tah that adds an effect.
Dice are fixed by patching the engine's random module.
"""

from unittest.mock import patch

import pytest
from fastapi import HTTPException

from roster_creator import api
from roster_creator.engine import state
from roster_creator.engine.state import (
    BoardUnit,
    ChoiceArmyRule,
    GameState,
    Terrain,
    army_rule_for_faction,
    calculate_shooting,
)


def unit(instance_id: str, team: int, x: float, **overrides) -> BoardUnit:
    values = {
        "name": instance_id,
        "current_wounds": 1,
        "max_wounds": 1,
        "max_models": 1,
        "model_count": 1,
        "is_deployed": True,
        "toughness": 4,
        "save": 6,
        "keywords": ["Infantry"],
        **overrides,
    }
    return BoardUnit(instance_id=instance_id, team=team, x=x, y=10.0, **values)


def custodes(instance_id: str, team: int = 1, x: float = 10.0, **overrides) -> BoardUnit:
    overrides.setdefault("faction_id", "adeptus-custodes")
    return unit(instance_id, team, x, **overrides)


def game(phase: str = "Command", active_player: int = 1, p1=(), p2=(), **extra) -> GameState:
    return GameState(
        turn=1, phase=phase, active_player=active_player,
        player_1_units=list(p1), player_2_units=list(p2), **extra,
    )


def weapon(**overrides) -> dict:
    return {
        "name": "Test gun", "range": "24\"", "A": "1", "BS": "3+",
        "S": "4", "AP": "0", "D": "1", "keywords": [], **overrides,
    }


def melee_weapon(**overrides) -> dict:
    return weapon(range="Melee", WS="3+", **overrides)


def fire(attacker, target, gun, roll: int, **kwargs) -> dict:
    with patch.object(state.random, "randint", lambda a, b: roll):
        return calculate_shooting(attacker, target, gun, distance=10.0, **kwargs)


def fire_sequence(attacker, target, gun, rolls, **kwargs) -> dict:
    queue = list(rolls)
    with patch.object(state.random, "randint", lambda a, b: queue.pop(0) if queue else 3):
        return calculate_shooting(attacker, target, gun, distance=10.0, **kwargs)


# --- Readying: start of the owner's Command phase -------------------------------------------------

def test_custodes_army_rule_is_no_longer_an_army_wide_choice():
    assert not isinstance(army_rule_for_faction("adeptus-custodes"), ChoiceArmyRule)


def test_only_non_anathema_custodes_units_have_martial_katah():
    assert state.has_martial_katah(custodes("guard"))
    assert not state.has_martial_katah(custodes("sister", keywords=["Infantry", "Anathema Psykana"]))
    assert not state.has_martial_katah(unit("marine", 1, 10, faction_id="adeptus-astartes"))


def test_command_phase_readies_the_owners_custodes_units_and_asks_for_no_army_wide_choice():
    mine = custodes("mine", 1)
    other_mine = unit("marine", 1, 20, faction_id="adeptus-astartes")
    theirs = custodes("theirs", 2, 30)
    dead = custodes("dead", 1, 40, current_wounds=0)
    gs = game(p1=[mine, other_mine, dead], p2=[theirs])
    assert gs.trigger_army_rules(1) == []
    assert mine.katah_readied is True
    assert other_mine.katah_readied is False
    assert dead.katah_readied is False
    assert theirs.katah_readied is False     # readied at the start of THEIR Command phase


def test_a_unit_stays_readied_until_it_uses_a_katah():
    guard = custodes("guard", 1, katah_readied=True)
    gs = game(p1=[guard])
    gs.trigger_army_rules(1)
    assert guard.katah_readied is True


# --- Selecting a ka'tah ------------------------------------------------------------------------------

def test_selecting_a_katah_unreadies_the_unit_and_records_the_choice():
    guard = custodes("guard", katah_readied=True)
    gs = game("Command", p1=[guard])
    result = state.use_katah(gs, guard, "Conservai")
    assert guard.katah_readied is False
    assert guard.katah_active == "Conservai"
    assert result["katah"] == "Conservai"
    assert gs.katah_log[-1]["unit_id"] == "guard"
    assert gs.katah_log[-1]["katah"] == "Conservai"


def test_a_unit_that_is_not_readied_cannot_select_a_katah():
    guard = custodes("guard", katah_readied=False)
    with pytest.raises(ValueError, match="readied"):
        state.use_katah(game("Command", p1=[guard]), guard, "Conservai")


def test_a_unit_cannot_select_a_second_katah_once_unreadied():
    guard = custodes("guard", katah_readied=True)
    gs = game("Command", p1=[guard])
    state.use_katah(gs, guard, "Conservai")
    with pytest.raises(ValueError, match="readied"):
        state.use_katah(gs, guard, "Conservai")


def test_unknown_katah_is_rejected():
    guard = custodes("guard", katah_readied=True)
    with pytest.raises(ValueError, match="ka'tah"):
        state.use_katah(game("Command", p1=[guard]), guard, "Vaultius")


def test_a_unit_without_the_ability_cannot_select_a_katah():
    sister = custodes("sister", katah_readied=True, keywords=["Infantry", "Anathema Psykana"])
    with pytest.raises(ValueError, match="Martial Ka'tah"):
        state.use_katah(game("Command", p1=[sister]), sister, "Conservai")


@pytest.mark.parametrize(
    ("katah", "ok_phase", "bad_phase"),
    [
        ("Conservai", "Command", "Movement"),
        ("Calistus", "Movement", "Command"),
        ("Salvus", "Shooting", "Movement"),
        ("Dacatarai", "Fight", "Shooting"),
        ("Kaptaris", "Fight", "Charge"),
    ],
)
def test_each_katah_has_its_own_timing(katah, ok_phase, bad_phase):
    guard = custodes("guard", katah_readied=True)
    with pytest.raises(ValueError, match="phase"):
        state.use_katah(game(bad_phase, p1=[guard]), guard, katah)
    assert guard.katah_readied is True
    state.use_katah(game(ok_phase, p1=[guard]), guard, katah)
    assert guard.katah_active == katah


@pytest.mark.parametrize(("katah", "phase"), [("Conservai", "Command"), ("Calistus", "Movement"), ("Salvus", "Shooting")])
def test_own_phase_katah_cannot_be_used_in_the_opponents_phase(katah, phase):
    guard = custodes("guard", 2, katah_readied=True)
    with pytest.raises(ValueError, match="your"):
        state.use_katah(game(phase, active_player=1, p2=[guard]), guard, katah)


def test_calistus_must_be_selected_before_the_unit_moves():
    guard = custodes("guard", katah_readied=True, has_moved=True)
    with pytest.raises(ValueError, match="move"):
        state.use_katah(game("Movement", p1=[guard]), guard, "Calistus")


def test_salvus_must_be_selected_before_the_unit_shoots():
    guard = custodes("guard", katah_readied=True, has_shot=True)
    with pytest.raises(ValueError, match="shoot"):
        state.use_katah(game("Shooting", p1=[guard]), guard, "Salvus")


@pytest.mark.parametrize("katah", ["Dacatarai", "Kaptaris"])
def test_dacatarai_and_kaptaris_are_used_at_the_start_of_the_fight_phase_by_either_player(katah):
    mine = custodes("mine", 1, katah_readied=True)
    theirs = custodes("theirs", 2, 12, katah_readied=True)
    gs = game("Fight", active_player=1, p1=[mine], p2=[theirs])
    state.use_katah(gs, mine, katah)
    state.use_katah(gs, theirs, katah)           # the opponent's readied unit may use it too
    assert theirs.katah_active == katah


@pytest.mark.parametrize("katah", ["Dacatarai", "Kaptaris"])
def test_dacatarai_and_kaptaris_cannot_be_used_once_a_unit_has_fought(katah):
    guard = custodes("guard", katah_readied=True)
    done = custodes("done", 2, 12, has_fought=True)
    with pytest.raises(ValueError, match="start of the Fight phase"):
        state.use_katah(game("Fight", p1=[guard], p2=[done]), guard, katah)


def test_rendax_is_used_when_the_unit_is_selected_to_fight():
    guard = custodes("guard", katah_readied=True)
    waiting = custodes("waiting", 1, 30, katah_readied=True)
    gs = game("Fight", fight_active_player=1, fight_available_unit_ids=["guard"], p1=[guard, waiting])
    with pytest.raises(ValueError, match="selected to fight"):
        state.use_katah(gs, waiting, "Rendax")
    state.use_katah(gs, guard, "Rendax")
    assert guard.katah_active == "Rendax"


def test_selecting_a_katah_for_an_attached_unit_applies_to_every_component():
    bodyguard = custodes("guard", katah_readied=True)
    leader = custodes("captain", 1, 10, is_attached_leader=True, attached_to="guard", katah_readied=True)
    gs = game("Command", p1=[bodyguard, leader])
    state.use_katah(gs, bodyguard, "Conservai")
    assert leader.katah_active == "Conservai"
    assert leader.katah_readied is False


def test_end_of_turn_clears_ka_tah_effects_but_keeps_readiness():
    active = custodes("active", katah_active="Conservai", katah_readied=False)
    waiting = custodes("waiting", 2, 20, katah_readied=True)
    gs = game(p1=[active], p2=[waiting])
    state.clear_katah_effects(gs)
    assert active.katah_active is None
    assert waiting.katah_readied is True


# --- Attack effects: Dacatarai, Rendax, Kaptaris, Salvus --------------------------------------------

def test_attack_resolution_reads_the_attackers_active_katah():
    target = unit("target", 2, 20)
    result = fire_sequence(custodes("a", katah_active="Dacatarai"), target, melee_weapon(), [1, 6, 3, 3])
    assert result["hit_rolls"] == [6]
    plain = fire_sequence(custodes("a"), target, melee_weapon(), [1, 6, 3, 3])
    assert plain["hit_rolls"] == [1]


def test_rendax_is_read_from_the_attacker_too():
    target = unit("target", 2, 20, keywords=["Vehicle"])
    assert fire(custodes("a", katah_active="Rendax"), target, melee_weapon(), roll=6)["lethal_wounds"] == 1


def test_kaptaris_gives_minus_one_to_hit_to_melee_attacks_that_target_the_unit():
    shielded = custodes("shielded", 2, 20, katah_active="Kaptaris")
    plain = fire(unit("a", 1, 10), unit("t", 2, 20), melee_weapon(), roll=4)
    hit = fire(unit("a", 1, 10), shielded, melee_weapon(), roll=4)
    assert plain["hit_target"] == 3
    assert hit["hit_target"] == 4
    assert any("Kaptaris" in text for text in hit["modifiers"])


def test_kaptaris_does_not_affect_ranged_attacks():
    shielded = custodes("shielded", 2, 20, katah_active="Kaptaris")
    assert fire(unit("a", 1, 10), shielded, weapon(), roll=4)["hit_target"] == 3


def ruin_over(target: BoardUnit) -> Terrain:
    return Terrain(id="r", x=target.x - 2, y=target.y - 2, width=14, depth=14, blocks_los=False, type="ruin")


def test_salvus_ignores_the_cover_penalty_to_bs():
    target = unit("target", 2, 20, keywords=["Infantry"])
    covered = fire(unit("a", 1, 10), target, weapon(), roll=4, terrain_list=[ruin_over(target)])
    ignored = fire(custodes("a", katah_active="Salvus"), target, weapon(), roll=4, terrain_list=[ruin_over(target)])
    assert covered["hit_target"] == 4
    assert ignored["hit_target"] == 3
    assert any("Salvus" in text for text in ignored["modifiers"])


def test_salvus_keeps_positive_modifiers():
    target = unit("target", 2, 20)
    gun = weapon(BS="4+", keywords=["Heavy"])
    assert fire(custodes("a", katah_active="Salvus"), target, gun, roll=4)["hit_target"] == 3


def test_salvus_does_not_change_melee_attacks():
    target = unit("target", 2, 20, katah_active="Kaptaris")
    assert fire(custodes("a", katah_active="Salvus"), target, melee_weapon(), roll=4)["hit_target"] == 4


# --- Favoured Ka'tah (Shield Host detachments) ------------------------------------------------------

@pytest.mark.parametrize(
    ("detachment", "katah"),
    [
        ("aquilan-shield", "Salvus"),
        ("dread-host", "Dacatarai"),
        ("emperors-chosen", "Rendax"),
        ("emissaries-imperatus", "Conservai"),
        ("shadowkeepers", "Kaptaris"),
        ("solar-watch", "Calistus"),
    ],
)
def test_every_shield_host_names_its_favoured_katah(detachment, katah):
    assert state.FAVOURED_KATAH[detachment] == katah
    assert state.is_favoured_katah(katah, detachment)
    assert not state.is_favoured_katah(katah, "none")


def test_only_shield_hosts_have_a_favoured_katah():
    assert "guardians-of-the-throne" not in state.FAVOURED_KATAH
    assert len(state.FAVOURED_KATAH) == 6


def test_favoured_katah_bonuses():
    assert state.katah_move_bonus("Calistus", "solar-watch") == 2
    assert state.katah_move_bonus("Calistus", "dread-host") == 0
    assert state.katah_move_bonus("Salvus", "solar-watch") == 0
    assert state.katah_range_bonus("Salvus", "aquilan-shield") == 6
    assert state.katah_range_bonus("Salvus", "none") == 0
    assert state.katah_pile_in_penalty("Dacatarai", "dread-host") == 2
    assert state.katah_pile_in_penalty("Dacatarai", "solar-watch") == 0


def test_emperors_chosen_rendax_deals_mortal_wounds_to_an_engaged_monster_or_vehicle():
    guard = custodes("guard", katah_readied=True)
    tank = unit("tank", 2, 11, keywords=["Vehicle"], current_wounds=10, max_wounds=10, max_models=1)
    gs = game("Fight", fight_active_player=1, fight_available_unit_ids=["guard"],
              player_1_detachment_id="emperors-chosen", p1=[guard], p2=[tank])
    # D6 = 4 -> D3 mortal wounds; the D3 rolls a 2.
    with patch.object(state.random, "randint", side_effect=[4, 2]):
        result = state.use_katah(gs, guard, "Rendax", target=tank)
    assert result["favoured_effect"]["mortal_wounds"] == 2
    assert tank.current_wounds == 8


@pytest.mark.parametrize(("d6", "extra", "expected"), [(1, [], 1), (2, [], 1), (5, [3], 3), (6, [], 3)])
def test_emperors_chosen_mortal_wound_table(d6, extra, expected):
    guard = custodes("guard", katah_readied=True)
    tank = unit("tank", 2, 11, keywords=["Monster"], current_wounds=10, max_wounds=10)
    gs = game("Fight", fight_active_player=1, fight_available_unit_ids=["guard"],
              player_1_detachment_id="emperors-chosen", p1=[guard], p2=[tank])
    with patch.object(state.random, "randint", side_effect=[d6, *extra]):
        result = state.use_katah(gs, guard, "Rendax", target=tank)
    assert result["favoured_effect"]["mortal_wounds"] == expected


def test_emperors_chosen_target_must_be_an_engaged_enemy_monster_or_vehicle():
    guard = custodes("guard", katah_readied=True)
    gs_args = dict(fight_active_player=1, fight_available_unit_ids=["guard"], player_1_detachment_id="emperors-chosen")
    infantry = unit("inf", 2, 11)
    with pytest.raises(ValueError, match="MONSTER / VEHICLE"):
        state.use_katah(game("Fight", p1=[guard], p2=[infantry], **gs_args), guard, "Rendax", target=infantry)
    far_tank = unit("far", 2, 30, keywords=["Vehicle"])
    with pytest.raises(ValueError, match="engaged"):
        state.use_katah(game("Fight", p1=[guard], p2=[far_tank], **gs_args), guard, "Rendax", target=far_tank)
    assert guard.katah_readied is True      # a rejected selection costs nothing


def test_rendax_without_the_favoured_detachment_has_no_mortal_wound_effect():
    guard = custodes("guard", katah_readied=True)
    tank = unit("tank", 2, 11, keywords=["Vehicle"], current_wounds=10, max_wounds=10)
    gs = game("Fight", fight_active_player=1, fight_available_unit_ids=["guard"], p1=[guard], p2=[tank])
    result = state.use_katah(gs, guard, "Rendax")
    assert result["favoured"] is False
    assert result["favoured_effect"] is None
    assert tank.current_wounds == 10
    other = custodes("other", katah_readied=True, x=10.5)
    gs.player_1_units.append(other)
    gs.fight_available_unit_ids.append("other")
    with pytest.raises(ValueError, match="no targeted effect"):
        state.use_katah(gs, other, "Rendax", target=tank)
    assert other.katah_readied is True


def test_shadowkeepers_kaptaris_forces_a_battle_shock_roll_at_minus_one():
    guard = custodes("guard", katah_readied=True)
    enemy = unit("enemy", 2, 11, leadership=7)
    gs = game("Fight", player_1_detachment_id="shadowkeepers", p1=[guard], p2=[enemy])
    with patch.object(state.random, "randint", side_effect=[4, 4]):     # 8 - 1 = 7, passes against Ld 7
        passed = state.use_katah(gs, guard, "Kaptaris", target=enemy)
    assert passed["favoured_effect"]["battle_shocked"] is False
    assert enemy.is_battle_shocked is False

    other = custodes("other", katah_readied=True, x=10.5)
    gs.player_1_units.append(other)
    enemy_2 = unit("enemy2", 2, 11.5, leadership=7)
    gs.player_2_units.append(enemy_2)
    with patch.object(state.random, "randint", side_effect=[3, 4]):     # 7 - 1 = 6, fails against Ld 7
        failed = state.use_katah(gs, other, "Kaptaris", target=enemy_2)
    assert failed["favoured_effect"]["battle_shocked"] is True
    assert enemy_2.is_battle_shocked is True


def test_shadowkeepers_cannot_select_the_same_enemy_twice_in_a_phase():
    first = custodes("first", katah_readied=True)
    second = custodes("second", katah_readied=True, x=10.5)
    enemy = unit("enemy", 2, 11, leadership=7)
    gs = game("Fight", player_1_detachment_id="shadowkeepers", p1=[first, second], p2=[enemy])
    with patch.object(state.random, "randint", side_effect=[4, 4]):
        state.use_katah(gs, first, "Kaptaris", target=enemy)
    with pytest.raises(ValueError, match="more than once"):
        state.use_katah(gs, second, "Kaptaris", target=enemy)
    assert second.katah_readied is True


def test_shadowkeepers_target_must_be_an_engaged_enemy():
    guard = custodes("guard", katah_readied=True)
    far = unit("far", 2, 30)
    gs = game("Fight", player_1_detachment_id="shadowkeepers", p1=[guard], p2=[far])
    with pytest.raises(ValueError, match="engaged"):
        state.use_katah(gs, guard, "Kaptaris", target=far)


# --- API ---------------------------------------------------------------------------------------------

def unit_dict(instance_id: str, team: int, x: float, **overrides) -> dict:
    return {
        "instance_id": instance_id, "name": instance_id, "team": team,
        "current_wounds": 5, "max_wounds": 5, "x": x, "y": 10.0, "is_deployed": True,
        "faction_id": "adeptus-custodes" if team == 1 else "", "keywords": ["Infantry"],
        **overrides,
    }


def test_katah_state_is_persisted_between_actions():
    assert "katah_log" in api.STATE_FIELDS
    assert "kata_stance" not in api.EngineEndTurnRequest.model_fields


def test_use_katah_endpoint_spends_readiness_and_logs_the_use():
    request = api.EngineUseKatahRequest(
        turn=1, phase="Command", active_player=1,
        player_1_units=[unit_dict("guard", 1, 10, katah_readied=True)], player_2_units=[],
        unit_id="guard", katah="Conservai",
    )
    result = api.use_engine_katah(request)
    guard = result["game_state"]["player_1_units"][0]
    assert guard["katah_active"] == "Conservai"
    assert guard["katah_readied"] is False
    assert result["game_state"]["katah_log"][-1]["katah"] == "Conservai"
    assert result["katah_result"]["katah"] == "Conservai"


def test_use_katah_endpoint_reports_rule_errors_as_http_409():
    request = api.EngineUseKatahRequest(
        turn=1, phase="Command", active_player=1,
        player_1_units=[unit_dict("guard", 1, 10, katah_readied=False)], player_2_units=[],
        unit_id="guard", katah="Conservai",
    )
    with pytest.raises(HTTPException) as error:
        api.use_engine_katah(request)
    assert error.value.status_code == 409


def test_use_katah_is_a_registered_player_action():
    assert "use-katah" in api.SIMPLE_STATE_ACTIONS


def test_army_rule_endpoint_no_longer_accepts_martial_katah():
    assert "martial-katah" not in api.EngineActivateArmyRuleRequest.model_fields["army_rule"].annotation.__args__


def test_end_turn_readies_the_incoming_players_custodes_and_ends_this_turns_effects():
    result = api.end_engine_turn(api.EngineEndTurnRequest(
        turn=1, phase="Fight", active_player=2,
        player_1_units=[unit_dict("guard", 1, 10, katah_readied=False)],
        player_2_units=[unit_dict("theirs", 2, 30, faction_id="adeptus-custodes", katah_active="Dacatarai", katah_readied=True)],
    ))
    assert result["pending_army_rule_choices"] == []
    guard = result["player_1_units"][0]
    theirs = result["player_2_units"][0]
    assert guard["katah_readied"] is True
    assert theirs["katah_active"] is None
    assert theirs["katah_readied"] is True      # an unspent ka'tah stays readied


def test_calistus_in_solar_watch_gives_plus_two_inches_of_movement():
    def move(detachment: str, x: float):
        return api.move_engine_unit(api.EngineMoveUnitRequest(
            turn=1, phase="Movement", active_player=1, player_1_detachment_id=detachment,
            player_1_units=[unit_dict("guard", 1, 10, movement=6, katah_active="Calistus")],
            player_2_units=[], unit_id="guard", x=x, y=10,
        ))

    assert move("solar-watch", 18)["player_1_units"][0]["x"] == 18
    with pytest.raises(HTTPException) as error:
        move("solar-watch", 18.5)
    assert error.value.status_code == 422
    with pytest.raises(HTTPException) as error:
        move("dread-host", 18)
    assert error.value.status_code == 422


def test_dacatarai_in_dread_host_shortens_enemy_pile_in_moves_by_two_inches():
    def pile_in(detachment: str, x: float):
        return api.move_engine_fight_unit(api.EngineFightMoveRequest(
            turn=1, phase="Fight", active_player=1, fight_active_player=1,
            fight_pile_in_player=1, fight_pile_in_unit_ids=["fighter", "enemy"],
            player_2_detachment_id=detachment,
            player_1_units=[unit_dict("fighter", 1, 10, faction_id="")],
            player_2_units=[unit_dict("enemy", 2, 12.5, faction_id="adeptus-custodes", katah_active="Dacatarai")],
            unit_id="fighter", x=x, y=10, move_type="pile-in",
        ))

    assert pile_in("dread-host", 11)["player_1_units"][0]["x"] == 11            # 1" is still allowed
    with pytest.raises(HTTPException) as error:
        pile_in("dread-host", 11.5)                                            # 1.5" is over 3" - 2"
    assert error.value.status_code == 422
    assert pile_in("none", 11.5)["player_1_units"][0]["x"] == 11.5


def test_salvus_in_aquilan_shield_adds_six_inches_to_ranged_attack_range():
    def shoot(detachment: str, katah: str | None):
        return api.shoot_engine_attack(api.EngineShootRequest(
            attacker_id="guard", attacker_name="Guard", attacker_x=10, attacker_y=10,
            attacker_detachment_id=detachment, attacker_faction_id="adeptus-custodes", kata_stance=katah,
            target_id="target", target_name="Target", target_x=38, target_y=10,
            weapon={"name": "Gun", "range": "24\"", "attacks": 1, "BS": 3, "S": 4, "D": 1},
        ))

    with pytest.raises(HTTPException) as error:
        shoot("aquilan-shield", None)
    assert error.value.status_code == 422
    with pytest.raises(HTTPException):
        shoot("dread-host", "Salvus")
    assert "hit_rolls" in shoot("aquilan-shield", "Salvus")


# --- Through the game session (authorisation and persistence between actions) -----------------------

ENDPOINTS = {route.path: route.endpoint for route in api.app.routes if hasattr(route, "endpoint")}


@pytest.fixture
def katah_game():
    persistence_path = api.ACTIVE_GAMES.persistence_path
    api.ACTIVE_GAMES.persistence_path = None
    api.ACTIVE_GAMES.clear()

    def build(phase: str, **overrides) -> str:
        state_data = api.EngineEndTurnRequest(**{
            "turn": 2, "phase": phase, "active_player": 1,
            "player_1_units": [unit_dict("guard", 1, 10, katah_readied=True)],
            "player_2_units": [unit_dict("theirs", 2, 30, faction_id="adeptus-custodes", katah_readied=True)],
            **overrides,
        }).model_dump()
        session = api.ACTIVE_GAMES.create(state_data, {1: "adeptus-custodes", 2: "adeptus-custodes"})
        session.issue_player_token(2)
        session.player_2_joined = True
        return session.game_id

    yield build
    api.ACTIVE_GAMES.clear()
    api.ACTIVE_GAMES.persistence_path = persistence_path


def act(game_id: str, player_id: int, action: str, **action_data) -> dict:
    session = api.ACTIVE_GAMES.get(game_id)
    request = api.EngineActionRequest(game_id=game_id, player_id=player_id, action_data=action_data)
    authorized = api.authenticated_engine_action(request, f"Bearer {session.player_tokens[player_id]}")
    return ENDPOINTS[f"/api/engine/{action}"](authorized)


def test_session_keeps_the_selection_and_the_log_between_actions(katah_game):
    game_id = katah_game("Command")
    result = act(game_id, 1, "use-katah", unit_id="guard", katah="Conservai")
    assert result["katah_result"]["katah"] == "Conservai"
    stored = api.ACTIVE_GAMES.get(game_id).state
    assert stored["player_1_units"][0]["katah_active"] == "Conservai"
    assert stored["player_1_units"][0]["katah_readied"] is False
    assert stored["katah_log"][-1]["unit_id"] == "guard"
    with pytest.raises(HTTPException) as error:                    # no second ka'tah for the same unit
        act(game_id, 1, "use-katah", unit_id="guard", katah="Conservai")
    assert error.value.status_code == 409


def test_a_player_cannot_select_a_katah_for_the_opponents_unit(katah_game):
    game_id = katah_game("Command")
    with pytest.raises(HTTPException) as error:
        act(game_id, 2, "use-katah", unit_id="guard", katah="Conservai")
    assert error.value.status_code == 403


def test_either_player_can_use_dacatarai_at_the_start_of_the_fight_phase(katah_game):
    game_id = katah_game("Fight", fight_active_player=1)
    act(game_id, 2, "use-katah", unit_id="theirs", katah="Dacatarai")
    stored = api.ACTIVE_GAMES.get(game_id).state
    assert stored["player_2_units"][0]["katah_active"] == "Dacatarai"
    assert stored["katah_log"][-1]["player"] == 2
