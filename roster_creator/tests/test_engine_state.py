import math
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from roster_creator.engine import state as engine_state
from roster_creator.engine.state import (
    BoardUnit,
    DEFAULT_PRIMARY_MISSION,
    FACTION_RULES,
    FORCE_DISPOSITIONS,
    GameState,
    MISSION_DATA,
    MISSION_DATASET,
    MISSION_MATRIX,
    PRIMARY_MISSION_NAMES,
    SECONDARY_MISSION_DECK,
    Terrain,
    apply_damage_by_model,
    calculate_primary_score,
    calculate_mortal_wounds,
    calculate_shooting,
    apply_detachment_buffs,
    check_battle_shock,
    check_line_of_sight,
    check_unit_coherency,
    complete_fight_activation,
    create_game_from_rosters,
    get_deployment_zones,
    get_model_count,
    get_heroic_intervention_candidates,
    has_infiltrators_keyword,
    is_within_infiltrator_exclusion_zone,
    get_objectives_for_map,
    resolve_charge,
    refresh_fight_activations,
    resolve_melee,
    roll_damage,
    set_model_count,
    terrain_blocks_movement,
    unit_is_coherent,
)
from fastapi import HTTPException

from roster_creator.api import (
    EngineDeployUnitRequest,
    EngineEndTurnRequest,
    EngineFightActivationRequest,
    EngineFightMoveRequest,
    EngineFightPileInRequest,
    EngineGrenadeRequest,
    EngineHeroicInterventionRequest,
    EngineChargeRequest,
    EngineActivateArmyRuleRequest,
    EngineCombatRerollRequest,
    EngineMoveUnitRequest,
    EngineReanimationRequest,
    EngineSpendFateDieRequest,
    EngineSpendBloodTitheRequest,
    EngineUnitDestroyedRequest,
    EngineMovementOverwatchRequest,
    EngineShootRequest,
    EngineStartGameRequest,
    deploy_engine_unit,
    end_engine_turn,
    activate_engine_fight_unit,
    move_engine_fight_unit,
    skip_engine_fight_pile_in,
    resolve_engine_charge,
    resolve_engine_movement_overwatch,
    resolve_engine_grenade,
    activate_engine_army_rule,
    resolve_engine_heroic_intervention,
    start_engine_fight,
    score_engine_primary,
    get_factions,
    get_engine_faction_rules,
    prepare_roster_enhancements,
    move_engine_unit,
    finish_engine_deployment,
    search_units,
    shoot_engine_attack,
    reroll_engine_combat_dice,
    start_engine_game,
    trigger_engine_reanimation,
    spend_engine_fate_die,
    spend_engine_blood_tithe,
    register_engine_unit_destruction,
)


def test_game_state_has_independent_default_objectives_and_no_winner():
    first_state = GameState()
    second_state = GameState()

    assert first_state.objectives == [
        {"id": 1, "x": 45.0, "y": 6.0, "controlled_by": 0},
        {"id": 2, "x": 22.5, "y": 33.0, "controlled_by": 0},
        {"id": 3, "x": 45.0, "y": 33.0, "controlled_by": 0},
        {"id": 4, "x": 67.5, "y": 33.0, "controlled_by": 0},
        {"id": 5, "x": 45.0, "y": 60.0, "controlled_by": 0},
    ]
    assert first_state.objectives is not second_state.objectives
    assert first_state.deployment_map == "Dawn of War"
    assert first_state.primary_mission == DEFAULT_PRIMARY_MISSION
    assert first_state.mission_mode == "Matched Play"
    assert first_state.player_1_secondaries == []
    assert first_state.player_1_secondaries is not second_state.player_1_secondaries
    assert first_state.winner is None
    assert first_state.waaagh_active is False
    assert first_state.active_doctrine is None
    assert BoardUnit("default", "Default", 1, 1, 1).movement == 6.0


def test_game_state_defaults_to_player_1_attacker_and_player_2_defender():
    game_state = GameState()

    assert game_state.attacker_id == 1
    assert game_state.defender_id == 2


def test_aeldari_game_initializes_six_fate_dice():
    with patch("roster_creator.engine.state.random.randint", side_effect=[6, 4, 2, 1, 3, 5]):
        game_state = create_game_from_rosters(
            {"faction_id": "aeldari", "entries": []},
            {"faction_id": "orks", "entries": []},
        )

    assert game_state.fate_dice_pool == [6, 4, 2, 1, 3, 5]
    assert game_state.fate_dice_player == 1
    assert game_state.blood_tithe_points == 0


def test_world_eaters_game_starts_with_an_empty_blood_tithe_pool():
    game_state = create_game_from_rosters(
        {"faction_id": "world-eaters", "entries": []},
        {"faction_id": "orks", "entries": []},
    )

    assert game_state.blood_tithe_points == 0
    assert game_state.blood_tithe_player == 1


def test_spending_fate_die_removes_it_and_returns_its_value():
    result = spend_engine_fate_die(EngineSpendFateDieRequest(
        turn=1,
        phase="Charge",
        active_player=1,
        player_1_units=[],
        player_2_units=[],
        fate_dice_pool=[6, 4, 2],
        fate_dice_player=1,
        die_index=1,
        roll_type="charge",
    ))

    assert result["value"] == 4
    assert result["roll_type"] == "charge"
    assert result["game_state"]["fate_dice_pool"] == [6, 2]


def test_fate_die_replaces_one_of_the_server_charge_dice():
    attacker = BoardUnit("aeldari", "Aeldari unit", 1, 1, 1)
    target = BoardUnit("enemy", "Enemy unit", 2, 1, 1)

    with patch("roster_creator.engine.state.random.randint", return_value=1) as roll_die:
        result = resolve_charge(attacker, target, 7, fate_die=6)

    assert result == {"success": True, "rolls": [6, 1], "total": 7}
    assert roll_die.call_count == 2


def test_charge_endpoint_accepts_only_the_reserved_fate_die():
    request = EngineChargeRequest(
        turn=1,
        phase="Charge",
        active_player=1,
        player_1_units=[{
            "instance_id": "aeldari-unit",
            "name": "Aeldari unit",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 10,
            "y": 10,
        }],
        player_2_units=[{
            "instance_id": "target",
            "name": "Target",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 17,
            "y": 10,
        }],
        attacker_id="aeldari-unit",
        attacker_name="Aeldari unit",
        target_id="target",
        target_name="Target",
        distance=7,
        fate_dice_pool=[1, 2],
        fate_dice_player=1,
        fate_die_value=6,
        fate_die_roll_type="charge",
        fate_die=6,
    )

    with patch("roster_creator.engine.state.random.randint", return_value=1):
        result = resolve_engine_charge(request)

    assert result["charge_result"]["rolls"] == [6, 1]
    assert result["charge_result"]["success"] is True
    assert result["game_state"]["fate_die_value"] is None


def test_blood_tithe_gains_one_point_per_enemy_destruction_once():
    request = EngineUnitDestroyedRequest(
        turn=1,
        phase="Shooting",
        active_player=1,
        player_1_units=[],
        player_2_units=[{
            "instance_id": "enemy-unit",
            "name": "Enemy Unit",
            "team": 2,
            "current_wounds": 1,
            "max_wounds": 1,
            "faction_id": "aeldari",
        }],
        blood_tithe_player=1,
        blood_tithe_points=0,
        destroyed_unit_id="enemy-unit",
    )

    result = register_engine_unit_destruction(request)

    assert result["blood_tithe_points"] == 1
    request.blood_tithe_points = result["blood_tithe_points"]
    request.blood_tithe_registered_destructions = ["enemy-unit"]
    with pytest.raises(HTTPException, match="Destruction event"):
        register_engine_unit_destruction(request)


def test_spending_blood_tithe_applies_charge_bonus_and_deducts_points():
    result = spend_engine_blood_tithe(EngineSpendBloodTitheRequest(
        turn=1,
        phase="Command",
        active_player=1,
        player_1_units=[],
        player_2_units=[],
        blood_tithe_player=1,
        blood_tithe_points=2,
        buff="charge",
    ))

    assert result["spent"] == 2
    assert result["game_state"]["blood_tithe_points"] == 0
    assert result["game_state"]["blood_tithe_charge_bonus"] == 1
    default_unit = BoardUnit("default", "Default", 1, 1, 1)
    assert default_unit.has_advanced is False
    assert default_unit.has_fallen_back is False
    assert default_unit.capacity == 0
    assert default_unit.embarked_units == []
    assert default_unit.is_embarked is False
    assert default_unit.cannot_charge_this_turn is False
    assert default_unit.remained_stationary is False


def test_activate_waaagh_sets_state_and_five_plus_invulnerable_saves():
    request = EngineActivateArmyRuleRequest(
        turn=1,
        phase="Command",
        active_player=1,
        player_1_units=[{
            "instance_id": "boyz",
            "name": "Boyz",
            "team": 1,
            "current_wounds": 10,
            "max_wounds": 10,
            "keywords": ["Orks"],
            "save": 6,
        }],
        player_2_units=[{
            "instance_id": "enemy-boyz",
            "name": "Enemy Boyz",
            "team": 2,
            "current_wounds": 10,
            "max_wounds": 10,
            "keywords": ["Orks"],
        }],
        army_rule="waaagh",
    )

    updated_state = activate_engine_army_rule(request)

    assert updated_state["waaagh_active"] is True
    assert updated_state["player_1_units"][0]["invulnerable_save"] == 5
    assert updated_state["player_2_units"][0]["invulnerable_save"] == 5


def test_activate_combat_doctrine_persists_selected_doctrine():
    request = EngineActivateArmyRuleRequest(
        turn=1,
        phase="Command",
        active_player=1,
        player_1_units=[],
        player_2_units=[],
        army_rule="combat-doctrine",
        doctrine="Devastator",
    )

    updated_state = activate_engine_army_rule(request)

    assert updated_state["active_doctrine"] == "Devastator"


def test_wave_one_rules_are_attached_to_the_matching_player_and_prompt_at_command_start():
    game_state = create_game_from_rosters(
        {"faction_id": "adeptus-astartes", "entries": []},
        {"faction_id": "adeptus-custodes", "entries": []},
    )

    assert [(rule.faction_id, rule.owner_player_id) for rule in game_state.active_army_rules] == [
        ("adeptus-astartes", 1),
        ("adeptus-custodes", 2),
    ]
    assert game_state.trigger_army_rules(2) == [{
        "faction_id": "adeptus-custodes",
        "rule_name": "Martial Ka'tah",
        "choice_key": "kata_stance",
        "choices": ["Rendax", "Dacatarai"],
        "player_id": 2,
    }]


@pytest.mark.parametrize(
    ("faction_id", "army_rule", "choice", "field"),
    [
        ("adeptus-custodes", "martial-katah", "Rendax", "kata_stance"),
        ("adeptus-mechanicus", "doctrina-imperatives", "Protector", "doctrina_imperative"),
    ],
)
def test_wave_one_command_choice_is_validated_and_persisted(faction_id, army_rule, choice, field):
    request = EngineActivateArmyRuleRequest(
        turn=1,
        phase="Command",
        active_player=1,
        player_1_units=[],
        player_2_units=[],
        active_army_rules=[{
            "faction_id": faction_id,
            "name": FACTION_RULES[faction_id]["name"],
            "description": FACTION_RULES[faction_id]["desc"],
            "owner_player_id": 1,
            "choice_key": "choice",
            "choices": [],
        }],
        army_rule=army_rule,
        choice=choice,
    )

    result = activate_engine_army_rule(request)

    assert result[field] == choice


def test_end_turn_triggers_incoming_players_army_rule_choice():
    result = end_engine_turn(EngineEndTurnRequest(
        turn=1,
        phase="Fight",
        active_player=2,
        player_1_units=[],
        player_2_units=[],
        active_army_rules=[{
            "faction_id": "adeptus-custodes",
            "name": "Martial Ka'tah",
            "description": FACTION_RULES["adeptus-custodes"]["desc"],
            "owner_player_id": 1,
            "choice_key": "kata_stance",
            "choices": ["Rendax", "Dacatarai"],
        }],
    ))

    assert result["active_player"] == 1
    assert result["pending_army_rule_choices"] == [{
        "faction_id": "adeptus-custodes",
        "rule_name": "Martial Ka'tah",
        "choice_key": "kata_stance",
        "choices": ["Rendax", "Dacatarai"],
        "player_id": 1,
    }]


def test_devastator_doctrine_allows_shooting_after_advance():
    request = EngineShootRequest(
        attacker_id="marine",
        attacker_name="Marine",
        attacker_has_advanced=True,
        active_doctrine="Devastator",
        target_id="target",
        target_name="Target",
        weapon={"name": "Bolt rifle", "attacks": 1, "BS": 3, "S": 4, "D": 1},
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 2]):
        result = shoot_engine_attack(request)

    assert result["hit_rolls"] == [3]


def test_failed_dark_pact_applies_d3_mortal_wounds_to_attacking_unit():
    request = EngineShootRequest(
        attacker_id="chaos-unit",
        attacker_name="Chaos Space Marines",
        attacker_current_wounds=5,
        attacker_max_wounds=5,
        attacker_faction_id="chaos-space-marines",
        attacker_leadership=8,
        dark_pact_choice="Lethal Hits",
        target_id="target",
        target_name="Target",
        weapon={"name": "Boltgun", "attacks": 1, "BS": 3, "S": 8, "D": 1},
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 3, 2, *([6] * 20)]):
        result = shoot_engine_attack(request)

    assert result["dark_pact"]["passed"] is False
    assert result["dark_pact"]["mortal_damage"] == 2
    assert result["attacker_current_wounds"] == 3


def test_search_subfaction_includes_generic_and_matching_units_only():
    def unit(unit_id: str, faction_id: str, faction_keywords: list[str]):
        return SimpleNamespace(
            id=unit_id,
            name=unit_id,
            faction_id=faction_id,
            faction_keywords=faction_keywords,
            points=[{"cost": 100}],
            role=None,
            keywords=["INFANTRY"],
        )

    dataset = SimpleNamespace(
        factions=[SimpleNamespace(id="test-faction", name="Test")],
        units=[
            unit("generic", "test-faction", ["Test", "Imperium"]),
            unit("red-klan", "test-faction", ["Test", "Red Klan"]),
            unit("blue-klan", "test-faction", ["Test", "Blue Klan"]),
            unit("other-faction", "other-faction", []),
        ],
    )

    with patch("roster_creator.api.ds", dataset):
        grouped = search_units(faction_id="test-faction|Red Klan", limit=500)

    names = {item["name"] for units in grouped.values() for item in units}
    assert names == {"generic", "red-klan"}


def test_search_orks_includes_units_from_all_klans_when_one_is_selected():
    def unit(unit_id: str, faction_id: str, faction_keywords: list[str]):
        return SimpleNamespace(
            id=unit_id,
            name=unit_id,
            faction_id=faction_id,
            faction_keywords=faction_keywords,
            points=[{"cost": 100}],
            role=None,
            keywords=["INFANTRY"],
        )

    dataset = SimpleNamespace(
        factions=[SimpleNamespace(id="orks", name="Orks")],
        units=[
            unit("goffs-unit", "orks", ["Orks", "Goffs"]),
            unit("evil-sunz-unit", "orks", ["Orks", "Evil Sunz"]),
            unit("other-faction", "other-faction", []),
        ],
    )

    with patch("roster_creator.api.ds", dataset):
        grouped = search_units(faction_id="orks|Goffs", limit=500)

    names = {item["name"] for units in grouped.values() for item in units}
    assert names == {"goffs-unit", "evil-sunz-unit"}


def test_faction_list_includes_necron_dynasties_and_ork_klans():
    dataset = SimpleNamespace(
        factions=[
            SimpleNamespace(id="necrons", name="Necrons"),
            SimpleNamespace(id="orks", name="Orks"),
        ],
        units=[],
    )

    with patch("roster_creator.api.ds", dataset):
        factions = get_factions()

    options = {faction["id"]: faction["subfactions"] for faction in factions}
    assert "Nihilakh" in options["necrons"]
    assert "Goffs" in options["orks"]


def test_gain_cp_only_increments_the_player_entering_command():
    game_state = GameState()

    assert game_state.player_1_cp == 0
    assert game_state.player_2_cp == 0
    game_state.gain_cp(1)

    assert game_state.player_1_cp == 1
    assert game_state.player_2_cp == 0
    game_state.gain_cp(2)

    assert game_state.player_1_cp == 1
    assert game_state.player_2_cp == 1
    game_state.player_1_cp = 6
    game_state.gain_cp(1)
    assert game_state.player_1_cp == 6


def test_faction_rules_include_combat_doctrines_orks_and_necrons():
    assert FACTION_RULES["adeptus-astartes"]["name"] == "Combat Doctrines"
    doctrines = FACTION_RULES["adeptus-astartes"]["desc"]
    assert "Each Doctrine can only be selected once per battle" in doctrines
    assert "Assault Doctrine" in doctrines
    assert "[ASSAULT]" in doctrines
    assert "Tactical Doctrine" in doctrines
    assert FACTION_RULES["orks"]["name"] == "WAAAGH!"
    assert FACTION_RULES["necrons"]["name"] == "Reanimation Protocols"
    assert FACTION_RULES["adeptus-custodes"]["name"] == "Martial Ka'tah"
    assert FACTION_RULES["chaos-space-marines"]["name"] == "Dark Pacts"
    assert FACTION_RULES["adeptus-mechanicus"]["name"] == "Doctrina Imperatives"
    assert get_engine_faction_rules() == FACTION_RULES


