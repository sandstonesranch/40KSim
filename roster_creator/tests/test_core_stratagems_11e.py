"""Core Stratagems (Warhammer 40,000 11th edition core rules, section 15).

Each test names the rule it checks. Rules text: Wahapedia wh40k11ed core rules.
"""

from dataclasses import asdict
from unittest.mock import patch

import pytest

from roster_creator.engine import state
from roster_creator.engine.state import (
    BoardUnit,
    GameState,
    calculate_shooting,
    complete_fight_activation,
    heroic_intervention_candidates,
    queue_battle_shock_tests,
    record_stratagem_use,
    resolve_battle_shock_tests,
    use_counteroffensive,
    use_crushing_impact,
    use_epic_challenge,
    use_explosives,
    use_heroic_intervention,
    use_rapid_ingress,
    use_smokescreen,
)


def unit(instance_id: str, team: int, x: float, y: float = 30.0, models: int = 1, **overrides) -> BoardUnit:
    values = {
        "name": instance_id,
        "current_wounds": models,
        "max_wounds": models,
        "max_models": models,
        "model_count": models,
        "is_deployed": True,
        "toughness": 4,
        "save": 4,
        **overrides,
    }
    return BoardUnit(instance_id=instance_id, team=team, x=x, y=y, **values)


def game(p1=(), p2=(), **overrides) -> GameState:
    values = {"turn": 2, "phase": "Command", "active_player": 1, "player_1_cp": 3, "player_2_cp": 3, **overrides}
    return GameState(player_1_units=list(p1), player_2_units=list(p2), **values)


def dice(*rolls):
    sequence = iter(rolls)
    return patch.object(state.random, "randint", lambda a, b: next(sequence))


# ───────────── 15.01 Using Stratagems ─────────────

def log_use(log, **overrides):
    values = dict(player=1, stratagem_id="smokescreen", turn=2, active_player=2, phase="Shooting", cp_available=3)
    values.update(overrides)
    return record_stratagem_use(log, **values)


def test_same_stratagem_cannot_be_used_twice_in_one_phase():
    log = []
    log_use(log, unit_id="a")
    with pytest.raises(ValueError, match="already been used this phase"):
        log_use(log, unit_id="b")
    log_use(log, unit_id="b", phase="Fight")   # a different phase is fine


def test_a_unit_cannot_be_targeted_by_two_stratagems_in_one_phase():
    log = []
    log_use(log, unit_id="a")
    with pytest.raises(ValueError, match="already been targeted"):
        log_use(log, stratagem_id="explosives", unit_id="a")


def test_each_player_has_their_own_once_per_phase_limit():
    log = []
    log_use(log, player=1, unit_id="a")
    log_use(log, player=2, unit_id="b")


def test_battle_shocked_units_cannot_be_targeted():
    with pytest.raises(ValueError, match="Battle-shocked"):
        log_use([], unit_id="a", unit_battle_shocked=True)


def test_stratagem_needs_enough_cp():
    with pytest.raises(ValueError, match="costs 2 CP"):
        log_use([], stratagem_id="counteroffensive", cp_available=1)


# ───────────── 15.04 Insane Bravery ─────────────

def below_half(instance_id: str, team: int = 1, x: float = 10.0) -> BoardUnit:
    return unit(instance_id, team, x, models=10, current_wounds=4, model_count=4, leadership=7)


def test_battle_shock_tests_wait_for_the_command_phase_step():
    shaken = below_half("shaken")
    g = game([shaken], phase="Command")
    shaken.is_battle_shocked = True
    queue_battle_shock_tests(g, 1)
    assert g.battle_shock_pending_unit_ids == ["shaken"]
    assert shaken.is_battle_shocked is False   # last turn's battle-shock has ended


def test_insane_bravery_makes_the_test_automatically_successful():
    brave = below_half("brave")
    other = below_half("other", x=40.0)
    g = game([brave, other])
    queue_battle_shock_tests(g, 1)
    with dice(1, 1):    # only "other" rolls (2D6 = 2 fails)
        results = resolve_battle_shock_tests(g, insane_bravery_unit_id="brave")
    by_id = {result["unit_id"]: result for result in results}
    assert by_id["brave"] == {"unit_id": "brave", "name": "brave", "battle_shocked": False, "insane_bravery": True}
    assert by_id["other"]["battle_shocked"] is True
    assert g.player_1_cp == 2


