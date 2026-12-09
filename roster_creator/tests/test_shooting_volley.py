"""11th Edition shooting: a unit fires all of its ranged weapons when it is selected to shoot."""
from dataclasses import asdict
from unittest.mock import patch

import pytest
from fastapi import HTTPException

import roster_creator.api as api
from roster_creator.api import (
    ACTIVE_GAMES,
    EngineActionRequest,
    EngineEndTurnRequest,
    EngineMovementOverwatchRequest,
    app,
    resolve_engine_movement_overwatch,
)
from roster_creator.engine.state import BoardUnit, calculate_shooting, select_shooting_weapons

BOLT_RIFLE = {"name": "Bolt rifle", "range": 24, "A": 2, "BS": 3, "S": 4, "AP": -1, "D": 1, "keywords": []}
# A different BS from the rifle, so each weapon's own Hit target can be checked.
PLASMA_GUN = {"name": "Plasma gun", "range": 24, "A": 1, "BS": 4, "S": 7, "AP": -2, "D": 2, "keywords": []}
BOLT_PISTOL = {"name": "Bolt pistol", "range": 12, "A": 1, "BS": 3, "S": 4, "AP": 0, "D": 1, "keywords": ["Pistol"]}
MELTA_GUN = {"name": "Melta gun", "range": 12, "A": 1, "BS": 3, "S": 9, "AP": -4, "D": 3, "keywords": []}
CHAINSWORD = {"name": "Chainsword", "range": "Melee", "A": 3, "WS": 3, "S": 4, "AP": 0, "D": 1, "keywords": []}

ENDPOINTS = {route.path: route.endpoint for route in app.routes if hasattr(route, "endpoint")}


@pytest.fixture(autouse=True)
def clear_games():
    persistence_path = ACTIVE_GAMES.persistence_path
    ACTIVE_GAMES.persistence_path = None
    ACTIVE_GAMES.clear()
    yield
    ACTIVE_GAMES.clear()
    ACTIVE_GAMES.persistence_path = persistence_path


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


def make_unit(instance_id: str, team: int, x: float, **overrides) -> BoardUnit:
    values = {
        "name": instance_id,
        "current_wounds": 10,
        "max_wounds": 10,
        "max_models": 10,
        "model_count": 10,
        "is_deployed": True,
        "toughness": 4,
        "save": 6,
        **overrides,
    }
    return BoardUnit(instance_id=instance_id, team=team, x=x, y=10.0, **values)


def squad(*weapons: dict, model_count: int = 2) -> BoardUnit:
    return make_unit(
        "squad", 1, x=10,
        current_wounds=model_count, max_wounds=model_count, max_models=model_count,
        model_count=model_count, weapons=[dict(weapon) for weapon in weapons],
    )


def new_game(attacker: BoardUnit, target: BoardUnit | None = None, **overrides) -> str:
    target = target or make_unit("enemy", 2, x=20)
    state = EngineEndTurnRequest(
        turn=2,
        phase="Shooting",
        active_player=1,
        player_1_units=[asdict(attacker)],
        player_2_units=[asdict(target)],
        **overrides,
    ).model_dump()
    session = ACTIVE_GAMES.create(state, {1: "astra-militarum", 2: "orks"})
    session.issue_player_token(2)
    session.player_2_joined = True
    return session.game_id


def shoot(game_id: str, roll: int | None = None) -> dict:
    if roll is None:
        return act(game_id, "shoot", attacker_id="squad", target_id="enemy")["combat_result"]
    with patch("roster_creator.engine.state.random.randint", return_value=roll):
        return act(game_id, "shoot", attacker_id="squad", target_id="enemy")["combat_result"]


def pending(game_id: str) -> dict:
    return ACTIVE_GAMES.get(game_id).pending_combat.result


def by_weapon(result: dict) -> dict[str, dict]:
    return {weapon["weapon_name"]: weapon for weapon in result["weapon_results"]}