def test_new_game_starts_in_deployment_with_units_off_board():
    game_state = create_game_from_rosters(
        {"entries": [{"instance_id": "overlord-1", "datasheet_id": "overlord", "size": 1}]},
        {"entries": [{"instance_id": "intercessors-1", "datasheet_id": "intercessor-squad", "size": 5}]},
    )

    assert game_state.phase == "Deployment"
    assert game_state.player_1_cp == 0
    assert game_state.player_2_cp == 0
    assert len(game_state.terrain) == 10
    assert sum(piece.blocks_los for piece in game_state.terrain) == 8
    assert [piece.id for piece in game_state.terrain] == [
        "western-ruin",
        "eastern-ruin",
        "northwest-building",
        "northeast-building",
        "southwest-building",
        "southeast-building",
        "western-forest",
        "eastern-forest",
        "north-barricade",
        "south-barricade",
    ]
    assert [
        (piece.x, piece.y, piece.width, piece.depth, piece.blocks_los)
        for piece in game_state.terrain
    ] == [
        (25.0, 22.0, 16.0, 14.0, True),
        (49.0, 30.0, 16.0, 14.0, True),
        (7.0, 25.0, 10.0, 8.0, True),
        (73.0, 25.0, 10.0, 8.0, True),
        (7.0, 39.0, 10.0, 8.0, True),
        (73.0, 39.0, 10.0, 8.0, True),
        (10.0, 14.0, 12.0, 9.0, False),
        (68.0, 43.0, 12.0, 9.0, False),
        (43.0, 16.0, 6.0, 2.0, True),
        (43.0, 48.0, 6.0, 2.0, True),
    ]
    assert [piece.type for piece in game_state.terrain] == [
        "ruin",
        "ruin",
        "building",
        "building",
        "building",
        "building",
        "forest",
        "forest",
        "barricade",
        "barricade",
    ]
    assert [piece.height for piece in game_state.terrain] == [3, 3, 3, 3, 3, 3, 1, 1, 1, 1]
    assert [piece.breachable for piece in game_state.terrain] == [
        True, True, False, False, False, False, True, True, True, True,
    ]
    assert len(game_state.objectives) == 5
    assert game_state.objectives == [
        {"id": 1, "x": 45.0, "y": 6.0, "controlled_by": 0},
        {"id": 2, "x": 22.5, "y": 33.0, "controlled_by": 0},
        {"id": 3, "x": 45.0, "y": 33.0, "controlled_by": 0},
        {"id": 4, "x": 67.5, "y": 33.0, "controlled_by": 0},
        {"id": 5, "x": 45.0, "y": 60.0, "controlled_by": 0},
    ]
    for unit in [*game_state.player_1_units, *game_state.player_2_units]:
        assert (unit.x, unit.y) == (0.0, 0.0)
        assert unit.is_deployed is False
    assert game_state.player_1_units[0].movement == 5.0
    assert game_state.player_1_units[0].stats == {
        "M": "5",
        "T": "5",
        "SV": "2",
        "W": "6",
        "LD": "6",
        "OC": "1",
    }
    assert set(game_state.player_1_units[0].weapons[0]["stats"]) == {
        "Range",
        "A",
        "BS",
        "WS",
        "S",
        "AP",
        "D",
    }
    assert game_state.player_1_units[0].weapons[0]["stats"]["Range"] == "Melee"
    assert game_state.player_1_units[0].weapons[0]["stats"] == {
        "Range": "Melee",
        "A": 4,
        "BS": "-",
        "WS": 2,
        "S": 8,
        "AP": -3,
        "D": 2,
    }
    assert game_state.player_2_units[0].movement == 6.0
    assert get_model_count(game_state.player_2_units[0]) == 5
    assert game_state.player_2_units[0].wounds_per_model == 2


def test_board_unit_generates_coherent_models_centered_on_unit_position():
    unit = BoardUnit(
        instance_id="squad",
        name="Squad",
        team=1,
        x=12,
        y=15,
        current_wounds=5,
        max_wounds=5,
        max_models=5,
    )

    assert len(unit.models) == 5
    assert (unit.x, unit.y) == pytest.approx((12, 15))
    assert (sum(model.x for model in unit.models) / 5,
            sum(model.y for model in unit.models) / 5) == pytest.approx((12, 15))
    assert all(model.wounds == 1 for model in unit.models)
    assert unit_is_coherent(unit)


def test_unit_coherency_enforces_chain_spread_and_vertical_limits():
    unit = BoardUnit(
        instance_id="coherency",
        name="Coherency",
        team=1,
        current_wounds=3,
        max_wounds=3,
        models=[
            {"model_id": "a", "x": 0, "y": 0, "z": 0, "wounds": 1},
            {"model_id": "b", "x": 1.5, "y": 0, "z": 0, "wounds": 1},
            {"model_id": "c", "x": 3, "y": 0, "z": 5, "wounds": 1},
        ],
    )

    assert check_unit_coherency(unit) == (True, "")

    unit.models[2].x = 10.6
    assert check_unit_coherency(unit) == (
        False,
        "Model is out of coherency (spread too far)",
    )

    unit.models[2].x = 1.5
    unit.models[2].z = 5.1
    assert check_unit_coherency(unit) == (
        False,
        "Model is out of coherency (spread too far)",
    )

    unit.models = unit.models[:2]
    unit.models[1].x = 2.01
    unit.models[1].z = 0
    assert check_unit_coherency(unit) == (
        False,
        "Model is out of coherency (isolated)",
    )


@pytest.mark.parametrize("keyword", ["VEHICLE", "Monster"])
def test_single_model_and_vehicle_or_monster_units_pass_coherency(keyword):
    unit = BoardUnit(
        instance_id="exempt",
        name="Exempt",
        team=1,
        current_wounds=2,
        max_wounds=2,
        keywords=[keyword],
        models=[
            {"model_id": "a", "x": 0, "y": 0, "wounds": 1},
            {"model_id": "b", "x": 100, "y": 0, "wounds": 1},
        ],
    )

    assert check_unit_coherency(unit) == (True, "")


def test_single_model_unit_passes_coherency():
    unit = BoardUnit(
        instance_id="solo",
        name="Solo",
        team=1,
        current_wounds=1,
        max_wounds=1,
        models=[{"model_id": "solo:model-1", "x": 0, "y": 0, "wounds": 1}],
    )

    assert check_unit_coherency(unit) == (True, "")


def test_roster_models_use_dataset_base_sizes_and_vehicle_fallbacks():
    game_state = create_game_from_rosters(
        {
            "entries": [
                {"instance_id": "guardsmen", "datasheet_id": "cadian-shock-troops", "size": 10},
                {"instance_id": "terminators", "datasheet_id": "terminator-squad", "size": 5},
                {"instance_id": "dreadnought", "datasheet_id": "redemptor-dreadnought", "size": 1},
                {"instance_id": "land-raider", "datasheet_id": "land-raider", "size": 1},
                {"instance_id": "stompa", "datasheet_id": "stompa", "size": 1},
            ]
        },
        {"entries": []},
    )

    units = {unit.instance_id: unit for unit in game_state.player_1_units}
    assert units["guardsmen"].models[0].base_size == pytest.approx(25 / 25.4)
    assert units["terminators"].models[0].base_size == pytest.approx(40 / 25.4)
    assert units["dreadnought"].models[0].base_size == pytest.approx(90 / 25.4)
    assert units["land-raider"].models[0].base_size == 5.0
    assert units["stompa"].models[0].base_size == 6.0


def test_large_vehicle_footprint_cannot_squeeze_through_a_narrow_terrain_gap():
    upper_building = Terrain(
        "upper-building", 14, 4, 2, 10, True, "building", breachable=False
    )
    lower_building = Terrain(
        "lower-building", 14, 17, 2, 10, True, "building", breachable=False
    )
    terrain = [upper_building, lower_building]
    land_raider = BoardUnit(
        "land-raider",
        "Land Raider",
        1,
        16,
        16,
        x=5,
        y=11.5,
        keywords=["VEHICLE"],
        model_count=1,
        base_size=5.0,
    )
    infantry = BoardUnit(
        "guardsman",
        "Guardsman",
        1,
        1,
        1,
        x=5,
        y=11.5,
        keywords=["INFANTRY"],
        model_count=1,
        base_size=1.0,
    )

    assert terrain_blocks_movement(land_raider, 15, 11.5, terrain) is True
    assert terrain_blocks_movement(infantry, 15, 11.5, terrain) is False


def test_game_creation_preserves_enhancement_name_and_id():
    game_state = create_game_from_rosters(
        {"entries": []},
        {
            "entries": [
                {
                    "instance_id": "ork-warboss",
                    "datasheet_id": "warboss",
                    "size": 1,
                    "points": 115,
                    "enhancement": "Headwoppa's Killchoppa",
                    "enhancement_id": "headwoppas-killchoppa-war-horde",
                }
            ]
        },
    )

    warboss = game_state.player_2_units[0]
    assert warboss.points == 115
    assert warboss.enhancement == "Headwoppa's Killchoppa"
    assert warboss.enhancement_id == "headwoppas-killchoppa-war-horde"


def test_game_creation_preserves_player_detachments_and_enhancement_invulnerable_save():
    game_state = create_game_from_rosters(
        {
            "detachment_id": "awakened-dynasty",
            "entries": [{
                "instance_id": "overlord",
                "datasheet_id": "overlord",
                "size": 1,
                "enhancement": "Test Enhancement",
                "invulnerable_save": 4,
            }],
        },
        {"detachment_id": "none", "entries": []},
    )

    assert game_state.player_1_detachment_id == "awakened-dynasty"
    assert game_state.player_2_detachment_id == "none"
    assert game_state.player_1_units[0].invulnerable_save == 4


def test_game_creation_applies_structured_11e_artificer_armour_effects():
    game_state = create_game_from_rosters(
        {"faction_id": "adeptus-astartes", "detachment_id": "gladius-task-force", "entries": [{
            "instance_id": "captain",
            "datasheet_id": "captain",
            "size": 1,
            "enhancement": "Artificer Armour",
            "enhancement_id": "artificer-armour-gladius-task-force-adeptus-astartes",
            "assigned_detachment": "gladius-task-force",
        }]},
        {"faction_id": "necrons", "entries": []},
    )

    captain = game_state.player_1_units[0]
    assert captain.save == 2
    assert captain.feel_no_pain == 5
    assert captain.enhancement_id == "artificer-armour-gladius-task-force-adeptus-astartes"


def test_prepare_roster_enhancements_resolves_pinned_id_without_legacy_mcp():
    roster = {
        "faction_id": "adeptus-astartes",
        "detachment_id": "gladius-task-force",
        "entries": [{
            "instance_id": "captain",
            "enhancement": "Artificer Armour",
            "assigned_detachment": "gladius-task-force",
        }],
    }

    with patch("roster_creator.api.load_mcp_faction_file", side_effect=AssertionError("legacy MCP used")):
        prepared = prepare_roster_enhancements(roster)

    assert prepared["entries"][0]["enhancement_id"] == "artificer-armour-gladius-task-force-adeptus-astartes"


def test_start_game_uses_pinned_enhancement_data_without_legacy_mcp(monkeypatch):
    def forbidden_legacy_lookup(*args, **kwargs):
        raise AssertionError("engine startup must not load legacy MCP enhancement data")

    monkeypatch.setattr("roster_creator.api.load_mcp_faction_file", forbidden_legacy_lookup)
    game_state = start_engine_game(EngineStartGameRequest(
        roster_1={
            "faction_id": "adeptus-astartes",
            "detachment_id": "gladius-task-force",
            "entries": [{
                "instance_id": "captain",
                "datasheet_id": "captain",
                "size": 1,
                "enhancement": "Artificer Armour",
                "enhancement_id": "artificer-armour-gladius-task-force-adeptus-astartes",
                "assigned_detachment": "gladius-task-force",
            }],
        },
        roster_2={"faction_id": "necrons", "entries": []},
    ))

    assert game_state["player_1_units"][0]["feel_no_pain"] == 5


def test_conditional_enhancement_is_not_applied_as_an_unconditional_save():
    roster = {
        "faction_id": "adepta-sororitas",
        "detachment_id": "penitent-host",
        "entries": [{
            "instance_id": "penitent-character",
            "datasheet_id": "mortifiers",
            "size": 1,
            "enhancement": "Refrain of Enduring Faith",
            "enhancement_id": "refrain-of-enduring-faith-penitent-host-adepta-sororitas",
            "assigned_detachment": "penitent-host",
        }],
    }

    state = create_game_from_rosters(roster, {"faction_id": "necrons", "entries": []})

    assert state.player_1_units[0].invulnerable_save == 6


def test_roster_model_count_is_preserved_for_large_squads():
    game_state = create_game_from_rosters(
        {
            "entries": [
                {
                    "instance_id": "warriors-20",
                    "datasheet_id": "necron-warriors",
                    "size": 20,
                }
            ]
        },
        {"entries": []},
    )

    warriors = game_state.player_1_units[0]
    assert get_model_count(warriors) == 20
    assert warriors.max_wounds == get_model_count(warriors) * warriors.wounds_per_model


def test_build_units_preserves_points_logs_data_and_includes_weapon_profiles(capsys):
    game_state = create_game_from_rosters(
        {
            "entries": [{
                "instance_id": "intercessors-5",
                "datasheet_id": "intercessor-squad",
                "size": 5,
                "points": 80,
            }]
        },
        {"entries": []},
    )

    intercessors = game_state.player_1_units[0]
    assert intercessors.points == 80
    assert intercessors.weapons
    assert all(
        {"range", "attacks", "S", "AP", "D"} <= weapon.keys()
        for weapon in intercessors.weapons
    )
    assert (
        f"Building {intercessors.name} - Points: 80, Weapons:"
        in capsys.readouterr().out
    )


def test_build_units_parses_invuln_sv_from_unit_profile():
    unit = SimpleNamespace(
        name="Profile Invulnerable Unit",
        profile_at=lambda _: {
            "M": '6"',
            "W": "2",
            "T": "5",
            "Sv": "4",
            "invuln_sv": "4+",
        },
        weapons=[],
        keywords=[],
        faction_keywords=[],
        wargear_options=[],
        points=[{"models": 5, "cost": 100}],
    )
    fake_dataset = SimpleNamespace(
        units=SimpleNamespace(find=lambda _: unit),
        weapons=SimpleNamespace(find=lambda _: None),
    )

    with patch.object(engine_state.Dataset, "embedded", return_value=fake_dataset):
        game_state = create_game_from_rosters(
            {"entries": [{
                "instance_id": "profile-invulnerable-5",
                "datasheet_id": "profile-invulnerable-unit",
                "size": 5,
            }]},
            {"entries": []},
        )

    assert game_state.player_1_units[0].invulnerable_save == 4


def test_build_units_preserves_wargear_quantity_and_all_profiles():
    plasma = SimpleNamespace(
        name="Plasma Gun",
        type="ranged",
        profiles=[{"name": "Standard", "range": 24, "stats": {"A": 1, "BS": 3, "S": 8, "AP": -3, "D": 2}}],
    )
    combi = SimpleNamespace(
        name="Combi-weapon",
        type="ranged",
        profiles=[
            {"name": "Bolter", "range": 24, "stats": {"A": 2, "BS": 3, "S": 4, "AP": 0, "D": 1}},
            {"name": "Melta", "range": 12, "stats": {"A": 1, "BS": 3, "S": 9, "AP": -4, "D": "D3+1"}},
        ],
    )
    unit = SimpleNamespace(
        name="Profile Squad",
        profile_at=lambda _: {"M": '6"', "W": "1", "T": "4", "Sv": "3"},
        weapons=[plasma, combi],
        keywords=[],
        faction_keywords=[],
        wargear_options=[],
        points=[{"models": 5, "cost": 100}],
    )
    fake_dataset = SimpleNamespace(
        units=SimpleNamespace(find=lambda _: unit),
        weapons=SimpleNamespace(find=lambda name: {"Plasma Gun": plasma, "Combi-weapon": combi}.get(name)),
    )

    with patch.object(engine_state.Dataset, "embedded", return_value=fake_dataset):
        game_state = create_game_from_rosters(
            {"entries": [{
                "instance_id": "profile-squad",
                "datasheet_id": "profile-squad",
                "size": 5,
                "wargear": [{"name": "Plasma Gun", "quantity": 2}],
            }]},
            {"entries": []},
        )

    weapons = game_state.player_1_units[0].weapons
    assert [weapon["name"] for weapon in weapons].count("Plasma Gun") == 2
    assert {weapon["name"] for weapon in weapons} >= {"Combi-weapon - Bolter", "Combi-weapon - Melta"}


def test_build_units_resolves_combined_wargear_to_real_profiles():
    bolter = SimpleNamespace(
        name="Bolter",
        type="ranged",
        profiles=[{"name": "", "range": 24, "stats": {"A": 2, "BS": 3, "S": 4, "AP": 0, "D": 1}}],
    )
    melta = SimpleNamespace(
        name="Melta Gun",
        type="ranged",
        profiles=[{"name": "", "range": 12, "stats": {"A": 1, "BS": 3, "S": 9, "AP": -4, "D": "D3+1"}}],
    )
    unit = SimpleNamespace(
        name="Combined Squad",
        profile_at=lambda _: {"M": '6"', "W": "1", "T": "4", "Sv": "3"},
        weapons=[],
        keywords=[],
        faction_keywords=[],
        wargear_options=[],
        points=[{"models": 5, "cost": 100}],
    )
    weapons_by_name = {"Bolter": bolter, "Melta Gun": melta}
    fake_dataset = SimpleNamespace(
        units=SimpleNamespace(find=lambda _: unit),
        weapons=SimpleNamespace(find=lambda name: weapons_by_name.get(name)),
    )

    with patch.object(engine_state.Dataset, "embedded", return_value=fake_dataset):
        game_state = create_game_from_rosters(
            {"entries": [{
                "instance_id": "combined-squad",
                "datasheet_id": "combined-squad",
                "size": 5,
                "wargear": [{"name": "Bolter + Melta Gun"}],
            }]},
            {"entries": []},
        )

    assert {weapon["name"] for weapon in game_state.player_1_units[0].weapons} == {
        "Bolter",
        "Melta Gun",
    }


def test_build_units_includes_flayed_ones_infiltrators_ability_as_keyword():
    game_state = create_game_from_rosters(
        {
            "entries": [{
                "instance_id": "flayed-ones-5",
                "datasheet_id": "flayed-ones",
                "size": 5,
            }]
        },
        {"entries": []},
    )

    assert game_state.player_1_units[0].keywords == [
        "Infantry",
        "Flayed Ones",
        "Necrons",
        "Infiltrators",
    ]