def test_insane_bravery_is_once_per_battle():
    brave = below_half("brave")
    g = game([brave])
    queue_battle_shock_tests(g, 1)
    resolve_battle_shock_tests(g, insane_bravery_unit_id="brave")
    g.turn = 3
    queue_battle_shock_tests(g, 1)
    with pytest.raises(ValueError, match="once per battle"):
        resolve_battle_shock_tests(g, insane_bravery_unit_id="brave")


def test_insane_bravery_needs_a_unit_that_is_about_to_test():
    g = game([unit("fine", 1, 10.0)])
    queue_battle_shock_tests(g, 1)
    with pytest.raises(ValueError, match="about to take a Battle-shock test"):
        resolve_battle_shock_tests(g, insane_bravery_unit_id="fine")


# ───────────── 15.05 Explosives (Grenade) ─────────────

def grenadier(**overrides) -> BoardUnit:
    overrides.setdefault("keywords", ["Infantry", "Grenades"])
    return unit("grenadier", 1, 10.0, **overrides)


def test_explosives_rolls_six_dice_and_each_4_plus_is_a_mortal_wound():
    target = unit("target", 2, 16.0, models=5)
    g = game([grenadier()], [target], phase="Shooting")
    with dice(4, 3, 5, 2, 6, 1):
        result = use_explosives(g, g.player_1_units[0], target)
    assert result["mortal_wounds"] == 3
    assert target.current_wounds == 2
    assert g.player_1_cp == 2
    assert g.player_1_units[0].has_shot is True


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"keywords": ["Infantry"]}, "EXPLOSIVES or GRENADES"),
        ({"has_advanced": True}, "Advance"),
        ({"has_shot": True}, "not eligible to shoot"),
    ],
)
def test_explosives_unit_restrictions(overrides, message):
    thrower = grenadier(**overrides)
    target = unit("target", 2, 16.0)
    g = game([thrower], [target], phase="Shooting")
    with pytest.raises(ValueError, match=message):
        use_explosives(g, thrower, target)


def test_explosives_target_must_be_within_8_inches():
    g = game([grenadier()], [unit("far", 2, 30.0)], phase="Shooting")
    with pytest.raises(ValueError, match="within 8"):
        use_explosives(g, g.player_1_units[0], g.player_2_units[0])


# ───────────── 15.06 Crushing Impact (Tank Shock) ─────────────

def test_crushing_impact_rolls_t_dice_ones_hurt_you_fives_hurt_them():
    tank = unit("tank", 1, 10.0, toughness=5, keywords=["Vehicle"], has_charged=True,
                current_wounds=12, max_wounds=12, wounds_per_model=12)
    victim = unit("victim", 2, 11.5, models=10)
    g = game([tank], [victim], phase="Charge")
    with dice(1, 5, 6, 3, 5):
        result = use_crushing_impact(g, tank, victim)
    assert result["rolls"] == [1, 5, 6, 3, 5]
    assert result["enemy_mortal_wounds"] == 3
    assert result["self_mortal_wounds"] == 1
    assert victim.current_wounds == 7
    assert tank.current_wounds == 11


def test_crushing_impact_caps_at_six_mortal_wounds_per_unit():
    monster = unit("monster", 1, 10.0, toughness=10, keywords=["Monster"], has_charged=True,
                   current_wounds=12, max_wounds=12, wounds_per_model=12)
    victim = unit("victim", 2, 11.5, models=10)
    g = game([monster], [victim], phase="Charge")
    with dice(*[6] * 10):
        result = use_crushing_impact(g, monster, victim)
    assert result["enemy_mortal_wounds"] == 6


def test_crushing_impact_needs_a_monster_or_vehicle_that_charged():
    walker = unit("infantry", 1, 10.0, keywords=["Infantry"], has_charged=True)
    victim = unit("victim", 2, 11.5)
    g = game([walker], [victim], phase="Charge")
    with pytest.raises(ValueError, match="MONSTER or VEHICLE"):
        use_crushing_impact(g, walker, victim)