class TestEveryRangedWeaponFires:
    def test_a_unit_rolls_attacks_for_both_of_its_ranged_weapons(self):
        game_id = new_game(squad(BOLT_RIFLE, PLASMA_GUN))

        result = shoot(game_id)
        weapons = by_weapon(result)

        assert result["weapon_names"] == ["Bolt rifle", "Plasma gun"]
        # Two models: the rifle rolls 2 x 2 dice, the plasma gun 2 x 1.
        assert len(weapons["Bolt rifle"]["hit_rolls"]) == 4
        assert len(weapons["Plasma gun"]["hit_rolls"]) == 2
        assert len(result["hit_rolls"]) == 6
        # Each weapon keeps its own Hit target.
        assert weapons["Bolt rifle"]["hit_target"] == 3
        assert weapons["Plasma gun"]["hit_target"] == 4

    def test_hits_wounds_and_damage_from_every_weapon_are_added_together(self):
        # Every die rolls a 6 and the target has no save, so every attack deals damage.
        # Five 2-wound models, so the plasma gun's D2 is not lost to overkill.
        game_id = new_game(
            squad(BOLT_RIFLE, PLASMA_GUN),
            make_unit("enemy", 2, x=20, save=7, model_count=5, max_models=5, wounds_per_model=2),
        )
        shoot(game_id, roll=6)
        result = pending(game_id)
        weapons = by_weapon(result)

        assert weapons["Bolt rifle"]["damage"] == 4  # 4 hits x D1
        assert weapons["Plasma gun"]["damage"] == 4  # 2 hits x D2
        assert result["hits"] == 6
        assert result["wounds"] == 6
        assert result["damage"] == 8

        act(game_id, "combat-step")
        act(game_id, "combat-step")
        body = act(game_id, "apply-damage")

        assert body["damage_applied"] == 8
        assert next(
            unit for unit in body["game_state"]["player_2_units"] if unit["instance_id"] == "enemy"
        )["current_wounds"] == 2

    def test_later_weapons_see_the_damage_earlier_weapons_did(self):
        # 5 wounds: the rifle's 4 damage leaves 1, so the plasma gun can only add 1 more.
        game_id = new_game(
            squad(BOLT_RIFLE, PLASMA_GUN),
            make_unit("enemy", 2, x=20, save=7, current_wounds=5, max_wounds=5, model_count=5, max_models=5),
        )
        shoot(game_id, roll=6)
        weapons = by_weapon(pending(game_id))

        assert weapons["Bolt rifle"]["target_current_wounds"] == 1
        assert weapons["Plasma gun"]["damage"] == 1
        assert pending(game_id)["damage"] == 5

    def test_a_weapon_that_cannot_reach_the_target_does_not_fire(self):
        # The target is 14" away: in range of the rifle but not the 12" melta gun.
        game_id = new_game(squad(BOLT_RIFLE, MELTA_GUN), make_unit("enemy", 2, x=25))

        assert shoot(game_id)["weapon_names"] == ["Bolt rifle"]

    def test_the_target_must_be_in_range_of_at_least_one_weapon(self):
        game_id = new_game(squad(BOLT_RIFLE), make_unit("enemy", 2, x=60))

        with pytest.raises(HTTPException, match="out of weapon range"):
            shoot(game_id)

    def test_one_command_reroll_rerolls_a_single_die(self):
        # Core rules 15.02: "select one of those dice to re-roll".
        game_id = new_game(squad(BOLT_RIFLE, PLASMA_GUN), player_1_cp=2)
        shoot(game_id, roll=1)

        with patch("roster_creator.engine.state.random.randint", return_value=6), \
                patch("roster_creator.api.random.randint", return_value=6):
            result = act(game_id, "combat-reroll", stage="hit")["combat_result"]

        weapons = by_weapon(result)
        assert weapons["Bolt rifle"]["hit_rolls"] == [6, 1, 1, 1]
        assert weapons["Plasma gun"]["hit_rolls"] == [1, 1]
        assert result["hits"] == 1
        assert ACTIVE_GAMES.get(game_id).state["player_1_cp"] == 1

    def test_command_reroll_rerolls_the_chosen_die_of_the_weapon_that_rolled_it(self):
        game_id = new_game(squad(BOLT_RIFLE, PLASMA_GUN), player_1_cp=2)
        shoot(game_id, roll=1)

        # The rifle rolled dice 0-3, so die 4 is the plasma gun's first.
        with patch("roster_creator.engine.state.random.randint", return_value=6), \
                patch("roster_creator.api.random.randint", return_value=6):
            result = act(game_id, "combat-reroll", stage="hit", roll_index=4)["combat_result"]

        weapons = by_weapon(result)
        assert weapons["Bolt rifle"]["hit_rolls"] == [1, 1, 1, 1]
        assert weapons["Plasma gun"]["hit_rolls"] == [6, 1]

    def test_a_miracle_die_replaces_the_roll_of_the_weapon_that_made_it(self):
        game_id = new_game(
            squad(BOLT_RIFLE, PLASMA_GUN),
            miracle_dice_player=1,
            miracle_dice_pool=[6],
        )
        shoot(game_id, roll=1)

        # The rifle rolled dice 0-3, so die 4 is the plasma gun's first.
        result = act(game_id, "miracle-combat-roll", stage="hit", die_index=0, roll_index=4)["combat_result"]

        weapons = by_weapon(result)
        assert weapons["Bolt rifle"]["hit_rolls"] == [1, 1, 1, 1]
        assert weapons["Plasma gun"]["hit_rolls"] == [6, 1]
        assert result["hit_rolls"] == [1, 1, 1, 1, 6, 1]

    def test_dice_from_later_stages_stay_hidden_for_every_weapon(self):
        game_id = new_game(squad(BOLT_RIFLE, PLASMA_GUN))

        result = shoot(game_id)

        assert all(weapon["wound_rolls"] == [] for weapon in result["weapon_results"])
        assert all(weapon["save_rolls"] == [] for weapon in result["weapon_results"])
        assert all(weapon["damage"] == 0 for weapon in result["weapon_results"])