def test_weapon_profiles_without_stats_use_complete_fallback_defaults():
    weapon = SimpleNamespace(name="Fallback rifle", type="ranged", profiles=[])
    unit = SimpleNamespace(
        name="Fallback squad",
        profile_at=lambda _: {"M": '6"', "W": "1", "T": "4", "Sv": "3"},
        weapons=[weapon],
        keywords=[],
        faction_keywords=[],
        wargear_options=[],
        points=[{"models": 5, "cost": 100}],
    )
    fake_dataset = SimpleNamespace(
        units=SimpleNamespace(find=lambda _: unit),
        weapons=SimpleNamespace(find=lambda _: None),
    )

    with patch.object(engine_state.Dataset, "embedded", return_value=fake_dataset):
        game_state = create_game_from_rosters(
            {"entries": [{
                "instance_id": "fallback-5",
                "datasheet_id": "fallback-squad",
                "size": 5,
            }]},
            {"entries": []},
        )

    assert game_state.player_1_units[0].points == 100
    assert game_state.player_1_units[0].weapons[0] == {
        "name": "Fallback rifle",
        "range": 24,
        "attacks": 1,
        "S": 4,
        "AP": 0,
        "D": 1,
        "stats": {
            "Range": 24,
            "A": 1,
            "BS": "-",
            "WS": "-",
            "S": 4,
            "AP": 0,
            "D": 1,
        },
    }


def test_roster_attachment_marks_leader_and_bodyguard():
    game_state = create_game_from_rosters(
        {
            "entries": [
                {
                    "instance_id": "warriors-10",
                    "datasheet_id": "necron-warriors",
                    "size": 10,
                },
                {
                    "instance_id": "overlord-1",
                    "datasheet_id": "overlord",
                    "size": 1,
                    "attached_to": "warriors-10",
                },
            ]
        },
        {"entries": []},
    )

    warriors, overlord = game_state.player_1_units
    assert warriors.is_attached_bodyguard is True
    assert warriors.is_attached_leader is False
    assert overlord.is_attached_leader is True
    assert overlord.attached_to == warriors.instance_id


def test_check_battle_shock_uses_model_count_and_sets_objective_control_to_zero():
    wounded_unit = BoardUnit(
        "wounded",
        "Wounded unit",
        1,
        8,
        20,
        model_count=4,
        max_models=10,
        wounds_per_model=2,
        objective_control=4,
        leadership=7,
    )
    half_strength_unit = BoardUnit(
        "half",
        "Half strength",
        1,
        9,
        20,
        model_count=5,
        max_models=10,
        wounds_per_model=2,
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[2, 3]) as roll:
        assert check_battle_shock(wounded_unit) is True
        assert wounded_unit.is_battle_shocked is True
        assert wounded_unit.objective_control == 0
        roll.assert_has_calls([((1, 6),), ((1, 6),)])
        roll.reset_mock()
        assert check_battle_shock(half_strength_unit) is False
        roll.assert_not_called()

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 3]):
        assert check_battle_shock(wounded_unit) is False
        assert wounded_unit.is_battle_shocked is False
        assert wounded_unit.objective_control == 4


def test_battle_shock_recovers_when_unit_is_no_longer_below_half_strength():
    unit = BoardUnit(
        "wounded",
        "Wounded unit",
        1,
        8,
        20,
        model_count=4,
        max_models=10,
        wounds_per_model=2,
        objective_control=3,
    )
    with patch("roster_creator.engine.state.random.randint", side_effect=[1, 1]):
        assert check_battle_shock(unit) is True

    unit.current_wounds = 12
    set_model_count(unit, 6)
    with patch("roster_creator.engine.state.random.randint") as roll:
        assert check_battle_shock(unit) is False

    assert unit.is_battle_shocked is False
    assert unit.objective_control == 3
    roll.assert_not_called()


def test_battle_shocked_unit_cannot_use_the_grenade_stratagem():
    request = EngineGrenadeRequest(
        turn=1,
        phase="Shooting",
        active_player=1,
        player_1_cp=1,
        player_1_units=[{
            "instance_id": "grenadier",
            "name": "Grenadier",
            "team": 1,
            "current_wounds": 1,
            "max_wounds": 1,
            "x": 10,
            "y": 10,
            "is_deployed": True,
            "is_battle_shocked": True,
        }],
        player_2_units=[{
            "instance_id": "target",
            "name": "Target Unit",
            "team": 2,
            "current_wounds": 1,
            "max_wounds": 1,
            "x": 18,
            "y": 10,
            "is_deployed": True,
        }],
        attacker_id="grenadier",
        target_id="target",
    )

    with patch("roster_creator.engine.state.random.randint") as roll:
        with pytest.raises(HTTPException, match="cannot use Stratagems"):
            resolve_engine_grenade(request)

    roll.assert_not_called()


def test_deployment_zones_match_each_supported_map_and_are_independent():
    assert get_deployment_zones("Dawn of War") == (
        {"x": 0, "y": 0, "width": 900, "height": 120},
        {"x": 0, "y": 540, "width": 900, "height": 120},
    )
    assert get_deployment_zones("Hammer and Anvil") == (
        {"x": 0, "y": 0, "width": 120, "height": 660},
        {"x": 780, "y": 0, "width": 120, "height": 660},
    )
    assert get_deployment_zones("Search and Destroy") == (
        {"x": 0, "y": 0, "width": 200, "height": 200},
        {"x": 700, "y": 460, "width": 200, "height": 200},
    )
    player_one, _ = get_deployment_zones("Search and Destroy")
    player_one["x"] = 100
    assert get_deployment_zones("Search and Destroy")[0]["x"] == 0


def test_objective_locations_match_each_deployment_map():
    assert get_objectives_for_map("Dawn of War") == [
        {"id": 1, "x": 45.0, "y": 6.0, "controlled_by": 0},
        {"id": 2, "x": 22.5, "y": 33.0, "controlled_by": 0},
        {"id": 3, "x": 45.0, "y": 33.0, "controlled_by": 0},
        {"id": 4, "x": 67.5, "y": 33.0, "controlled_by": 0},
        {"id": 5, "x": 45.0, "y": 60.0, "controlled_by": 0},
    ]
    assert get_objectives_for_map("Hammer and Anvil") == [
        {"id": 1, "x": 6.0, "y": 33.0, "controlled_by": 0},
        {"id": 2, "x": 30.0, "y": 33.0, "controlled_by": 0},
        {"id": 3, "x": 45.0, "y": 33.0, "controlled_by": 0},
        {"id": 4, "x": 60.0, "y": 33.0, "controlled_by": 0},
        {"id": 5, "x": 84.0, "y": 33.0, "controlled_by": 0},
    ]
    assert get_objectives_for_map("Search and Destroy") == [
        {"id": 1, "x": 10.0, "y": 10.0, "controlled_by": 0},
        {"id": 2, "x": 45.0, "y": 18.0, "controlled_by": 0},
        {"id": 3, "x": 30.0, "y": 33.0, "controlled_by": 0},
        {"id": 4, "x": 60.0, "y": 33.0, "controlled_by": 0},
        {"id": 5, "x": 80.0, "y": 56.0, "controlled_by": 0},
    ]


def test_game_creation_uses_distinct_terrain_for_each_deployment_map():
    expected_layouts = {
        "Dawn of War": [
            ("western-ruin", "ruin", 25.0, 22.0),
            ("eastern-ruin", "ruin", 49.0, 30.0),
            ("northwest-building", "building", 7.0, 25.0),
            ("northeast-building", "building", 73.0, 25.0),
            ("southwest-building", "building", 7.0, 39.0),
            ("southeast-building", "building", 73.0, 39.0),
            ("western-forest", "forest", 10.0, 14.0),
            ("eastern-forest", "forest", 68.0, 43.0),
            ("north-barricade", "barricade", 43.0, 16.0),
            ("south-barricade", "barricade", 43.0, 48.0),
        ],
        "Hammer and Anvil": [
            ("central-ruin", "ruin", 35.0, 25.0),
            ("top-forest", "forest", 39.0, 2.0),
            ("bottom-forest", "forest", 39.0, 56.0),
        ],
        "Search and Destroy": [
            ("top-right-crater", "crater", 76.0, 4.0),
            ("bottom-left-crater", "crater", 5.0, 53.0),
            ("north-barricade", "barricade", 35.0, 23.0),
            ("south-barricade", "barricade", 47.0, 41.0),
        ],
    }

    for deployment_map, expected_terrain in expected_layouts.items():
        game_state = create_game_from_rosters(
            {"entries": []},
            {"entries": []},
            deployment_map=deployment_map,
        )
        assert [
            (piece.id, piece.type, piece.x, piece.y)
            for piece in game_state.terrain
        ] == expected_terrain
        assert game_state.objectives == get_objectives_for_map(deployment_map)


def test_primary_scoring_uses_objective_control_totals():
    game_state = GameState(
        player_1_units=[BoardUnit(
            "p1", "High OC unit", 1, 10, 10,
            x=41, y=29, model_count=1, objective_control=4, is_deployed=True,
        )],
        player_2_units=[BoardUnit(
            "p2", "Low OC unit", 2, 10, 10,
            x=41, y=29, model_count=3, objective_control=1, is_deployed=True,
        )],
    )

    assert calculate_primary_score(game_state, 1) == 5
    assert game_state.objectives[2]["controlled_by"] == 1


def test_primary_scoring_awards_five_vp_per_active_player_controlled_objective():
    game_state = GameState(
        player_1_units=[
            BoardUnit(
                "p1",
                "Player 1 unit",
                1,
                10,
                10,
                x=41,
                y=29,
                model_count=5,
                is_deployed=True,
            )
        ],
        player_2_units=[
            BoardUnit(
                "p2",
                "Player 2 unit",
                2,
                10,
                10,
                x=41,
                y=29,
                model_count=2,
                is_deployed=True,
            )
        ],
    )

    assert calculate_primary_score(game_state, 1) == 5
    assert game_state.player_1_vp == 5
    assert game_state.player_2_vp == 0
    assert [objective["controlled_by"] for objective in game_state.objectives] == [0, 0, 1, 0, 0]


def test_primary_scoring_measures_unit_center_within_30_pixels_and_is_idempotent():
    game_state = GameState(
        player_1_units=[
            BoardUnit(
                "at-boundary",
                "Boundary unit",
                1,
                1,
                1,
                x=38,
                y=29,
                model_count=1,
                is_deployed=True,
            ),
            BoardUnit(
                "outside",
                "Outside unit",
                1,
                1,
                1,
                x=37.9,
                y=29,
                model_count=100,
                is_deployed=True,
            ),
        ],
    )

    assert calculate_primary_score(game_state, 1) == 5
    assert calculate_primary_score(game_state, 1) == 0
    assert game_state.player_1_vp == 5
    assert "1:1" in game_state.primary_scored


def test_primary_scoring_is_capped_at_15_per_round_and_45_per_game():
    objectives = GameState().objectives
    game_state = GameState(player_1_units=[
        BoardUnit(
            f"p1-{objective['id']}",
            "Player 1 unit",
            1,
            1,
            1,
            x=objective["x"] - 4,
            y=objective["y"] - 4,
            is_deployed=True,
        )
        for objective in objectives[:4]
    ])

    assert calculate_primary_score(game_state, 1) == 15
    assert game_state.player_1_vp == 15
    assert game_state.player_1_primary_vp == 15

    for turn in (2, 3):
        game_state.turn = turn
        assert calculate_primary_score(game_state, 1) == 15
    game_state.turn = 4

    assert calculate_primary_score(game_state, 1) == 0
    assert game_state.player_1_vp == 45
    assert game_state.player_1_primary_vp == 45


def test_score_primary_endpoint_scores_command_phase_and_advances_to_movement():
    result = score_engine_primary(EngineEndTurnRequest(
        turn=1,
        phase="Command",
        active_player=1,
        player_1_units=[{
            "instance_id": "p1",
            "name": "Player 1 unit",
            "team": 1,
            "current_wounds": 1,
            "max_wounds": 1,
            "x": 41,
            "y": 29,
            "is_deployed": True,
        }],
        player_2_units=[],
    ))

    assert result["phase"] == "Movement"
    assert result["player_1_vp"] == 5
    assert result["objectives"][2]["controlled_by"] == 1
    after_end_turn = end_engine_turn(EngineEndTurnRequest(**result))
    assert after_end_turn["player_1_vp"] == 5


def test_primary_scoring_ties_are_neutral_and_battle_shocked_units_contribute_no_oc():
    game_state = GameState(
        player_1_units=[
            BoardUnit(
                "p1",
                "Player 1 unit",
                1,
                10,
                10,
                x=41,
                y=29,
                model_count=5,
                is_deployed=True,
                is_battle_shocked=True,
            )
        ],
        player_2_units=[
            BoardUnit(
                "p2",
                "Player 2 unit",
                2,
                10,
                10,
                x=41,
                y=29,
                model_count=1,
                is_deployed=True,
            )
        ],
    )

    assert calculate_primary_score(game_state, 2) == 5
    assert game_state.player_1_vp == 0
    assert game_state.player_2_vp == 5
    assert game_state.objectives[2]["controlled_by"] == 2


def test_failed_battle_shock_removes_objective_control():
    game_state = GameState(player_1_units=[BoardUnit(
        "p1",
        "Wounded unit",
        1,
        4,
        10,
        x=41,
        y=29,
        model_count=4,
        max_models=10,
        objective_control=5,
        is_deployed=True,
    )])

    with patch("roster_creator.engine.state.random.randint", side_effect=[2, 3]):
        assert check_battle_shock(game_state.player_1_units[0]) is True

    assert calculate_primary_score(game_state, 1) == 0
    assert game_state.objectives[2]["controlled_by"] == 0


def test_start_game_uses_selected_deployment_map_and_missions():
    player_1_disposition, player_2_disposition = FORCE_DISPOSITIONS[:2]
    secondary_names = {
        card["id"]: card["name"] for card in SECONDARY_MISSION_DECK
    }
    game_state = start_engine_game(EngineStartGameRequest(
        roster_1={
            "faction_id": "necrons",
            "detachment_id": "awakened-dynasty",
            "force_disposition": player_1_disposition,
            "entries": [
                {"instance_id": "overlord-1", "datasheet_id": "overlord", "size": 1}
            ]
        },
        roster_2={
            "faction_id": "adeptus-astartes",
            "detachment_id": "gladius-task-force",
            "force_disposition": player_2_disposition,
            "entries": [
                {"instance_id": "intercessors-1", "datasheet_id": "intercessor-squad", "size": 5}
            ]
        },
        deployment_map="Hammer and Anvil",
        player_1_secondaries=[
            secondary_names["assassination"],
            secondary_names["bring-it-down"],
        ],
    ))

    assert game_state["deployment_map"] == "Hammer and Anvil"
    assert game_state["primary_mission"] == MISSION_MATRIX[
        (player_1_disposition, player_2_disposition)
    ]
    assert game_state["player_2_primary_mission"] == MISSION_MATRIX[
        (player_2_disposition, player_1_disposition)
    ]
    assert game_state["mission_mode"] == "Matched Play"
    assert game_state["player_1_force_disposition"] == player_1_disposition
    assert game_state["player_2_force_disposition"] == player_2_disposition
    assert game_state["player_1_secondaries"] == [
        secondary_names["assassination"],
        secondary_names["bring-it-down"],
    ]
    assert game_state["player_1_detachment_id"] == "awakened-dynasty"
    assert game_state["player_2_detachment_id"] == "gladius-task-force"
    assert game_state["player_1_zone"] == {
        "x": 0,
        "y": 0,
        "width": 120,
        "height": 660,
    }
    assert game_state["objectives"] == get_objectives_for_map("Hammer and Anvil")


def test_mission_matrix_uses_every_dataset_force_disposition_pair():
    assert len(MISSION_MATRIX) == len(FORCE_DISPOSITIONS) ** 2
    assert set(MISSION_MATRIX) == {
        (player_disposition, opponent_disposition)
        for player_disposition in FORCE_DISPOSITIONS
        for opponent_disposition in FORCE_DISPOSITIONS
    }
    assert set(MISSION_MATRIX.values()) <= set(PRIMARY_MISSION_NAMES)


def test_mission_catalog_is_loaded_from_embedded_11th_edition_data():
    dispositions_by_id = {
        disposition["id"]: disposition["name"]
        for disposition in MISSION_DATASET.force_dispositions.all
        if disposition["game_version"]["edition"] == "11th"
    }
    primary_cards = [
        card
        for card in MISSION_DATASET.mission_cards.all
        if card["card_type"] == "primary"
        and card["game_version"]["edition"] == "11th"
    ]
    secondary_cards = [
        card
        for card in MISSION_DATASET.mission_cards.all
        if card["card_type"] == "secondary"
        and card["game_version"]["edition"] == "11th"
    ]

    assert set(MISSION_DATA["primary"]) == {card["id"] for card in primary_cards}
    assert set(MISSION_DATA["secondary"]) == {card["id"] for card in secondary_cards}
    assert all(
        MISSION_DATA["primary"][card["id"]]["desc"] == card["text"]
        for card in primary_cards
    )
    assert all(
        MISSION_DATA["secondary"][card["id"]]["desc"] == card["text"]
        for card in secondary_cards
    )
    assert FORCE_DISPOSITIONS == tuple(dispositions_by_id.values())
    assert MISSION_MATRIX == {
        (
            dispositions_by_id[matchup["disposition"]],
            dispositions_by_id[matchup["opponent_disposition"]],
        ): MISSION_DATA["primary"][matchup["mission_id"]]["name"]
        for matchup in MISSION_DATASET.mission_matchups.all
        if matchup["game_version"]["edition"] == "11th"
    }


def test_missing_mission_card_text_uses_scoring_dsl_description():
    card = {
        "text": "",
        "awards": [{
            "trigger": {"timing": "end-of-turn"},
            "vp": 5,
        }],
    }

    assert engine_state._mission_card_description(card)
    assert engine_state._mission_card_description(card) == "\n".join(
        engine_state.describe_scoring_card(card)
    )