# ───────────── 15.07 Rapid Ingress / 20.04 Ingress move ─────────────

def reserve(**overrides) -> BoardUnit:
    return unit("reserve", 2, 0.0, is_deployed=False, is_in_reserves=True, **overrides)


def test_rapid_ingress_sets_up_within_6_inches_of_an_edge():
    arriving = reserve()
    g = game([unit("enemy", 1, 60.0)], [arriving], phase="Movement", turn=3)
    use_rapid_ingress(g, arriving, 0.0, 30.0)
    assert arriving.is_deployed is True
    assert arriving.is_in_reserves is False
    assert g.player_2_cp == 2


@pytest.mark.parametrize(
    ("turn", "x", "y", "enemy_x", "message"),
    [
        (1, 0.0, 30.0, 60.0, "first battle round"),
        (3, 40.0, 30.0, 70.0, "within 6\" of a battlefield edge"),
        (3, 0.0, 30.0, 6.0, "more than 8\""),
    ],
)
def test_rapid_ingress_restrictions(turn, x, y, enemy_x, message):
    arriving = reserve()
    g = game([unit("enemy", 1, enemy_x)], [arriving], phase="Movement", turn=turn)
    with pytest.raises(ValueError, match=message):
        use_rapid_ingress(g, arriving, x, y)


def test_rapid_ingress_is_used_in_the_opponents_movement_phase():
    arriving = reserve()
    g = game([unit("enemy", 1, 60.0)], [arriving], phase="Movement", turn=3, active_player=2)
    with pytest.raises(ValueError, match="opponent's Movement phase"):
        use_rapid_ingress(g, arriving, 0.0, 30.0)


def test_rapid_ingress_excludes_aircraft():
    arriving = reserve(keywords=["Aircraft"])
    g = game([unit("enemy", 1, 60.0)], [arriving], phase="Movement", turn=3)
    with pytest.raises(ValueError, match="AIRCRAFT"):
        use_rapid_ingress(g, arriving, 0.0, 30.0)


# ───────────── 15.10 Smokescreen ─────────────

def test_smokescreen_gives_the_smoke_unit_benefit_of_cover():
    smoke = unit("smoke", 2, 30.0, keywords=["Vehicle", "Smoke"])
    g = game([unit("shooter", 1, 10.0)], [smoke], phase="Shooting")
    use_smokescreen(g, smoke)
    assert state.has_smokescreen(g, "smoke")
    gun = {"name": "Gun", "range": "24\"", "A": "1", "BS": "3+", "S": "4", "AP": "0", "D": "1", "keywords": []}
    with dice(6, 6, 6):
        result = calculate_shooting(g.player_1_units[0], smoke, gun, distance=10.0, target_smokescreen=True)
    assert result["hit_target"] == 4


@pytest.mark.parametrize(
    ("keywords", "active_player", "shot", "message"),
    [
        (["Vehicle"], 1, False, "SMOKE unit"),
        (["Smoke"], 2, False, "opponent's Shooting phase"),
        (["Smoke"], 1, True, "before any unit shoots"),
    ],
)
def test_smokescreen_restrictions(keywords, active_player, shot, message):
    smoke = unit("smoke", 2, 30.0, keywords=keywords)
    g = game([unit("shooter", 1, 10.0, has_shot=shot)], [smoke], phase="Shooting", active_player=active_player)
    with pytest.raises(ValueError, match=message):
        use_smokescreen(g, smoke)


# ───────────── 15.03 Epic Challenge ─────────────

def test_epic_challenge_gives_the_characters_melee_weapons_precision():
    hero = unit("hero", 1, 10.0, keywords=["Character", "Infantry"])
    g = game([hero], [unit("foe", 2, 11.5)], phase="Fight",
             fight_available_unit_ids=["hero"], fight_active_player=1)
    use_epic_challenge(g, hero)
    sword = {"name": "Sword", "range": "Melee", "A": "1", "WS": "2+", "S": "5", "AP": "-2", "D": "2", "keywords": []}
    with dice(6, 6, 1):
        result = calculate_shooting(hero, g.player_2_units[0], sword, distance=1.0)
    assert "Precision" in result["weapon_keywords"]