class TestMeleeWeaponsAreIgnored:
    def test_melee_weapons_do_not_fire_in_the_shooting_phase(self):
        game_id = new_game(squad(BOLT_RIFLE, CHAINSWORD, PLASMA_GUN))

        result = shoot(game_id)

        assert "Chainsword" not in result["weapon_names"]
        assert len(result["hit_rolls"]) == 6

    def test_a_unit_with_only_melee_weapons_cannot_shoot(self):
        game_id = new_game(squad(CHAINSWORD))

        with pytest.raises(HTTPException, match="no ranged weapons"):
            shoot(game_id)
        assert ACTIVE_GAMES.get(game_id).pending_combat is None


class TestWhichWeaponsFire:
    def test_pistols_fire_alongside_other_guns_out_of_combat(self):
        assert [
            weapon["name"] for weapon in select_shooting_weapons(squad(), [BOLT_RIFLE, BOLT_PISTOL])
        ] == ["Bolt rifle", "Bolt pistol"]

    def test_pistols_fire_when_they_are_the_only_guns(self):
        assert [
            weapon["name"] for weapon in select_shooting_weapons(squad(), [BOLT_PISTOL, CHAINSWORD])
        ] == ["Bolt pistol"]

    def test_vehicles_fire_pistols_alongside_their_other_weapons(self):
        tank = make_unit("tank", 1, x=0, keywords=["Vehicle"])

        assert len(select_shooting_weapons(tank, [BOLT_RIFLE, BOLT_PISTOL])) == 2

    def test_a_multi_profile_weapon_fires_one_profile(self):
        standard = {**PLASMA_GUN, "name": "Plasma gun - standard", "profile_index": 0}
        supercharge = {**PLASMA_GUN, "name": "Plasma gun - supercharge", "S": 8, "D": 3, "profile_index": 1}

        assert [
            weapon["name"] for weapon in select_shooting_weapons(squad(), [standard, supercharge])
        ] == ["Plasma gun - standard"]

    def test_a_weapon_carried_by_one_model_rolls_for_one_model(self):
        # Five models with rifles; one of them also took a plasma gun.
        game_id = new_game(squad(BOLT_RIFLE, {**PLASMA_GUN, "models_equipped": 1}, model_count=5))

        weapons = by_weapon(shoot(game_id))

        assert len(weapons["Bolt rifle"]["hit_rolls"]) == 10
        assert len(weapons["Plasma gun"]["hit_rolls"]) == 1

    def test_copies_of_a_weapon_roll_together(self):
        two_plasma_guns = [{**PLASMA_GUN, "models_equipped": 1}, {**PLASMA_GUN, "models_equipped": 1}]

        weapons = select_shooting_weapons(squad(model_count=5), two_plasma_guns)

        assert len(weapons) == 1
        assert weapons[0]["models_equipped"] == 2


class TestOverwatch:
    def test_overwatch_fires_every_ranged_weapon(self):
        charger = make_unit(
            "charger", 1, x=10, current_wounds=20, max_wounds=20, has_moved=True,
        )
        defender = make_unit(
            "defender", 2, x=16,
            current_wounds=2, max_wounds=2, max_models=2, model_count=2,
            weapons=[dict(BOLT_RIFLE), dict(PLASMA_GUN), dict(CHAINSWORD)],
        )
        request = EngineMovementOverwatchRequest(
            turn=2,
            phase="Overwatch",
            active_player=1,
            player_2_cp=1,
            player_1_units=[asdict(charger)],
            player_2_units=[asdict(defender)],
            decision="yes",
            shooter_id="defender",
            target_id="charger",
        )

        with patch("roster_creator.engine.state.random.randint", return_value=6):
            result = resolve_engine_movement_overwatch(request)

        overwatch = result["overwatch_result"]
        assert overwatch["weapon_names"] == ["Bolt rifle", "Plasma gun"]
        # Overwatch hits only on 6s; every die is a 6, so all 6 attacks hit.
        assert overwatch["hits"] == 6

    def test_torrent_still_needs_an_unmodified_six_for_overwatch(self):
        charger = make_unit("charger", 1, x=10)
        defender = make_unit(
            "defender", 2, x=16,
            current_wounds=1, max_wounds=1, max_models=1, model_count=1,
        )

        with patch("roster_creator.engine.state.random.randint", return_value=1):
            result = calculate_shooting(
                defender,
                charger,
                {**BOLT_RIFLE, "keywords": ["Torrent"]},
                overwatch=True,
            )

        assert result["hit_rolls"] == [1, 1]
        assert result["hits"] == 0

    def test_overwatch_ignores_hit_modifiers(self):
        charger = make_unit("charger", 1, x=10)
        defender = make_unit(
            "defender", 2, x=16,
            current_wounds=1, max_wounds=1, max_models=1, model_count=1,
        )

        with patch("roster_creator.engine.state.random.randint", return_value=5):
            result = calculate_shooting(
                defender,
                charger,
                BOLT_RIFLE,
                overwatch=True,
                doctrina_imperative="Protector",
            )

        assert result["hit_results"] == [False, False]
        assert "Protector Imperative: +1 to ranged Hit rolls" not in result["modifiers"]