def test_open_play_start_accepts_a_drawn_mission():
    drawn_mission = PRIMARY_MISSION_NAMES[0]
    game_state = start_engine_game(EngineStartGameRequest(
        roster_1={
            "faction_id": "necrons",
            "force_disposition": "Reconnaissance",
            "entries": [],
        },
        roster_2={
            "faction_id": "orks",
            "force_disposition": "Disruption",
            "entries": [],
        },
        mission_mode="Open Play",
        primary_mission=drawn_mission,
    ))

    assert game_state["mission_mode"] == "Open Play"
    assert game_state["primary_mission"] == drawn_mission
    assert game_state["player_2_primary_mission"] == drawn_mission


def test_open_play_start_draws_a_mission_when_no_preview_was_provided():
    with patch("roster_creator.api.random.choice", return_value=PRIMARY_MISSION_NAMES[0]):
        game_state = start_engine_game(EngineStartGameRequest(
            roster_1={"faction_id": "necrons", "entries": []},
            roster_2={"faction_id": "orks", "entries": []},
            mission_mode="Open Play",
        ))

    assert game_state["primary_mission"] == PRIMARY_MISSION_NAMES[0]


def test_deploy_endpoint_enforces_zone_for_active_player():
    unit = {
        "instance_id": "unit-1",
        "name": "Unit",
        "team": 1,
        "current_wounds": 5,
        "max_wounds": 5,
        "x": 0,
        "y": 0,
        "is_deployed": False,
        "has_moved": True,
    }
    request = EngineDeployUnitRequest(
        turn=1,
        phase="Deployment",
        active_player=1,
        attacker_id=2,
        defender_id=1,
        player_1_units=[unit],
        player_2_units=[],
        deployment_map="Hammer and Anvil",
        unit_id="unit-1",
        x=8,
        y=20,
    )

    deployed_state = deploy_engine_unit(request)
    assert deployed_state["player_1_units"][0]["is_deployed"] is True
    assert deployed_state["player_1_units"][0]["has_moved"] is False
    assert deployed_state["player_1_units"][0]["x"] == 8
    assert deployed_state["attacker_id"] == 2
    assert deployed_state["defender_id"] == 1
    assert deployed_state["player_1_zone"] == {
        "x": 0,
        "y": 0,
        "width": 120,
        "height": 660,
    }

    request.x = 9
    try:
        deploy_engine_unit(request)
    except HTTPException as error:
        assert error.status_code == 422
        assert error.detail == "Unit must be deployed within its deployment zone."
    else:
        raise AssertionError("Expected deployment outside the zone to be rejected.")


def test_reserve_arrival_requires_turn_two_and_nine_inches_from_enemy():
    request = EngineDeployUnitRequest(
        turn=2,
        phase="Movement",
        active_player=1,
        player_1_units=[{
            "instance_id": "reserve-1",
            "name": "Reserve Unit",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "is_in_reserves": True,
            "is_deployed": False,
        }],
        player_2_units=[{
            "instance_id": "enemy-1",
            "name": "Enemy Unit",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 18.9,
            "y": 10,
            "is_deployed": True,
        }],
        unit_id="reserve-1",
        x=10,
        y=10,
    )

    with pytest.raises(HTTPException) as error:
        deploy_engine_unit(request)
    assert error.value.status_code == 422
    assert error.value.detail == "Cannot deploy within 9 inches of an enemy model."

    request.player_2_units[0]["x"] = 19
    deployed_state = deploy_engine_unit(request)
    reserve = deployed_state["player_1_units"][0]
    assert reserve["is_deployed"] is True
    assert reserve["is_in_reserves"] is False
    assert reserve["has_moved"] is True


@pytest.mark.parametrize("move_type", ["pile-in", "consolidation"])
def test_fight_move_is_limited_to_three_inches_and_must_approach_enemy(move_type):
    request = EngineFightMoveRequest(
        turn=1,
        phase="Fight",
        active_player=1,
        fight_active_player=1,
        fight_available_unit_ids=["fighter"],
        fight_pile_in_player=1 if move_type == "pile-in" else None,
        fight_pile_in_unit_ids=["fighter", "enemy"] if move_type == "pile-in" else [],
        player_1_units=[{
            "instance_id": "fighter",
            "name": "Fighter",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 10,
            "y": 10,
            "is_deployed": True,
        }],
        player_2_units=[{
            "instance_id": "enemy",
            "name": "Enemy",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 14,
            "y": 10,
            "is_deployed": True,
        }],
        unit_id="fighter",
        x=11,
        y=10,
        move_type=move_type,
    )

    updated_state = move_engine_fight_unit(request)
    assert updated_state["player_1_units"][0]["x"] == 11
    if move_type == "pile-in":
        assert updated_state["fight_pile_in_player"] == 2
        assert updated_state["fight_available_unit_ids"] == []
    else:
        assert updated_state["fight_available_unit_ids"] == ["fighter"]

    request.x = 14
    with pytest.raises(HTTPException) as error:
        move_engine_fight_unit(request)
    assert error.value.status_code == 422
    assert error.value.detail == "Pile-In and Consolidation moves are limited to 3 inches."

    request.x = 9
    with pytest.raises(HTTPException) as error:
        move_engine_fight_unit(request)
    assert error.value.status_code == 422
    assert error.value.detail == "The move must end closer to an enemy unit."


def test_finishing_deployment_marks_unplaced_units_as_reserves_and_hands_off():
    request = EngineEndTurnRequest(
        turn=1,
        phase="Deployment",
        active_player=2,
        attacker_id=2,
        defender_id=1,
        player_1_units=[{
            "instance_id": "placed-1",
            "name": "Placed Unit",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "is_deployed": True,
        }, {
            "instance_id": "reserve-1",
            "name": "Reserve Unit",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "is_deployed": False,
        }],
        player_2_units=[{
            "instance_id": "placed-2",
            "name": "Placed Unit",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "is_deployed": True,
        }, {
            "instance_id": "reserve-2",
            "name": "Reserve Unit",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "is_deployed": False,
        }],
    )

    next_state = finish_engine_deployment(request)
    assert next_state["phase"] == "Deployment"
    assert next_state["active_player"] == 1
    assert next_state["player_2_units"][1]["is_in_reserves"] is True

    second_finish = EngineEndTurnRequest(**next_state)
    command_state = finish_engine_deployment(second_finish)
    assert command_state["phase"] == "Command"
    assert command_state["active_player"] == 1
    assert command_state["player_1_units"][1]["is_in_reserves"] is True
    assert command_state["player_2_units"][1]["is_in_reserves"] is True
    assert command_state["player_1_cp"] == 1
    assert command_state["player_2_cp"] == 1


def test_reserve_arrival_is_not_available_on_turn_one():
    request = EngineDeployUnitRequest(
        turn=1,
        phase="Movement",
        active_player=1,
        player_1_units=[{
            "instance_id": "reserve-1",
            "name": "Reserve Unit",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "is_in_reserves": True,
            "is_deployed": False,
        }],
        player_2_units=[],
        unit_id="reserve-1",
        x=10,
        y=10,
    )

    with pytest.raises(HTTPException) as error:
        deploy_engine_unit(request)
    assert error.value.status_code == 409
    assert error.value.detail == "Reserves can only arrive from turn 2 onward."


def test_infiltrators_can_deploy_outside_zone_but_not_within_nine_inches_of_enemy_zone():
    request = EngineDeployUnitRequest(
        turn=1,
        phase="Deployment",
        active_player=1,
        player_1_units=[{
            "instance_id": "infiltrators-1",
            "name": "Infiltrators",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "keywords": ["Infiltrators"],
            "is_deployed": False,
        }],
        player_2_units=[],
        deployment_map="Dawn of War",
        unit_id="infiltrators-1",
        x=41,
        y=21,
    )

    deployed_state = deploy_engine_unit(request)
    assert deployed_state["player_1_units"][0]["is_deployed"] is True
    assert deployed_state["player_1_units"][0]["x"] == 41
    assert deployed_state["player_1_units"][0]["y"] == 21

    request.y = 42
    try:
        deploy_engine_unit(request)
    except HTTPException as error:
        assert error.status_code == 422
        assert error.detail == (
            "Infiltrators must be placed more than 9 inches from the enemy deployment zone."
        )
    else:
        raise AssertionError("Expected Infiltrators inside the exclusion zone to be rejected.")


def test_infiltrators_keyword_check_is_case_insensitive():
    assert has_infiltrators_keyword(["INFILTRATORS"]) is True
    assert has_infiltrators_keyword(["Infiltrators"]) is True
    assert has_infiltrators_keyword(['Infiltrators (9")']) is True
    assert has_infiltrators_keyword(["Scouts"]) is False


def test_infiltrator_exclusion_zone_measures_ninety_inches_from_zone_edge():
    enemy_zone = {"x": 0, "y": 540, "width": 900, "height": 120}

    assert is_within_infiltrator_exclusion_zone(450, 539, enemy_zone) is True
    assert is_within_infiltrator_exclusion_zone(450, 449, enemy_zone) is False


def test_move_endpoint_rejects_solid_buildings_and_accepts_open_destinations():
    request = EngineMoveUnitRequest(
        turn=1,
        phase="Movement",
        active_player=1,
        player_1_units=[{
            "instance_id": "unit-1",
            "name": "Unit",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "movement": 6,
            "model_count": 1,
            "x": 14,
            "y": 18,
            "is_deployed": True,
        }],
        player_2_units=[],
        terrain=[{
            "id": "building",
            "x": 20,
            "y": 20,
            "width": 10,
            "depth": 10,
            "blocks_los": True,
            "type": "building",
            "height": 3,
            "breachable": False,
        }],
        unit_id="unit-1",
        x=18,
        y=18,
    )

    try:
        move_engine_unit(request)
    except HTTPException as error:
        assert error.status_code == 422
        assert error.detail == "Cannot move through a solid building."
    else:
        raise AssertionError("Expected movement into a solid building to be rejected.")

    request.x = 12
    moved_state = move_engine_unit(request)
    assert moved_state["player_1_units"][0]["x"] == 12
    assert moved_state["player_1_units"][0]["is_deployed"] is True
    assert moved_state["player_1_units"][0]["has_moved"] is True

    repeated_move = EngineMoveUnitRequest(
        **{
            **request.model_dump(),
            "player_1_units": moved_state["player_1_units"],
            "x": 10,
        }
    )
    with pytest.raises(HTTPException, match="already moved this turn"):
        move_engine_unit(repeated_move)


@pytest.mark.parametrize(
    ("keywords", "should_block"),
    [(["INFANTRY"], False), (["BEASTS"], False), (["VEHICLE"], True), (["MONSTER"], True)],
)
def test_move_endpoint_applies_breachable_terrain_rules(keywords, should_block):
    request = EngineMoveUnitRequest(
        turn=1,
        phase="Movement",
        active_player=1,
        player_1_units=[{
            "instance_id": "unit-1",
            "name": "Unit",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "movement": 30,
            "x": 10,
            "y": 18,
            "keywords": keywords,
            "is_deployed": True,
        }],
        player_2_units=[],
        terrain=[{
            "id": "ruin",
            "x": 20,
            "y": 20,
            "width": 10,
            "depth": 10,
            "blocks_los": True,
            "type": "ruin",
            "height": 3,
            "breachable": True,
        }],
        unit_id="unit-1",
        x=35,
        y=18,
    )

    if should_block:
        with pytest.raises(HTTPException, match="cannot move through breachable terrain"):
            move_engine_unit(request)
    else:
        moved_state = move_engine_unit(request)
        assert moved_state["player_1_units"][0]["x"] == 35


def test_move_endpoint_allows_movement_outside_deployment_zones():
    request = EngineMoveUnitRequest(
        turn=1,
        phase="Movement",
        active_player=1,
        player_1_units=[{
            "instance_id": "unit-1",
            "name": "Warriors",
            "team": 1,
            "current_wounds": 10,
            "max_wounds": 10,
            "movement": 5,
            "x": 10,
            "y": 10,
            "is_deployed": True,
            "has_moved": False,
        }],
        player_2_units=[],
        unit_id="unit-1",
        x=14,
        y=11,
    )

    moved_state = move_engine_unit(request)

    assert moved_state["player_1_units"][0]["x"] == 14
    assert moved_state["player_1_units"][0]["y"] == 11
    assert moved_state["player_1_units"][0]["has_moved"] is True


def test_fall_back_requires_more_than_one_inch_from_every_enemy_and_sets_flag():
    request = EngineMoveUnitRequest(
        turn=1,
        phase="Movement",
        active_player=1,
        player_1_units=[{
            "instance_id": "unit-1",
            "name": "Warriors",
            "team": 1,
            "current_wounds": 10,
            "max_wounds": 10,
            "movement": 5,
            "x": 10,
            "y": 10,
            "is_deployed": True,
            "has_moved": False,
        }],
        player_2_units=[{
            "instance_id": "enemy-1",
            "name": "Enemy",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 13,
            "y": 10,
            "is_deployed": True,
        }],
        unit_id="unit-1",
        x=12,
        y=10,
        fall_back=True,
    )

    with pytest.raises(HTTPException, match="more than 2 inches"):
        move_engine_unit(request)

    # Engagement Range runs base edge to base edge: at x=10 the 1" bases are exactly
    # 2" apart and still engaged, so the unit falls back to x=9 (3" between bases).
    request.x = 9
    moved_state = move_engine_unit(request)

    assert moved_state["player_1_units"][0]["has_fallen_back"] is True
    assert moved_state["player_1_units"][0]["has_advanced"] is False


def test_charge_endpoint_uses_server_distance_and_rejects_targets_over_twelve_inches():
    request = EngineChargeRequest(
        turn=1,
        phase="Charge",
        active_player=1,
        player_1_units=[{
            "instance_id": "charger",
            "name": "Charger",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 0,
            "y": 0,
        }],
        player_2_units=[{
            "instance_id": "target",
            "name": "Target",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 16,  # Distances run base edge to base edge between the closest models.
            "y": 0,
        }],
        attacker_id="charger",
        attacker_name="Charger",
        target_id="target",
        target_name="Target",
        distance=1,
    )

    with pytest.raises(HTTPException, match="more than 12 inches"):
        resolve_engine_charge(request)


def test_invalid_movement_stat_defaults_to_zero():
    unit = SimpleNamespace(
        name="Fortification",
        profile_at=lambda _: {"M": "not a move", "W": "1", "T": "4", "Sv": "3"},
        weapons=[],
        keywords=[],
        faction_keywords=[],
        wargear_options=[],
    )
    fake_dataset = SimpleNamespace(
        units=SimpleNamespace(find=lambda _: unit),
        weapons=SimpleNamespace(find=lambda _: None),
    )

    with patch.object(engine_state.Dataset, "embedded", return_value=fake_dataset):
        game_state = create_game_from_rosters(
            {"entries": [{"instance_id": "fortification-1", "datasheet_id": "fortification", "size": 1}]},
            {"entries": []},
        )

    assert game_state.player_1_units[0].movement == 0.0


def test_line_of_sight_is_blocked_by_blocking_terrain_only(capsys):
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1, x=10, y=30)
    target = BoardUnit("target", "Target", 2, 1, 1, x=70, y=30)
    blocking_terrain = Terrain("ruin", 34, 20, 8, 20, True)
    cover = Terrain("crater", 14, 12, 10, 8, False)

    assert check_line_of_sight(attacker, target, [blocking_terrain]) is False
    assert check_line_of_sight(attacker, target, [cover]) is True
    assert check_line_of_sight(
        attacker,
        BoardUnit("clear-target", "Target", 2, 1, 1, x=70, y=0),
        [blocking_terrain],
    ) is True
    assert "Line of Sight blocked by terrain: ruin (ruin)" in capsys.readouterr().out


def test_dense_terrain_blocks_line_of_sight_even_when_blocks_los_is_false():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1, x=10, y=30)
    target = BoardUnit("target", "Target", 2, 1, 1, x=70, y=30)
    dense = Terrain("dense", 34, 10, 8, 40, False, "dense")

    assert check_line_of_sight(attacker, target, [dense]) is False
    attacker.keywords.append("Ignores Dense")
    assert check_line_of_sight(attacker, target, [dense]) is True


def test_line_of_sight_allows_visibility_through_an_unblocked_target_corner():
    attacker = BoardUnit(
        "attacker", "Attacker", 1, 1, 1, x=10, y=30, base_size=1.0
    )
    target = BoardUnit(
        "target", "Target", 2, 1, 1, x=70, y=30, base_size=1.0
    )
    center_blocker = Terrain("low-wall", 34, 29, 8, 2, True)
    large_base_attacker = BoardUnit(
        "large-attacker", "Large Attacker", 1, 1, 1, x=10, y=30, base_size=4.0
    )
    large_base_target = BoardUnit(
        "large-target", "Large Target", 2, 1, 1, x=70, y=30, base_size=4.0
    )

    assert check_line_of_sight(attacker, target, [center_blocker]) is False
    assert check_line_of_sight(
        large_base_attacker, large_base_target, [center_blocker]
    ) is True


def test_line_of_sight_is_blocked_when_all_target_points_are_obscured():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1, x=10, y=30)
    target = BoardUnit("target", "Target", 2, 1, 1, x=70, y=30)
    full_blocker = Terrain("wide-wall", 34, 10, 8, 40, True)

    assert check_line_of_sight(attacker, target, [full_blocker]) is False


def test_line_of_sight_allows_visibility_through_any_target_corner():
    attacker = BoardUnit(
        "attacker", "Attacker", 1, 1, 1, x=10, y=30, base_size=4.0
    )
    target = BoardUnit(
        "target", "Target", 2, 1, 1, x=70, y=30, base_size=4.0
    )
    blockers = [
        Terrain("top-left-blocker", 39, 19, 2, 4, True),
        Terrain("center-and-bottom-right-blocker", 39, 29, 2, 9, True),
    ]

    assert check_line_of_sight(attacker, target, blockers) is True