def test_epic_challenge_needs_a_character_selected_to_fight():
    grunt = unit("grunt", 1, 10.0, keywords=["Infantry"])
    g = game([grunt], [unit("foe", 2, 11.5)], phase="Fight",
             fight_available_unit_ids=["grunt"], fight_active_player=1)
    with pytest.raises(ValueError, match="CHARACTER"):
        use_epic_challenge(g, grunt)


# ───────────── 15.12 Counteroffensive ─────────────

def melee_game():
    attacker_a = unit("attacker-a", 1, 10.0, has_charged=True)
    attacker_b = unit("attacker-b", 1, 10.0, y=40.0, has_charged=True)
    defender_a = unit("defender-a", 2, 11.5)
    defender_b = unit("defender-b", 2, 11.5, y=40.0)
    g = game([attacker_a, attacker_b], [defender_a, defender_b], phase="Fight", player_2_cp=2)
    state.refresh_fight_activations(g, preferred_player=1)
    return g


def test_counteroffensive_makes_the_unit_fight_next():
    g = melee_game()
    complete_fight_activation(g, g.fight_available_unit_ids[0])   # an enemy unit fought
    use_counteroffensive(g, g.player_2_units[1])
    assert g.fight_available_unit_ids == ["defender-b"]
    assert g.fight_active_player == 2
    assert g.player_2_cp == 0
    complete_fight_activation(g, "defender-b")
    assert g.counteroffensive_unit_id is None


def test_counteroffensive_is_used_just_after_an_enemy_unit_fought():
    g = melee_game()
    with pytest.raises(ValueError, match="just after an enemy unit"):
        use_counteroffensive(g, g.player_2_units[0])


def test_counteroffensive_is_used_in_the_opponents_fight_phase():
    g = melee_game()
    complete_fight_activation(g, g.fight_available_unit_ids[0])
    with pytest.raises(ValueError, match="opponent's Fight phase"):
        use_counteroffensive(g, g.player_1_units[1])


# ───────────── 15.11 Heroic Intervention ─────────────

def intervention_game(charger_charged: bool = True, cp: int = 3):
    charger = unit("charger", 1, 20.0, has_charged=charger_charged)
    victim = unit("victim", 2, 21.5)
    hero = unit("hero", 2, 26.0, keywords=["Character", "Infantry"])
    return game([charger], [victim, hero], phase="Charge", player_2_cp=cp), charger, hero


def test_leap_to_defend_charges_a_unit_that_charged_this_phase():
    g, charger, hero = intervention_game()
    with dice(3, 3):
        result = use_heroic_intervention(g, hero, charger, "leap-to-defend")
    assert result["success"] is True
    assert hero.has_charged is True
    assert state.within_engagement_range(hero, charger)
    assert g.player_2_cp == 2


def test_leap_to_defend_only_targets_units_that_charged():
    g, charger, hero = intervention_game(charger_charged=False)
    with pytest.raises(ValueError, match="made a charge move this phase"):
        use_heroic_intervention(g, hero, charger, "leap-to-defend")


def test_into_the_fray_costs_one_more_cp_and_caps_the_roll_at_6():
    g, charger, hero = intervention_game(charger_charged=False)
    with dice(6, 6):
        result = use_heroic_intervention(g, hero, charger, "into-the-fray")
    assert result["total"] == 6
    assert g.player_2_cp == 1


def test_heroic_intervention_needs_an_unengaged_unit_within_12_inches():
    g, charger, hero = intervention_game()
    far = unit("far", 2, 60.0)
    g.player_2_units.append(far)
    assert [candidate.instance_id for candidate in heroic_intervention_candidates(g, 2)] == ["hero"]
    with pytest.raises(ValueError, match="within 12"):
        use_heroic_intervention(g, far, charger, "leap-to-defend")


def test_vehicles_can_only_intervene_if_character_or_walker():
    g, charger, _ = intervention_game()
    tank = unit("tank", 2, 26.0, y=20.0, keywords=["Vehicle"])
    walker = unit("walker", 2, 26.0, y=40.0, keywords=["Vehicle", "Walker"])
    g.player_2_units.extend([tank, walker])
    ids = [candidate.instance_id for candidate in heroic_intervention_candidates(g, 2)]
    assert "tank" not in ids
    assert "walker" in ids