def test_line_of_sight_uses_inset_terrain_bounds():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1, x=10, y=30)
    target = BoardUnit("target", "Target", 2, 1, 1, x=70, y=30)
    near_edge_blocker = Terrain("thin-wall", 34, 29.6, 8, 0.4, True)

    assert check_line_of_sight(attacker, target, [near_edge_blocker]) is True


def test_line_of_sight_checks_target_points_to_the_end_of_the_segment():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1, x=10, y=30)
    target = BoardUnit("target", "Target", 2, 1, 1, x=70, y=30)
    target_adjacent_terrain = Terrain("target-cover", 34, 10, 8, 40, True)

    assert check_line_of_sight(attacker, target, [target_adjacent_terrain]) is False


def test_three_dimensional_line_of_sight_intersects_solid_walls_and_floors():
    ground_attacker = BoardUnit(
        "attacker", "Attacker", 1, 1, 1, x=5, y=25, z=0
    )
    elevated_target = BoardUnit(
        "target", "Target", 2, 1, 1, x=75, y=25, z=6
    )
    upper_platform = Terrain(
        "upper-platform",
        10,
        20,
        60,
        10,
        False,
        floors=[{
            "z_height": 3,
            "footprint": {"width": 60, "length": 10},
            "blocks_los": True,
        }],
    )
    open_platform = Terrain(
        "open-platform",
        10,
        20,
        60,
        10,
        False,
        floors=[{
            "z_height": 3,
            "footprint": {"width": 60, "length": 10},
            "blocks_los": False,
        }],
    )

    assert check_line_of_sight(ground_attacker, elevated_target, [upper_platform]) is False
    assert check_line_of_sight(ground_attacker, elevated_target, [open_platform]) is True


def test_elevated_models_can_see_over_low_solid_terrain():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1, x=10, y=30, z=4)
    target = BoardUnit("target", "Target", 2, 1, 1, x=70, y=30, z=4)
    low_wall = Terrain("low-wall", 34, 20, 8, 20, True, height=3)

    assert check_line_of_sight(attacker, target, [low_wall]) is True


def test_line_of_sight_allows_attacker_to_see_over_low_barricades_from_higher_y():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1, x=10, y=40)
    target = BoardUnit("target", "Target", 2, 1, 1, x=70, y=30)
    low_barricade = Terrain("barricade", 34, 20, 8, 20, True, "barricade")
    tall_building = Terrain(
        "building",
        34,
        10,
        8,
        40,
        True,
        "building",
        height=3,
        breachable=False,
    )

    assert check_line_of_sight(attacker, target, [low_barricade]) is True
    assert check_line_of_sight(attacker, target, [tall_building]) is False


def test_solid_buildings_block_movement_but_breachable_terrain_does_not():
    unit = BoardUnit(
        "unit",
        "Unit",
        1,
        5,
        5,
        model_count=1,
        keywords=["INFANTRY"],
    )
    building = Terrain(
        "building",
        20,
        20,
        10,
        10,
        True,
        "building",
        height=3,
        breachable=False,
    )
    ruin = Terrain("ruin", 20, 20, 10, 10, True, "ruin", height=3)

    assert terrain_blocks_movement(unit, 18, 18, [building]) is True
    assert terrain_blocks_movement(unit, 15, 18, [building]) is False
    assert terrain_blocks_movement(unit, 18, 18, [ruin]) is False


def test_infantry_can_move_through_breachable_terrain_path():
    infantry = BoardUnit(
        "unit",
        "Infantry",
        1,
        5,
        5,
        x=10,
        y=18,
        keywords=["INFANTRY"],
    )
    ruin = Terrain("ruin", 20, 20, 10, 10, True, "ruin", height=3)

    assert terrain_blocks_movement(infantry, 35, 18, [ruin]) is False


@pytest.mark.parametrize("keyword", ["VEHICLE", "MONSTER"])
def test_vehicles_and_monsters_cannot_move_through_breachable_terrain(keyword):
    unit = BoardUnit(
        "unit",
        "Armored unit",
        1,
        5,
        5,
        x=10,
        y=18,
        keywords=[keyword],
    )
    ruin = Terrain("ruin", 20, 20, 10, 10, True, "ruin", height=3)

    assert terrain_blocks_movement(unit, 35, 18, [ruin]) is True


def test_non_breachable_non_building_blocks_movement():
    unit = BoardUnit("unit", "Unit", 1, 1, 1)
    impassable_ruin = Terrain(
        "impassable-ruin",
        10,
        10,
        10,
        10,
        True,
        type="ruin",
        breachable=False,
    )

    assert terrain_blocks_movement(unit, 10, 10, [impassable_ruin]) is True


def test_shoot_endpoint_rejects_attacks_blocked_by_terrain():
    request = EngineShootRequest(
        attacker_id="attacker",
        attacker_name="Attacker",
        target_id="target",
        target_name="Target",
        attacker_x=10,
        attacker_y=30,
        target_x=70,
        target_y=30,
        terrain=[{
            "id": "ruin",
            "x": 34,
            "y": 20,
            "width": 8,
            "depth": 20,
            "blocks_los": True,
        }],
        weapon={"name": "Rifle", "range": 100},
    )

    try:
        shoot_engine_attack(request)
    except HTTPException as error:
        assert error.status_code == 422
        assert error.detail == "Line of Sight blocked by terrain."
    else:
        raise AssertionError("Expected blocked Line of Sight to reject the attack.")


def test_shoot_endpoint_rejects_targets_outside_weapon_range():
    request = EngineShootRequest(
        attacker_id="attacker",
        attacker_name="Attacker",
        attacker_x=0,
        attacker_y=0,
        target_id="target",
        target_name="Target",
        target_x=14,  # Distances run base edge to base edge between the closest models.
        target_y=0,
        weapon={"name": "Rifle", "range": 12},
    )

    with pytest.raises(HTTPException, match="out of weapon range"):
        shoot_engine_attack(request)


def test_shoot_endpoint_passes_attacker_model_count_to_shooting(capsys):
    request = EngineShootRequest(
        attacker_id="warriors-9",
        attacker_name="Necron Warriors",
        attacker_model_count=9,
        target_id="target",
        target_name="Target",
        weapon={"name": "Gauss flayer", "attacks": "1", "BS": 3, "S": 4, "D": 1},
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[3] * 9 + [4] * 9 + [1] * 9):
        result = shoot_engine_attack(request)

    assert len(result["hit_rolls"]) == 9
    assert result["hits"] == 9
    assert capsys.readouterr().out.strip().splitlines() == [
        "Attacker Model Count: 9",
        "[Weapon Keywords] Gauss flayer: none",
    ]


def test_shoot_endpoint_rejects_a_second_shot_in_the_same_turn():
    request = EngineShootRequest(
        attacker_id="attacker",
        attacker_name="Attacker",
        attacker_has_shot=False,
        target_id="target",
        target_name="Target",
        weapon={"name": "Rifle", "attacks": 1, "BS": 3, "S": 4, "D": 1},
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 2]):
        result = shoot_engine_attack(request)

    assert result["has_shot"] is True
    request.attacker_has_shot = True
    with pytest.raises(HTTPException, match="already shot this turn"):
        shoot_engine_attack(request)


def test_shoot_endpoint_uses_target_model_wounds_for_spillover():
    request = EngineShootRequest(
        attacker_id="attacker",
        attacker_name="Attacker",
        target_id="target",
        target_name="Three Warriors",
        target_current_wounds=3,
        target_max_wounds=3,
        target_model_count=3,
        target_wounds_per_model=1,
        weapon={"name": "Rifle", "attacks": 2, "BS": 3, "S": 4, "D": 3},
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 4, 4, 4, 1, 1]):
        result = shoot_engine_attack(request)

    assert result["damage_values"] == [3, 3]
    assert result["applied_damage_values"] == [1, 1]
    assert result["damage"] == 2
    assert result["target_current_wounds"] == 1


def test_shoot_endpoint_blocks_attached_character_while_bodyguard_is_alive():
    request = EngineShootRequest(
        attacker_id="attacker",
        attacker_name="Attacker",
        target_id="leader",
        target_name="Attached Character",
        target_is_attached_leader=True,
        target_bodyguard_alive=True,
        weapon={"name": "Rifle", "range": 24, "attacks": 1},
    )

    try:
        shoot_engine_attack(request)
    except HTTPException as error:
        assert error.status_code == 422
        assert error.detail == (
            "Cannot target this Character. They are protected by a nearby unit."
        )
    else:
        raise AssertionError("Expected an attached Character to be protected by its Bodyguard.")


def test_shoot_endpoint_allows_attached_character_when_bodyguard_is_destroyed():
    request = EngineShootRequest(
        attacker_id="attacker",
        attacker_name="Attacker",
        target_id="leader",
        target_name="Attached Character",
        target_is_attached_leader=True,
        target_bodyguard_alive=False,
        weapon={"name": "Rifle", "range": 24, "attacks": 1},
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 2]):
        result = shoot_engine_attack(request)

    assert result["hit_rolls"] == [3]


def test_end_turn_runs_battle_shock_checks_and_returns_updated_unit_flags():
    request = EngineEndTurnRequest(
        turn=1,
        phase="Fight",
        active_player=1,
        player_1_units=[{
            "instance_id": "wounded",
            "name": "Wounded unit",
            "team": 1,
            "current_wounds": 8,
            "max_wounds": 10,
        }],
        player_2_units=[{
            "instance_id": "healthy",
            "name": "Healthy unit",
            "team": 2,
            "current_wounds": 4,
            "max_wounds": 10,
            "model_count": 4,
            "max_models": 10,
        }],
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[2, 3]):
        updated_state = end_engine_turn(request)

    assert updated_state["player_1_units"][0]["is_battle_shocked"] is False
    assert updated_state["player_2_units"][0]["is_battle_shocked"] is True


def test_end_turn_scores_objectives_for_the_player_whose_turn_is_ending():
    request = EngineEndTurnRequest(
        turn=1,
        phase="Fight",
        active_player=2,
        player_1_units=[{
            "instance_id": "p1",
            "name": "Player 1 unit",
            "team": 1,
            "current_wounds": 10,
            "max_wounds": 10,
            "model_count": 1,
            "x": 41,
            "y": 29,
            "is_deployed": True,
        }],
        player_2_units=[{
            "instance_id": "p2",
            "name": "Player 2 unit",
            "team": 2,
            "current_wounds": 10,
            "max_wounds": 10,
            "model_count": 5,
            "x": 41,
            "y": 2,
            "is_deployed": True,
        }],
        objectives=get_objectives_for_map("Dawn of War"),
    )

    updated_state = end_engine_turn(request)

    assert updated_state["player_1_vp"] == 0
    assert updated_state["player_2_vp"] == 5
    assert [objective["controlled_by"] for objective in updated_state["objectives"]] == [2, 0, 1, 0, 0]


def test_end_turn_grants_cp_to_both_players_and_advances_round_after_player_two():
    player_two_turn = end_engine_turn(EngineEndTurnRequest(
        turn=1,
        phase="Fight",
        active_player=1,
        player_1_units=[],
        player_2_units=[],
        player_1_cp=1,
        player_2_cp=0,
    ))

    assert player_two_turn["active_player"] == 2
    assert player_two_turn["phase"] == "Command"
    assert player_two_turn["turn"] == 1
    assert player_two_turn["player_1_cp"] == 2
    assert player_two_turn["player_2_cp"] == 1

    player_one_turn = end_engine_turn(EngineEndTurnRequest(
        turn=player_two_turn["turn"],
        phase=player_two_turn["phase"],
        active_player=player_two_turn["active_player"],
        player_1_units=[],
        player_2_units=[],
        player_1_cp=player_two_turn["player_1_cp"],
        player_2_cp=player_two_turn["player_2_cp"],
    ))

    assert player_one_turn["active_player"] == 1
    assert player_one_turn["phase"] == "Command"
    assert player_one_turn["turn"] == 2
    assert player_one_turn["player_1_cp"] == 3
    assert player_one_turn["player_2_cp"] == 2


def test_end_of_player_two_turn_resets_move_flags_for_both_players():
    updated_state = end_engine_turn(EngineEndTurnRequest(
        turn=1,
        phase="Fight",
        active_player=2,
        player_1_units=[{
            "instance_id": "p1",
            "name": "Player 1 unit",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "has_moved": True,
            "has_advanced": True,
            "has_fallen_back": True,
            "cannot_charge_this_turn": True,
            "remained_stationary": True,
        }],
        player_2_units=[{
            "instance_id": "p2",
            "name": "Player 2 unit",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "has_moved": True,
            "has_advanced": True,
            "has_fallen_back": True,
            "cannot_charge_this_turn": True,
            "remained_stationary": True,
        }],
    ))

    assert updated_state["turn"] == 2
    assert updated_state["player_1_units"][0]["has_moved"] is False
    assert updated_state["player_2_units"][0]["has_moved"] is False
    for units_key in ("player_1_units", "player_2_units"):
        assert updated_state[units_key][0]["has_advanced"] is False
        assert updated_state[units_key][0]["has_fallen_back"] is False
        assert updated_state[units_key][0]["cannot_charge_this_turn"] is False
        assert updated_state[units_key][0]["remained_stationary"] is False


def test_end_turn_gives_each_player_five_turns_and_resets_incoming_flags():
    active_players: list[int] = []
    state = {
        "turn": 1,
        "phase": "Fight",
        "active_player": 1,
        "player_1_units": [{
            "instance_id": "p1",
            "name": "Player 1 unit",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "has_charged": True,
            "is_battle_shocked": True,
        }],
        "player_2_units": [{
            "instance_id": "p2",
            "name": "Player 2 unit",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "has_charged": True,
            "is_battle_shocked": True,
        }],
        "waaagh_active": True,
        "active_doctrine": "Assault",
    }

    for _ in range(10):
        active_players.append(state["active_player"])
        state = end_engine_turn(EngineEndTurnRequest(**state))

    assert active_players == [1, 2] * 5
    assert state["turn"] == 6
    assert state["active_player"] == 1
    assert state["waaagh_active"] is False
    assert state["active_doctrine"] is None
    assert state["reanimation_used"] is False
    assert state["player_1_units"][0]["has_charged"] is False
    assert state["player_1_units"][0]["is_battle_shocked"] is False


def test_overwatch_mortal_wounds_apply_aggregate_damage_once():
    request = EngineMovementOverwatchRequest(
        turn=1,
        phase="Overwatch",
        active_player=1,
        player_2_cp=1,
        player_1_units=[{
            "instance_id": "charger",
            "name": "Charger",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 10,
            "y": 10,
            "is_deployed": True,
            "has_moved": True,
        }],
        player_2_units=[{
            "instance_id": "defender",
            "name": "Defender",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 18,
            "y": 10,
            "is_deployed": True,
            "weapons": [{
                "name": "Mortal Rifle",
                "range": 24,
                "mortal_wounds": 2,
            }],
        }],
        decision="yes",
        shooter_id="defender",
        target_id="charger",
    )

    with patch("roster_creator.api.calculate_shooting_volley", return_value={"damage": 2}):
        result = resolve_engine_movement_overwatch(request)

    assert result["overwatch_result"]["damage"] == 2
    assert result["game_state"]["player_1_units"][0]["current_wounds"] == 3
    assert result["game_state"]["phase"] == "Shooting"


def test_trigger_reanimation_heals_damaged_necrons_on_both_teams_and_caps_at_max():
    player_one_necrons = BoardUnit(
        "necron-1", "Necron Warriors", 1, 8, 10, keywords=["Necron Warriors"]
    )
    player_two_necrons = BoardUnit(
        "necron-2", "Immortals", 2, 9, 10, keywords=["Necrons"]
    )
    other_unit = BoardUnit(
        "marine-1", "Intercessors", 2, 5, 10, keywords=["Imperium"]
    )
    full_health_necrons = BoardUnit(
        "necron-3", "Overlord", 1, 10, 10, keywords=["Reanimation Protocols"]
    )
    game_state = GameState(
        player_1_units=[player_one_necrons, full_health_necrons],
        player_2_units=[player_two_necrons, other_unit],
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 2]):
        results = game_state.trigger_reanimation()

    assert results == [
        {"unit_id": "necron-1", "unit_name": "Necron Warriors", "healed": 2, "new_wounds": 10},
        {"unit_id": "necron-2", "unit_name": "Immortals", "healed": 1, "new_wounds": 10},
    ]
    assert other_unit.current_wounds == 5
    assert full_health_necrons.current_wounds == 10


def test_reanimation_does_not_revive_a_destroyed_unit():
    destroyed_necrons = BoardUnit(
        "destroyed-necron",
        "Necron Warriors",
        1,
        0,
        10,
        model_count=0,
        keywords=["Necrons"],
    )
    game_state = GameState(player_1_units=[destroyed_necrons])

    assert game_state.trigger_reanimation() == []
    assert destroyed_necrons.current_wounds == 0


def test_reanimation_endpoint_is_command_phase_only_and_cannot_repeat():
    request = EngineReanimationRequest(
        turn=1,
        phase="Movement",
        active_player=1,
        player_1_units=[],
        player_2_units=[],
    )
    with pytest.raises(HTTPException, match="Command phase"):
        trigger_engine_reanimation(request)

    request.phase = "Command"
    result = trigger_engine_reanimation(request)
    assert result["game_state"]["reanimation_used"] is True

    request.reanimation_used = True
    with pytest.raises(HTTPException, match="already been triggered"):
        trigger_engine_reanimation(request)


def test_roster_bridge_includes_faction_keywords_for_necron_characters():
    game_state = create_game_from_rosters(
        {"entries": [{"instance_id": "overlord-1", "datasheet_id": "overlord", "size": 1}]},
        {"entries": []},
    )

    assert "Necrons" in game_state.player_1_units[0].keywords


def test_resolve_charge_succeeds_when_2d6_reaches_two_inches_of_target():
    attacker = BoardUnit("attacker", "Assault Squad", 1, 5, 5)
    target = BoardUnit("target", "Enemy", 2, 5, 5)

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 3]):
        result = resolve_charge(attacker, target, 9.0)

    assert result == {"success": True, "rolls": [4, 3], "total": 7}


def test_fight_engagement_range_is_two_inches():
    fighter = BoardUnit("fighter", "Fighter", 1, 1, 1, x=10, y=10, is_deployed=True)
    enemy = BoardUnit("enemy", "Enemy", 2, 1, 1, x=12, y=10, is_deployed=True)
    game_state = GameState(
        phase="Fight",
        player_1_units=[fighter],
        player_2_units=[enemy],
    )

    refresh_fight_activations(game_state, preferred_player=1)

    assert fighter.is_in_melee and enemy.is_in_melee
    assert game_state.fight_available_unit_ids == ["fighter", "enemy"]


def test_resolve_charge_fails_when_2d6_is_less_than_distance():
    attacker = BoardUnit("attacker", "Assault Squad", 1, 5, 5)
    target = BoardUnit("target", "Enemy", 2, 5, 5)

    with patch("roster_creator.engine.state.random.randint", side_effect=[2, 3]):
        result = resolve_charge(attacker, target, 8.0)

    assert result == {"success": False, "rolls": [2, 3], "total": 5}


def test_overwatch_rolls_hits_only_on_unmodified_sixes():
    defender = BoardUnit("defender", "Defender", 2, 5, 5, model_count=1)
    charging_unit = BoardUnit("charger", "Charger", 1, 5, 5, toughness=4, save=3)

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[2, 6, 5, 6, 1],
    ):
        result = calculate_shooting(
            defender,
            charging_unit,
            {"name": "Rifle", "range": 24, "attacks": 3, "BS": 2, "S": 4, "D": 1},
            overwatch=True,
        )

    assert result["hit_rolls"] == [2, 6, 5]
    assert result["hit_results"] == [False, True, False]
    assert result["hits"] == 1
    assert result["damage"] == 1


def test_charge_does_not_offer_overwatch():
    request = EngineChargeRequest(
        turn=1,
        phase="Charge",
        active_player=1,
        player_1_cp=1,
        player_2_cp=1,
        player_1_units=[{
            "instance_id": "charger",
            "name": "Charger",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "toughness": 4,
            "save": 3,
            "x": 10,
            "y": 10,
            "is_deployed": True,
            "model_count": 1,
            "wounds_per_model": 1,
        }],
        player_2_units=[{
            "instance_id": "defender",
            "name": "Defender",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "toughness": 4,
            "save": 3,
            "x": 18,
            "y": 10,
            "is_deployed": True,
            "weapons": [{
                "name": "Rifle",
                "range": 24,
                "attacks": 1,
                "BS": 2,
                "S": 4,
                "D": 1,
            }],
            "model_count": 1,
            "wounds_per_model": 1,
        }],
        attacker_id="charger",
        attacker_name="Charger",
        target_id="defender",
        target_name="Defender",
        distance=8,
    )

    request.player_1_units[0]["cannot_charge_this_turn"] = True
    with pytest.raises(HTTPException, match="cannot declare a charge this turn after disembarking"):
        resolve_engine_charge(request)
    request.player_1_units[0]["cannot_charge_this_turn"] = False

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[6, 6],
    ):
        result = resolve_engine_charge(request)

    assert result["overwatch_prompt"] is False
    assert result["overwatch_result"] is None
    assert result["game_state"]["player_2_cp"] == 1
    assert result["charge_result"]["success"] is True


def test_charge_endpoint_rejects_requests_outside_charge_phase():
    request = EngineChargeRequest(
        turn=1,
        phase="Movement",
        active_player=1,
        player_1_units=[],
        player_2_units=[],
        attacker_id="charger",
        attacker_name="Charger",
        target_id="defender",
        target_name="Defender",
        distance=6,
    )

    with pytest.raises(HTTPException, match="only be resolved during the Charge phase"):
        resolve_engine_charge(request)


def test_successful_charge_prompts_and_resolves_heroic_intervention():
    request = EngineChargeRequest(
        turn=1,
        phase="Charge",
        active_player=1,
        player_2_cp=1,
        player_1_units=[{
            "instance_id": "charger",
            "name": "Charger",
            "team": 1,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 10,
            "y": 10,
            "is_deployed": True,
        }],
        player_2_units=[{
            "instance_id": "charged",
            "name": "Charged Unit",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 15,
            "y": 10,
            "is_deployed": True,
        }, {
            "instance_id": "character",
            "name": "Defending Character",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 18,
            "y": 12,
            "keywords": ["Character"],
            "is_deployed": True,
        }],
        attacker_id="charger",
        attacker_name="Charger",
        target_id="charged",
        target_name="Charged Unit",
        distance=5,
    )
    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[6, 6],
    ):
        charge_result = resolve_engine_charge(request)

    assert charge_result["charge_result"]["success"] is True
    assert charge_result["heroic_intervention_candidates"] == [{
        "instance_id": "character",
        "name": "Defending Character",
    }]
    no_cp_request = request.model_copy(update={"player_2_cp": 0})
    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[6, 6],
    ):
        no_cp_charge_result = resolve_engine_charge(no_cp_request)
    assert no_cp_charge_result["heroic_intervention_candidates"] == []

    heroic_request = EngineHeroicInterventionRequest(
        **charge_result["game_state"],
        charged_unit_id="charged",
        charging_unit_id="charger",
        character_id="character",
    )
    heroic_state = resolve_engine_heroic_intervention(heroic_request)
    character = heroic_state["player_2_units"][1]

    assert heroic_state["player_2_cp"] == 0
    assert character["has_charged"] is True
    assert character["is_in_melee"] is True
    assert character["x"] == pytest.approx(15)
    assert character["y"] == pytest.approx(10)
    assert math.hypot(
        character["x"] - heroic_state["player_1_units"][0]["x"],
        character["y"] - heroic_state["player_1_units"][0]["y"],
    ) == pytest.approx(2)


def test_heroic_intervention_distance_is_measured_from_the_charging_unit():
    charged_unit = BoardUnit(
        "charged",
        "Charged Unit",
        2,
        5,
        5,
        x=15,
        y=10,
        is_deployed=True,
    )
    charging_unit = BoardUnit(
        "charger",
        "Charging Unit",
        1,
        5,
        5,
        x=16,
        y=10,
        is_deployed=True,
    )
    character = BoardUnit(
        "character",
        "Defending Character",
        2,
        5,
        5,
        # Bases are measured edge to edge: 6" from the charged unit, 7" from the charger.
        x=8,
        y=10,
        is_deployed=True,
        keywords=["CHARACTER"],
    )
    game_state = GameState(
        player_2_cp=1,
        player_1_units=[charging_unit],
        player_2_units=[charged_unit, character],
    )

    assert get_heroic_intervention_candidates(
        game_state,
        charged_unit,
        charging_unit,
    ) == []


def test_grenade_stratagem_rolls_six_dice_and_each_four_plus_causes_one_mortal_wound():
    request = EngineGrenadeRequest(
        turn=1,
        phase="Shooting",
        active_player=1,
        player_1_cp=1,
        player_1_units=[{
            "instance_id": "grenadier",
            "name": "Grenadier",
            "team": 1,
            "current_wounds": 3,
            "max_wounds": 3,
            "x": 10,
            "y": 10,
            "is_deployed": True,
        }],
        player_2_units=[{
            "instance_id": "target",
            "name": "Target Unit",
            "team": 2,
            "current_wounds": 3,
            "max_wounds": 3,
            "model_count": 3,
            "wounds_per_model": 1,
            "feel_no_pain": 5,
            "x": 18,
            "y": 10,
            "is_deployed": True,
        }],
        attacker_id="grenadier",
        target_id="target",
    )

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[4, 3, 5, 2, 6, 1, 5, 2, 6],
    ) as roll_die:
        result = resolve_engine_grenade(request)

    assert result["grenade_result"]["rolls"] == [4, 3, 5, 2, 6, 1]
    assert result["grenade_result"]["mortal_wounds"] == 3
    assert result["grenade_result"]["fnp_rolls"] == [5, 2, 6]
    assert result["grenade_result"]["fnp_results"] == [True, False, True]
    assert result["grenade_result"]["damage"] == 1
    assert result["game_state"]["player_1_cp"] == 0
    assert result["game_state"]["player_2_units"][0]["current_wounds"] == 2
    assert roll_die.call_count == 9


def test_grenade_stratagem_cannot_target_a_unit_in_engagement_range():
    request = EngineGrenadeRequest(
        turn=1,
        phase="Shooting",
        active_player=1,
        player_1_cp=1,
        player_1_units=[{
            "instance_id": "grenadier",
            "name": "Grenadier",
            "team": 1,
            "current_wounds": 1,
            "max_wounds": 1,
            "x": 10,
            "y": 10,
            "is_deployed": True,
        }],
        player_2_units=[{
            "instance_id": "target",
            "name": "Target Unit",
            "team": 2,
            "current_wounds": 1,
            "max_wounds": 1,
            "x": 12,
            "y": 10,
            "is_deployed": True,
        }],
        attacker_id="grenadier",
        target_id="target",
    )

    with patch("roster_creator.engine.state.random.randint") as roll_die:
        with pytest.raises(HTTPException, match="within Engagement Range"):
            resolve_engine_grenade(request)

    roll_die.assert_not_called()


def test_grenade_stratagem_rejects_targets_outside_eight_inches_without_rolling():
    request = EngineGrenadeRequest(
        turn=1,
        phase="Shooting",
        active_player=1,
        player_1_cp=1,
        player_1_units=[{
            "instance_id": "grenadier",
            "name": "Grenadier",
            "team": 1,
            "current_wounds": 3,
            "max_wounds": 3,
            "x": 10,
            "y": 10,
            "is_deployed": True,
        }],
        player_2_units=[{
            "instance_id": "target",
            "name": "Target Unit",
            "team": 2,
            "current_wounds": 3,
            "max_wounds": 3,
            "model_count": 3,
            "x": 22,  # Distances run base edge to base edge between the closest models.
            "y": 10,
            "is_deployed": True,
        }],
        attacker_id="grenadier",
        target_id="target",
    )

    with patch("roster_creator.engine.state.random.randint") as roll_die:
        with pytest.raises(HTTPException, match="outside Grenade range"):
            resolve_engine_grenade(request)

    roll_die.assert_not_called()


def test_grenade_stratagem_requires_command_points():
    request = EngineGrenadeRequest(
        turn=1,
        phase="Shooting",
        active_player=1,
        player_1_units=[{
            "instance_id": "grenadier",
            "name": "Grenadier",
            "team": 1,
            "current_wounds": 3,
            "max_wounds": 3,
            "x": 10,
            "y": 10,
            "is_deployed": True,
        }],
        player_2_units=[{
            "instance_id": "target",
            "name": "Target Unit",
            "team": 2,
            "current_wounds": 3,
            "max_wounds": 3,
            "model_count": 3,
            "x": 18,
            "y": 10,
            "is_deployed": True,
        }],
        attacker_id="grenadier",
        target_id="target",
    )

    with patch("roster_creator.engine.state.random.randint") as roll_die:
        with pytest.raises(HTTPException, match="no CP for Grenades"):
            resolve_engine_grenade(request)

    roll_die.assert_not_called()


def test_end_turn_rejects_fight_phase_with_pending_activations():
    request = EngineEndTurnRequest(
        turn=1,
        phase="Fight",
        active_player=1,
        fight_available_unit_ids=["eligible-unit"],
        player_1_units=[],
        player_2_units=[],
    )

    with pytest.raises(HTTPException, match="Complete all eligible Fight activations"):
        end_engine_turn(request)


def test_fight_phase_prioritizes_charged_units_and_alternates_eligible_players():
    request = EngineEndTurnRequest(
        turn=1,
        phase="Charge",
        active_player=1,
        player_1_units=[
            {
                "instance_id": "p1-charged",
                "name": "Charged unit",
                "team": 1,
                "current_wounds": 5,
                "max_wounds": 5,
                "x": 10,
                "y": 10,
                "is_deployed": True,
                "has_charged": True,
            },
            {
                "instance_id": "p1-other",
                "name": "Other unit",
                "team": 1,
                "current_wounds": 5,
                "max_wounds": 5,
                "x": 12,
                "y": 10,
                "is_deployed": True,
            },
        ],
        player_2_units=[{
            "instance_id": "p2-unit",
            "name": "Opponent unit",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 11,
            "y": 10,
            "is_deployed": True,
        }],
    )

    state = start_engine_fight(request)
    assert state["fight_active_player"] == 1
    assert state["fight_available_unit_ids"] == []
    assert state["fight_pile_in_player"] == 1
    with pytest.raises(ValueError, match="Complete both players"):
        complete_fight_activation(GameState(**{
            **state,
            "player_1_units": [BoardUnit(**unit) for unit in state["player_1_units"]],
            "player_2_units": [BoardUnit(**unit) for unit in state["player_2_units"]],
            "terrain": [],
        }), "p1-charged")

    p1_finished = skip_engine_fight_pile_in(EngineFightPileInRequest(**state, finish_player=True))
    assert p1_finished["fight_pile_in_player"] == 2
    state = skip_engine_fight_pile_in(EngineFightPileInRequest(**p1_finished, finish_player=True))
    assert state["fight_pile_in_player"] is None
    assert state["fight_active_player"] == 1
    assert state["fight_available_unit_ids"] == ["p1-charged"]

    state = activate_engine_fight_unit(EngineFightActivationRequest(
        **state,
        unit_id="p1-charged",
    ))
    assert state["fight_active_player"] == 2
    assert set(state["fight_available_unit_ids"]) == {"p1-other", "p2-unit"}

    state = activate_engine_fight_unit(EngineFightActivationRequest(
        **state,
        unit_id="p2-unit",
    ))
    assert state["fight_active_player"] == 1
    assert state["fight_available_unit_ids"] == ["p1-other"]
    with pytest.raises(HTTPException, match="Unit is not eligible to fight right now"):
        activate_engine_fight_unit(EngineFightActivationRequest(
            **state,
            unit_id="p1-charged",
        ))


def test_calculate_shooting_allows_more_than_one_hundred_attacks():
    attacker = BoardUnit("attacker", "Large Squad", 1, 10, 10, model_count=30)
    target = BoardUnit("target", "Target", 2, 10, 10, toughness=4)

    with patch("roster_creator.engine.state.random.randint", return_value=6):
        result = calculate_shooting(
            attacker,
            target,
            {"name": "Mass rifle", "attacks": 4, "BS": 3, "S": 4, "D": 1},
        )

    assert len(result["hit_rolls"]) == 120


def test_cover_penalizes_ballistic_skill_instead_of_improving_armor_save():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1, x=0, y=0)
    target = BoardUnit(
        "target",
        "Target",
        2,
        1,
        1,
        x=10,
        y=10,
        save=5,
        invulnerable_save=4,
    )
    cover = Terrain("crater", 13, 13, 4, 4, False, "crater")

    with patch("roster_creator.engine.state.random.randint", return_value=3):
        result = calculate_shooting(
            attacker,
            target,
            {"name": "Rifle", "range": 24, "attacks": 1, "BS": 3, "S": 8, "D": 1},
            terrain_list=[cover],
        )

    assert result["hit_target"] == 4
    assert result["save_target"] == 4
    assert "Benefit of Cover: -1 Ballistic Skill" in result["modifiers"]
    assert "Benefit of Cover: +1 Armor Save" not in result["modifiers"]
    assert result["damage"] == 0


def test_blast_adds_attacks_for_each_five_target_models():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit("target", "Target", 2, 10, 10, model_count=10)

    with patch("roster_creator.engine.state.random.randint", return_value=6):
        result = calculate_shooting(
            attacker,
            target,
            {
                "name": "Blast Cannon",
                "range": 24,
                "attacks": 1,
                "BS": 3,
                "S": 4,
                "D": 1,
                "keywords": ["Blast"],
            },
        )

    assert len(result["hit_rolls"]) == 3


def test_calculate_shooting_returns_rolls_and_damage_from_weapon_stats():
    attacker = BoardUnit("attacker", "Necron Warriors", 1, 10, 10)
    target = BoardUnit(
        "target",
        "Intercessor Squad",
        2,
        10,
        10,
        toughness=5,
        wounds_per_model=10,
    )

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[4, 3, 6, 5, 4, 2],
    ):
        result = calculate_shooting(
            attacker,
            target,
            {"name": "Gauss flayer", "attacks": 3, "BS": 4, "S": 4, "D": 2},
        )

    assert result == {
        "attack_rolls": [],
        "hit_rolls": [4, 3, 6],
        "hit_results": [True, False, True],
        "hits": 2,
        "additional_hits": 0,
        "hit_target": 4,
        "modifiers": [],
        "wound_rolls": [5, 4],
        "wound_results": [True, False],
        "wounds": 1,
        "lethal_wounds": 0,
        "devastating_wounds": 0,
        "wound_target": 5,
        "save_rolls": [2],
        "save_results": [False],
        "save_target": 3,
        "failed_saves": 1,
        "damage_per_wound": 2,
        "damage_characteristic": "2",
        "damage_rolls": [None],
        "damage_values": [2],
        "applied_damage_values": [2],
        "damage": 2,
        "mortal_damage": 0,
        "target_current_wounds": 8,
        "mortal_wounds": 0,
        "mortal_wound_dice": [],
        "mortal_damage_values": [],
        "mortal_fnp_rolls": [],
        "critical_wound_on": 6,
        "fnp_rolls": [],
        "fnp_results": [],
        "fnp_target": None,
        "weapon_keywords": [],
        "log": "Necron Warriors caused 1 unsaved wound (2 damage) to Intercessor Squad.",
    }


def test_lethal_hits_turns_critical_hits_into_automatic_wounds():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit("target", "Target", 2, 1, 1, toughness=4, save=3)

    with patch("roster_creator.engine.state.random.randint", side_effect=[6, 2]):
        result = calculate_shooting(
            attacker,
            target,
            {
                "name": "Lethal Rifle",
                "range": 24,
                "attacks": 1,
                "BS": 4,
                "S": 4,
                "D": 1,
                "keywords": ["Lethal Hits"],
            },
        )

    assert result["hit_rolls"] == [6]
    assert result["lethal_wounds"] == 1
    assert result["wound_rolls"] == []
    assert result["wounds"] == 1
    assert result["damage"] == 1
    assert "Lethal Hits: Critical Hits automatically wound" in result["modifiers"]


def test_sustained_hits_adds_hits_on_critical_hit_rolls():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit("target", "Target", 2, 1, 1, toughness=4, save=3)

    with patch("roster_creator.engine.state.random.randint", side_effect=[6, 4, 5, 1, 6]):
        result = calculate_shooting(
            attacker,
            target,
            {
                "name": "Sustained Rifle",
                "range": 24,
                "attacks": 1,
                "BS": 4,
                "S": 4,
                "D": 1,
                "keywords": ["Sustained Hits 1"],
            },
        )

    assert result["hits"] == 2
    assert result["additional_hits"] == 1
    assert result["wound_rolls"] == [4, 5]
    assert result["wounds"] == 2
    assert result["damage"] == 1


def test_rapid_fire_adds_attacks_at_half_range():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1, x=0, y=0)
    target = BoardUnit(
        "target",
        "Target",
        2,
        2,
        2,
        toughness=4,
        save=3,
        x=12,
        y=0,
        model_count=2,
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 4, 4, 4, 1, 1]):
        result = calculate_shooting(
            attacker,
            target,
            {
                "name": "Rapid Fire Rifle",
                "range": 24,
                "attacks": 1,
                "BS": 4,
                "S": 4,
                "D": 1,
                "keywords": ["Rapid Fire 1"],
            },
        )

    assert result["hit_rolls"] == [4, 4]
    assert result["hits"] == 2
    assert result["damage"] == 2
    assert "Rapid Fire 1: +1 attack(s) at half range" in result["modifiers"]


def test_twin_linked_rerolls_failed_wound_rolls():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit("target", "Target", 2, 1, 1, toughness=4, save=3)

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[4, 1, 5, 1],
    ) as roll_die:
        result = calculate_shooting(
            attacker,
            target,
            {
                "name": "Twin-linked Rifle",
                "range": 24,
                "attacks": 1,
                "BS": 4,
                "S": 4,
                "D": 1,
                "keywords": ["Twin-linked"],
            },
        )

    assert result["wound_rolls"] == [5]
    assert result["wound_results"] == [True]
    assert result["wounds"] == 1
    assert result["damage"] == 1
    assert roll_die.call_count == 4
    assert "Twin-linked: Re-roll failed Wound rolls" in result["modifiers"]


def test_devastating_wounds_bypass_saves_and_apply_damage_as_mortal_wounds():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit(
        "target",
        "Target",
        2,
        5,
        5,
        toughness=4,
        save=2,
        invulnerable_save=4,
        feel_no_pain=5,
    )

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[4, 6, 5, 3],
    ) as roll_die:
        result = calculate_shooting(
            attacker,
            target,
            {
                "name": "Devastating Rifle",
                "range": 24,
                "attacks": 1,
                "BS": 4,
                "S": 4,
                "D": 2,
                "keywords": ["Devastating Wounds"],
            },
        )

    assert result["wound_rolls"] == [6]
    assert result["devastating_wounds"] == 1
    assert result["wounds"] == 1
    assert result["save_rolls"] == []
    assert result["failed_saves"] == 0
    assert result["mortal_wounds"] == 2
    assert result["mortal_damage"] == 1
    assert result["fnp_rolls"] == [5, 3]
    assert result["fnp_results"] == [True, False]
    assert result["damage"] == 1
    assert result["target_current_wounds"] == 4
    assert roll_die.call_count == 4


def test_twin_linked_and_devastating_wounds_are_applied_in_melee():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit("target", "Target", 2, 5, 5, toughness=4, save=2)

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[4, 1, 6, 1],
    ) as roll_die:
        result = resolve_melee(
            attacker,
            target,
            {
                "name": "Twin-linked Devastating Blade",
                "attacks": 1,
                "WS": 4,
                "S": 4,
                "D": 1,
                "keywords": ["Twin-linked", "Devastating Wounds"],
            },
        )

    assert result["hit_rolls"] == [4]
    assert result["wound_rolls"] == [6]
    assert result["devastating_wounds"] == 1
    assert result["save_rolls"] == []
    assert result["mortal_wounds"] == 1
    assert result["mortal_damage"] == 1
    assert result["damage"] == 1
    assert roll_die.call_count == 3


def test_game_units_preserve_weapon_keywords_from_dataset_profiles():
    game_state = create_game_from_rosters(
        {
            "faction_id": "necrons",
            "entries": [{
                "instance_id": "warriors",
                "datasheet_id": "necron-warriors",
                "size": 1,
            }],
        },
        {"faction_id": "orks", "entries": []},
    )

    gauss_flayer = next(
        weapon for weapon in game_state.player_1_units[0].weapons
        if weapon["name"] == "Gauss flayer"
    )
    assert "Lethal Hits" in gauss_flayer["keywords"]
    assert "Rapid Fire 1" in gauss_flayer["keywords"]


def test_warboss_leader_applies_plus_one_to_hit_in_shooting_and_melee():
    attacker = BoardUnit("boyz", "Boyz", 1, 10, 10)
    target = BoardUnit("target", "Target", 2, 1, 1, toughness=4, save=3)
    warboss = BoardUnit(
        "warboss",
        "Warboss",
        1,
        1,
        1,
        keywords=["Orks", "Character"],
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 1]):
        shooting_result = calculate_shooting(
            attacker,
            target,
            {"name": "Slugga", "range": 12, "attacks": 1, "BS": 4, "S": 4, "D": 1},
            attached_leader=warboss,
        )

    assert shooting_result["hit_target"] == 3
    assert shooting_result["hit_results"] == [True]
    assert shooting_result["modifiers"] == ["+1 to Hit (Warboss attached)"]

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 1]):
        melee_result = resolve_melee(
            attacker,
            target,
            {"name": "Choppa", "attacks": 1, "WS": 4, "S": 4, "D": 1},
            attached_leader=warboss,
        )

    assert melee_result["hit_target"] == 3
    assert melee_result["hit_results"] == [True]
    assert melee_result["modifiers"] == ["+1 to Hit (Warboss attached)"]


def test_overlord_leader_adds_one_to_wound_in_shooting_and_melee():
    attacker = BoardUnit("warriors", "Necron Warriors", 1, 10, 10)
    target = BoardUnit(
        "target",
        "Target",
        2,
        5,
        5,
        toughness=4,
        save=7,
        wounds_per_model=5,
    )
    overlord = BoardUnit(
        "overlord",
        "Overlord",
        1,
        5,
        5,
        keywords=["Necrons", "Character"],
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 3, 1]):
        shooting_result = calculate_shooting(
            attacker,
            target,
            {"name": "Gauss Flayer", "range": 24, "attacks": 1, "BS": 4, "S": 4, "D": 1},
            attached_leader=overlord,
        )

    assert shooting_result["wound_target"] == 3
    assert shooting_result["wound_results"] == [True]
    assert shooting_result["modifiers"] == ["+1 to Wound (Overlord attached)"]

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 3, 1]):
        melee_result = resolve_melee(
            attacker,
            target,
            {"name": "Staff", "attacks": 1, "WS": 4, "S": 4, "D": 1},
            attached_leader=overlord,
        )

    assert melee_result["wound_target"] == 3
    assert melee_result["wound_results"] == [True]
    assert melee_result["modifiers"] == ["+1 to Wound (Overlord attached)"]


def test_game_state_finds_attached_leader_for_bodyguard_unit():
    bodyguard = BoardUnit(
        "warriors",
        "Necron Warriors",
        1,
        10,
        10,
        is_attached_bodyguard=True,
    )
    overlord = BoardUnit(
        "overlord",
        "Overlord",
        1,
        5,
        5,
        attached_to="warriors",
        is_attached_leader=True,
    )
    game_state = GameState(player_1_units=[bodyguard, overlord])

    assert game_state.get_attached_leader("warriors") is overlord


def test_honour_vehement_adds_attack_to_melee_calculation():
    attacker = BoardUnit(
        "captain",
        "Captain",
        1,
        5,
        5,
        enhancement="The Honour Vehement",
        attacks_bonus=1,
        enhancement_modifiers=["+1 Attack (The Honour Vehement)"],
    )
    target = BoardUnit(
        "target",
        "Target",
        2,
        5,
        5,
        toughness=4,
        save=7,
        wounds_per_model=5,
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 4, 4, 4, 1, 1]):
        result = resolve_melee(
            attacker,
            target,
            {"name": "Power Weapon", "attacks": 1, "WS": 4, "S": 4, "D": 1},
        )

    assert result["hit_rolls"] == [4, 4]
    assert result["hits"] == 2
    assert result["damage"] == 2
    assert "+1 Attack (The Honour Vehement)" in result["modifiers"]


def test_warboss_modifier_is_returned_by_shoot_endpoint():
    request = EngineShootRequest(
        attacker_id="boyz",
        attacker_name="Boyz",
        attacker_model_count=1,
        attacker_leader_name="Warboss",
        attacker_leader_keywords=["Orks", "Character"],
        target_id="target",
        target_name="Target",
        target_toughness=4,
        target_save=3,
        weapon={"name": "Slugga", "range": 12, "attacks": 1, "BS": 4, "S": 4, "D": 1},
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 1]):
        result = shoot_engine_attack(request)

    assert result["hit_target"] == 3
    assert result["hit_results"] == [True]
    assert result["modifiers"] == ["+1 to Hit (Warboss attached)"]


def test_devastator_doctrine_allows_shooting_after_advanced():
    request = EngineShootRequest(
        attacker_id="intercessors",
        attacker_name="Intercessors",
        attacker_has_advanced=True,
        active_doctrine="Devastator",
        target_id="target",
        target_name="Target",
        weapon={"name": "Bolt Rifle", "range": 24, "attacks": 1, "BS": 3, "S": 4, "D": 1},
    )

    request.active_doctrine = None
    with pytest.raises(HTTPException, match="cannot shoot after Advancing"):
        shoot_engine_attack(request)

    request.active_doctrine = "Devastator"
    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 1]):
        result = shoot_engine_attack(request)

    assert result["hit_results"] == [True]
    assert result["damage"] == 1


def test_shoot_endpoint_applies_awakened_dynasty_and_invulnerable_save_modifiers():
    request = EngineShootRequest(
        attacker_id="warriors",
        attacker_name="Necron Warriors",
        attacker_model_count=1,
        attacker_has_attached_character=True,
        attacker_detachment_id="awakened-dynasty",
        target_id="target",
        target_name="Target",
        target_toughness=4,
        target_save=5,
        target_invulnerable_save=4,
        weapon={"name": "Gauss flayer", "range": 24, "attacks": 1, "BS": 4, "S": 4, "D": 1},
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 4]):
        result = shoot_engine_attack(request)

    assert result["hit_target"] == 3
    assert result["save_target"] == 4
    assert result["damage"] == 0
    assert result["modifiers"] == [
        "+1 to Hit (Awakened Dynasty Character leading)",
        "4+ Invulnerable Save (better than 5+ Armor Save)",
    ]


def test_waaagh_allows_orks_to_charge_after_advancing():
    request = EngineChargeRequest(
        turn=1,
        phase="Charge",
        active_player=1,
        player_1_units=[{
            "instance_id": "boyz",
            "name": "Boyz",
            "team": 1,
            "current_wounds": 10,
            "max_wounds": 10,
            "keywords": ["Orks"],
            "x": 10,
            "y": 10,
            "has_advanced": True,
            "is_deployed": True,
        }],
        player_2_units=[{
            "instance_id": "defender",
            "name": "Defender",
            "team": 2,
            "current_wounds": 5,
            "max_wounds": 5,
            "x": 16,
            "y": 10,
            "is_deployed": True,
        }],
        attacker_id="boyz",
        attacker_name="Boyz",
        target_id="defender",
        target_name="Defender",
        distance=6,
    )

    with pytest.raises(HTTPException, match="cannot charge after Advancing"):
        resolve_engine_charge(request)

    request.waaagh_active = True
    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 3]):
        result = resolve_engine_charge(request)

    assert result["charge_result"]["success"] is True
    assert result["game_state"]["player_1_units"][0]["has_charged"] is True

    request.waaagh_active = False
    request.active_doctrine = "Assault"
    request.player_1_units[0]["keywords"] = []
    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 3]):
        doctrine_charge = resolve_engine_charge(request)
    assert doctrine_charge["charge_result"]["success"] is True


def test_awakened_dynasty_grants_hit_bonus_only_when_character_leads():
    attacker = BoardUnit("warriors", "Necron Warriors", 1, 10, 10)
    target = BoardUnit("target", "Target", 2, 1, 1)

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 1]):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 1, "BS": 4, "S": 4, "D": 1},
            detachment_id="awakened-dynasty",
            has_attached_character=True,
        )

    assert result["hit_target"] == 3
    assert result["hit_results"] == [True]
    assert result["modifiers"] == [
        "+1 to Hit (Awakened Dynasty Character leading)"
    ]

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 1]):
        no_character_result = calculate_shooting(
            attacker,
            target,
            {"attacks": 1, "BS": 4, "S": 4, "D": 1},
            detachment_id="awakened-dynasty",
            has_attached_character=False,
        )

    assert no_character_result["hit_target"] == 4
    assert no_character_result["hit_results"] == [False]
    assert no_character_result["modifiers"] == []


def test_apply_detachment_buffs_grants_awakened_dynasty_hit_bonus_for_attached_units():
    bodyguard = BoardUnit(
        "warriors",
        "Necron Warriors",
        1,
        10,
        10,
        is_attached_bodyguard=True,
    )
    leader = BoardUnit(
        "overlord",
        "Overlord",
        1,
        5,
        5,
        attached_to="warriors",
    )

    assert apply_detachment_buffs(bodyguard, "awakened-dynasty", "shoot") == {
        "hit_bonus": 1,
        "modifiers": ["+1 to Hit (Awakened Dynasty Character leading)"],
    }
    assert apply_detachment_buffs(leader, "awakened-dynasty", "fight")["hit_bonus"] == 0
    assert apply_detachment_buffs(bodyguard, "awakened-dynasty", "charge")["hit_bonus"] == 0


def test_waaagh_adds_melee_attack_and_strength_for_ork_unit():
    attacker = BoardUnit(
        "boyz",
        "Boyz",
        1,
        10,
        10,
        model_count=1,
        keywords=["Orks"],
    )
    target = BoardUnit(
        "target",
        "Target",
        2,
        10,
        10,
        save=7,
        wounds_per_model=10,
    )

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[3, 3, 4, 4, 1, 1],
    ):
        result = resolve_melee(
            attacker,
            target,
            {"attacks": 1, "WS": 3, "S": 3, "AP": 0, "D": 1},
            waaagh_active=True,
        )

    assert result["hit_rolls"] == [3, 3]
    assert result["hits"] == 2
    assert result["wound_target"] == 4
    assert result["wound_results"] == [True, True]
    assert result["damage"] == 2
    assert "WAAAGH!: +1 Strength and +1 Attack" in result["modifiers"]


def test_waaagh_grants_orks_five_plus_invulnerable_save_against_ap_three():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit(
        "boyz",
        "Boyz",
        2,
        5,
        5,
        save=3,
        keywords=["Orks"],
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 4, 5]):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 1, "BS": 4, "S": 4, "AP": -3, "D": 1},
            waaagh_active=True,
        )

    assert result["save_target"] == 5
    assert result["save_results"] == [True]
    assert result["damage"] == 0


def test_invulnerable_save_is_used_when_better_than_armor_save():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit(
        "target",
        "Target",
        2,
        1,
        1,
        save=3,
        invulnerable_save=4,
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 4, 3]):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 1, "BS": 4, "S": 4, "D": 1},
        )

    assert result["save_target"] == 3
    assert result["save_results"] == [True]
    assert result["damage"] == 0
    assert result["modifiers"] == []


def test_invulnerable_save_replaces_worse_armor_save_and_is_reported():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit(
        "target",
        "Target",
        2,
        1,
        1,
        save=5,
        invulnerable_save=4,
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 4, 4]):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 1, "BS": 4, "S": 4, "D": 1},
        )

    assert result["save_target"] == 4
    assert result["save_results"] == [True]
    assert result["damage"] == 0
    assert result["modifiers"] == [
        "4+ Invulnerable Save (better than 5+ Armor Save)"
    ]


def test_invulnerable_save_is_used_against_ap_three():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit(
        "target",
        "Target",
        2,
        5,
        5,
        save=3,
        invulnerable_save=4,
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 4, 4]):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 1, "BS": 4, "S": 4, "AP": -3, "D": 1},
        )

    assert result["save_target"] == 4
    assert result["save_results"] == [True]
    assert result["damage"] == 0
    assert result["modifiers"] == [
        "4+ Invulnerable Save (better than 6+ Armor Save)"
    ]


def test_feel_no_pain_reduces_normal_damage_point_by_point():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit(
        "target",
        "Target",
        2,
        5,
        5,
        save=3,
        feel_no_pain=5,
        wounds_per_model=5,
    )

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[4, 4, 1, 5, 4, 6],
    ):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 1, "BS": 4, "S": 4, "D": 3},
        )

    assert result["failed_saves"] == 1
    assert result["fnp_target"] == 5
    assert result["fnp_rolls"] == [5, 4, 6]
    assert result["fnp_results"] == [True, False, True]
    assert result["applied_damage_values"] == [1]
    assert result["damage"] == 1
    assert result["target_current_wounds"] == 4


def test_game_creation_parses_invulnerable_save_and_feel_no_pain_keywords(monkeypatch):
    profile = {"M": '6"', "T": "4", "Sv": "3+", "W": "1", "Ld": "7+"}
    unit = SimpleNamespace(
        name="Defensive Test Unit",
        transport_capacity=0,
        capacity=0,
        profile_at=lambda _: profile,
        keywords=["4+ Invulnerable Save", "Feel No Pain 5+"],
        faction_keywords=[],
        abilities=[],
        core_abilities=[],
        weapons=[],
        wargear_options=[],
        points=[],
    )
    dataset = SimpleNamespace(
        units=SimpleNamespace(find=lambda _: unit),
        weapons=SimpleNamespace(find=lambda _: None),
    )
    monkeypatch.setattr(engine_state.Dataset, "embedded", lambda: dataset)

    game_state = create_game_from_rosters(
        {"faction_id": "test", "entries": [{
            "instance_id": "defender",
            "datasheet_id": "defender",
            "size": 1,
        }]},
        {"faction_id": "test", "entries": []},
    )

    assert game_state.player_1_units[0].invulnerable_save == 4
    assert game_state.player_1_units[0].feel_no_pain == 5


def test_save_command_reroll_returns_feel_no_pain_rolls_for_normal_damage():
    request = EngineCombatRerollRequest(
        stage="save",
        player_1_cp=1,
        hit_rolls=[4],
        hit_results=[True],
        hit_target=4,
        wound_rolls=[4],
        wound_results=[True],
        wound_target=4,
        save_rolls=[1],
        save_results=[False],
        save_target=3,
        damage_per_wound=3,
        damage_values=[3],
        target_current_wounds=5,
        target_model_count=1,
        target_wounds_per_model=5,
        target_feel_no_pain=5,
        fnp_rolls=[6],
        fnp_results=[True],
        attacker_name="Attacker",
        target_name="Defender",
    )

    with patch("roster_creator.api.random.randint", side_effect=[1, 5, 4, 6]):
        result = reroll_engine_combat_dice(request)

    assert result["save_results"] == [False]
    assert result["fnp_rolls"] == [5, 4, 6]
    assert result["fnp_results"] == [True, False, True]
    assert result["damage"] == 1
    assert result["target_current_wounds"] == 4
    assert result["player_1_cp"] == 0
    assert result["player_2_cp"] == 0


def test_combat_reroll_hits_recalculates_wounds_and_saves():
    request = EngineCombatRerollRequest(
        stage="hit",
        player_1_cp=1,
        hit_rolls=[1, 4],
        hit_results=[False, True],
        hit_target=3,
        wound_rolls=[5],
        wound_results=[True],
        wound_target=4,
        save_rolls=[2],
        save_results=[False],
        save_target=3,
        damage_per_wound=1,
        attacker_name="Attacker",
        target_name="Defender",
    )

    with patch("roster_creator.api.random.randint", side_effect=[5, 4, 6, 4, 2]):
        result = reroll_engine_combat_dice(request)

    assert result["hit_rolls"] == [5, 4]
    assert result["hit_results"] == [True, True]
    assert result["hits"] == 2
    assert result["wound_rolls"] == [4, 6]
    assert result["wound_results"] == [True, True]
    assert result["wounds"] == 2
    assert result["save_rolls"] == [4, 2]
    assert result["save_results"] == [True, False]
    assert result["damage"] == 1


def test_combat_reroll_keeps_lethal_and_sustained_hit_effects():
    request = EngineCombatRerollRequest(
        stage="hit",
        player_1_cp=1,
        hit_rolls=[6, 1],
        hit_results=[True, False],
        hit_target=4,
        wound_rolls=[4],
        wound_results=[True],
        wound_target=4,
        save_rolls=[1],
        save_results=[False],
        save_target=3,
        damage_per_wound=1,
        lethal_wounds=1,
        weapon_keywords=["Lethal Hits", "Sustained Hits 1"],
        target_current_wounds=10,
        target_model_count=1,
        target_wounds_per_model=10,
        attacker_name="Attacker",
        target_name="Defender",
    )

    with patch("roster_creator.api.random.randint", side_effect=[6, 4, 3, 1, 1, 1]):
        result = reroll_engine_combat_dice(request)

    assert result["hits"] == 4
    assert result["additional_hits"] == 2
    assert result["lethal_wounds"] == 2
    assert result["wound_rolls"] == [4, 3]
    assert result["wounds"] == 3
    assert result["save_rolls"] == [1, 1, 1]
    assert result["damage"] == 3


def test_combat_reroll_wounds_recalculates_saves():
    request = EngineCombatRerollRequest(
        stage="wound",
        player_1_cp=1,
        hit_rolls=[4, 5],
        hit_results=[True, True],
        hit_target=3,
        wound_rolls=[1, 4],
        wound_results=[False, True],
        wound_target=4,
        save_rolls=[2],
        save_results=[False],
        save_target=3,
        damage_per_wound=2,
        target_current_wounds=10,
        target_model_count=1,
        target_wounds_per_model=10,
        attacker_name="Attacker",
        target_name="Defender",
    )

    with patch("roster_creator.api.random.randint", side_effect=[5, 3, 1]):
        result = reroll_engine_combat_dice(request)

    assert result["wound_rolls"] == [5, 4]
    assert result["wound_results"] == [True, True]
    assert result["wounds"] == 2
    assert result["save_rolls"] == [3, 1]
    assert result["save_results"] == [True, False]
    assert result["damage"] == 2


def test_combat_reroll_wound_recalculates_devastating_mortal_wounds():
    request = EngineCombatRerollRequest(
        stage="wound",
        player_1_cp=1,
        hit_rolls=[4],
        hit_results=[True],
        hit_target=3,
        wound_rolls=[1],
        wound_results=[False],
        wound_target=4,
        save_rolls=[1],
        save_results=[False],
        save_target=3,
        damage_per_wound=2,
        target_current_wounds=10,
        target_model_count=1,
        target_wounds_per_model=10,
        weapon_keywords=["Devastating Wounds"],
        attacker_name="Attacker",
        target_name="Defender",
    )

    with patch("roster_creator.api.random.randint", return_value=6):
        result = reroll_engine_combat_dice(request)

    assert result["wound_rolls"] == [6]
    assert result["devastating_wounds"] == 1
    assert result["save_rolls"] == []
    assert result["mortal_wounds"] == 2
    assert result["mortal_damage"] == 2
    assert result["damage"] == 2
    assert result["target_current_wounds"] == 8


def test_combat_save_reroll_preserves_devastating_mortal_damage():
    request = EngineCombatRerollRequest(
        stage="save",
        player_1_cp=1,
        hit_rolls=[4],
        hit_results=[True],
        hit_target=3,
        wound_rolls=[6, 5],
        wound_results=[True, True],
        wound_target=4,
        save_rolls=[1],
        save_results=[False],
        save_target=3,
        damage_per_wound=1,
        damage_values=[0],
        target_current_wounds=10,
        target_model_count=1,
        target_wounds_per_model=10,
        lethal_wounds=0,
        mortal_wounds=2,
        mortal_damage=2,
        weapon_keywords=["Devastating Wounds"],
        attacker_name="Attacker",
        target_name="Defender",
    )

    with patch("roster_creator.api.random.randint", return_value=3):
        result = reroll_engine_combat_dice(request)

    assert result["save_results"] == [True]
    assert result["mortal_wounds"] == 2
    assert result["mortal_damage"] == 2
    assert result["damage"] == 2
    assert result["target_current_wounds"] == 8


def test_combat_reroll_saves_only_rerolls_failed_saves():
    request = EngineCombatRerollRequest(
        stage="save",
        player_1_cp=1,
        hit_rolls=[4],
        hit_results=[True],
        hit_target=3,
        wound_rolls=[5],
        wound_results=[True],
        wound_target=4,
        save_rolls=[1, 4],
        save_results=[False, True],
        save_target=3,
        damage_per_wound=1,
        attacker_name="Attacker",
        target_name="Defender",
    )

    with patch("roster_creator.api.random.randint", return_value=5) as roll_die:
        result = reroll_engine_combat_dice(request)

    assert result["save_rolls"] == [5, 4]
    assert result["save_results"] == [True, True]
    assert result["damage"] == 0
    roll_die.assert_called_once_with(1, 6)


def test_combat_save_reroll_preserves_damage_rolls_for_still_failed_saves():
    request = EngineCombatRerollRequest(
        stage="save",
        player_1_cp=1,
        hit_rolls=[4],
        hit_results=[True],
        hit_target=3,
        wound_rolls=[5],
        wound_results=[True],
        wound_target=4,
        save_rolls=[1, 4],
        save_results=[False, True],
        save_target=3,
        damage_per_wound=1,
        damage_characteristic="D6+2",
        damage_rolls=[4, None],
        damage_values=[6, 0],
        target_current_wounds=10,
        target_model_count=1,
        target_wounds_per_model=10,
        attacker_name="Attacker",
        target_name="Defender",
    )

    with patch("roster_creator.api.random.randint", return_value=2) as roll_die:
        result = reroll_engine_combat_dice(request)

    assert result["save_results"] == [False, True]
    assert result["damage_rolls"] == [4, None]
    assert result["damage_values"] == [6, 0]
    assert result["damage"] == 6
    roll_die.assert_called_once_with(1, 6)


def test_combat_reroll_rejects_mismatched_roll_result_arrays():
    request = EngineCombatRerollRequest(
        stage="hit",
        player_1_cp=1,
        hit_rolls=[1, 4],
        hit_results=[False],
        hit_target=3,
        wound_rolls=[],
        wound_results=[],
        wound_target=4,
        save_rolls=[],
        save_results=[],
        save_target=3,
        damage_per_wound=1,
        attacker_name="Attacker",
        target_name="Defender",
    )

    with pytest.raises(HTTPException, match="Combat roll and result counts must match"):
        reroll_engine_combat_dice(request)


def test_combat_reroll_requires_and_spends_the_rerolling_players_cp():
    request = EngineCombatRerollRequest(
        stage="hit",
        rerolling_player=2,
        player_2_cp=1,
        hit_rolls=[1],
        hit_results=[False],
        hit_target=3,
        wound_rolls=[],
        wound_results=[],
        wound_target=4,
        save_rolls=[],
        save_results=[],
        save_target=3,
        damage_per_wound=1,
        attacker_name="Attacker",
        target_name="Defender",
    )

    with patch("roster_creator.api.random.randint", side_effect=[5, 4, 4]):
        result = reroll_engine_combat_dice(request)
    assert result["player_1_cp"] == 0
    assert result["player_2_cp"] == 0
    assert result["hit_rolls"] == [5]

    no_cp_request = request.model_copy(update={"player_2_cp": 0})
    with patch("roster_creator.api.random.randint") as roll_die:
        with pytest.raises(HTTPException, match="has no CP"):
            reroll_engine_combat_dice(no_cp_request)
    roll_die.assert_not_called()


def test_combat_reroll_rejects_a_step_without_failed_rolls():
    request = EngineCombatRerollRequest(
        stage="hit",
        player_1_cp=1,
        hit_rolls=[4],
        hit_results=[True],
        hit_target=3,
        wound_rolls=[],
        wound_results=[],
        wound_target=4,
        save_rolls=[],
        save_results=[],
        save_target=3,
        damage_per_wound=1,
        attacker_name="Attacker",
        target_name="Defender",
    )

    with patch("roster_creator.api.random.randint") as roll_die:
        with pytest.raises(HTTPException, match="no failed hit rolls"):
            reroll_engine_combat_dice(request)
    roll_die.assert_not_called()


def test_calculate_shooting_defaults_to_one_attack_and_four_plus_wound():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit("target", "Target", 2, 1, 1)

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 3]):
        result = calculate_shooting(attacker, target, {})

    assert result["hit_rolls"] == [3]
    assert result["hits"] == 1
    assert result["wound_rolls"] == [4]
    assert result["wounds"] == 1
    assert result["save_rolls"] == [3]
    assert result["failed_saves"] == 0
    assert result["damage"] == 0


def test_calculate_shooting_multiplies_attacks_by_attacking_model_count():
    attacker = BoardUnit(
        "attacker",
        "Five-model squad",
        1,
        5,
        5,
        model_count=5,
    )
    target = BoardUnit(
        "target",
        "Target",
        2,
        10,
        10,
        model_count=1,
        wounds_per_model=10,
    )
    dice = [3] * 5 + [4] * 5 + [1] * 5

    with patch("roster_creator.engine.state.random.randint", side_effect=dice):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 1, "BS": 3, "S": 4, "D": 1},
        )

    assert result["hit_rolls"] == [3] * 5
    assert result["hits"] == 5
    assert result["wounds"] == 5
    assert result["failed_saves"] == 5


def test_calculate_shooting_rolls_variable_attack_characteristic():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit("target", "Target", 2, 1, 1)

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[3, 4, 2, 6, 3, 5, 3, 4],
    ):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": "D6+1", "BS": 4, "S": 4},
        )

    assert result["attack_rolls"] == [3]
    assert result["hit_rolls"] == [4, 2, 6, 3]
    assert result["hits"] == 2
    assert result["wound_rolls"] == [5, 3]
    assert result["wounds"] == 1
    assert result["save_rolls"] == [4]
    assert result["failed_saves"] == 0


def test_calculate_shooting_uses_damage_key_for_failed_saves():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit(
        "target",
        "Target",
        2,
        3,
        3,
        wounds_per_model=3,
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 2]):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 1, "BS": 3, "S": 4, "damage": 3},
        )

    assert result["failed_saves"] == 1
    assert result["damage"] == 3


def test_damage_from_one_attack_does_not_spill_between_one_wound_models():
    target = BoardUnit(
        "target",
        "Target",
        2,
        3,
        3,
        model_count=3,
        wounds_per_model=1,
    )

    damage, applied_values = apply_damage_by_model(target, [3, 3])

    assert applied_values == [1, 1]
    assert damage == 2


def test_shooting_discards_overkill_from_each_failed_save():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit(
        "target",
        "Target",
        2,
        3,
        3,
        model_count=3,
        wounds_per_model=1,
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[4, 4, 4, 4, 1, 1]):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 2, "BS": 3, "S": 4, "D": 3},
        )

    assert result["damage_values"] == [3, 3]
    assert result["applied_damage_values"] == [1, 1]
    assert result["damage"] == 2
    assert result["target_current_wounds"] == 1


def test_damage_caps_at_a_model_remaining_wounds_and_next_attack_continues():
    target = BoardUnit(
        "target",
        "Target",
        2,
        4,
        6,
        model_count=2,
        wounds_per_model=3,
    )

    damage, applied_values = apply_damage_by_model(target, [3, 3])

    assert applied_values == [1, 3]
    assert damage == 4


@pytest.mark.parametrize(
    ("expression", "rolls", "expected"),
    [
        ("1", [], 1),
        ("3", [], 3),
        ("D3", [2], 2),
        ("D6", [5], 5),
        ("D6+2", [4], 6),
        ("D6+1", [3], 4),
        ("2D6", [2, 6], 8),
    ],
)
def test_roll_damage_parses_flat_dice_and_modifiers(expression, rolls, expected):
    observed_rolls = []
    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=rolls,
    ):
        assert roll_damage(expression, observed_rolls) == expected

    assert observed_rolls == rolls


def test_calculate_shooting_rolls_variable_damage_for_each_failed_save():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit(
        "target",
        "Target",
        2,
        10,
        10,
        model_count=1,
        wounds_per_model=10,
    )

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[4, 4, 4, 4, 1, 2, 4, 2],
    ):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 2, "BS": 3, "S": 4, "D": "D6+2"},
        )

    assert result["save_results"] == [False, False]
    assert result["damage_characteristic"] == "D6+2"
    assert result["damage_rolls"] == [4, 2]
    assert result["damage_values"] == [6, 4]
    assert result["damage"] == 10


def test_mortal_wounds_bypass_combat_rolls_and_use_feel_no_pain():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit("target", "Target", 2, 5, 5, feel_no_pain=5)

    with patch(
        "roster_creator.engine.state.random.randint",
        side_effect=[5, 4, 6],
    ) as roll_die:
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 1, "BS": 3, "S": 4, "D": 1, "mortal_wounds": 3},
        )

    assert result["hit_rolls"] == []
    assert result["wound_rolls"] == []
    assert result["save_rolls"] == []
    assert result["mortal_wounds"] == 3
    assert result["fnp_rolls"] == [5, 4, 6]
    assert result["fnp_results"] == [True, False, True]
    assert result["damage"] == 1
    assert target.current_wounds == 4
    assert roll_die.call_count == 3


def test_calculate_mortal_wounds_applies_damage_and_feel_no_pain_to_target():
    target = BoardUnit(
        "target",
        "Target",
        2,
        5,
        5,
        feel_no_pain=5,
        model_count=5,
    )

    with patch("roster_creator.engine.state.random.randint", side_effect=[5, 2, 6]):
        result = calculate_mortal_wounds(target, 3)

    assert result["fnp_rolls"] == [5, 2, 6]
    assert result["fnp_results"] == [True, False, True]
    assert result["damage"] == 1
    assert result["current_wounds"] == 4
    assert target.current_wounds == 4


def test_mortal_wounds_keyword_uses_damage_characteristic_as_wound_count():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit("target", "Target", 2, 5, 5)

    with patch("roster_creator.engine.state.random.randint", return_value=2) as roll_die:
        result = calculate_shooting(
            attacker,
            target,
            {"D": "D3", "keywords": ["Mortal Wounds"]},
        )

    assert result["mortal_wounds"] == 2
    assert result["damage"] == 2
    assert result["hit_rolls"] == []
    assert roll_die.call_count == 1


def test_calculate_shooting_uses_targets_actual_save_characteristic():
    attacker = BoardUnit("attacker", "Attacker", 1, 1, 1)
    target = BoardUnit("target", "Target", 2, 1, 1, save=4)

    with patch("roster_creator.engine.state.random.randint", side_effect=[3, 4, 4, 4, 3, 4]):
        result = calculate_shooting(
            attacker,
            target,
            {"attacks": 2, "BS": 3, "S": 4},
        )

    assert result["save_target"] == 4
    assert result["save_rolls"] == [3, 4]
    assert result["save_results"] == [False, True]
    assert result["failed_saves"] == 1
    assert result["damage"] == 1
