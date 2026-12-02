"""11th Edition: shooting while in Engagement Range.

A unit within 2" of an enemy can still shoot, but only at the enemy units it is
engaged with, and only with Pistols. MONSTERS and VEHICLES fire every weapon.
"""
from dataclasses import asdict

import pytest
from fastapi import HTTPException

import roster_creator.api as api
from roster_creator.api import ACTIVE_GAMES, EngineActionRequest, EngineEndTurnRequest, app
from roster_creator.engine.state import BoardUnit

BOLT_RIFLE = {"name": "Bolt rifle", "range": 24, "A": 2, "BS": 3, "S": 4, "AP": -1, "D": 1, "keywords": []}
PLASMA_PISTOL = {"name": "Plasma pistol", "range": 12, "A": 1, "BS": 3, "S": 7, "AP": -2, "D": 1, "keywords": ["Pistol"]}
BATTLE_CANNON = {"name": "Battle cannon", "range": 48, "A": "D6", "BS": 4, "S": 9, "AP": -1, "D": 3, "keywords": ["Blast"]}
HEAVY_BOLTER = {"name": "Heavy bolter", "range": 36, "A": 3, "BS": 4, "S": 5, "AP": -1, "D": 2, "keywords": []}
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


def unit(instance_id: str, team: int, x: float, y: float = 10.0, weapons=(), **overrides) -> BoardUnit:
    values = {
        "name": instance_id,
        "current_wounds": 10,
        "max_wounds": 10,
        "max_models": 1,
        "model_count": 1,
        "wounds_per_model": 10,
        "is_deployed": True,
        "toughness": 4,
        "save": 6,
        "weapons": [dict(weapon) for weapon in weapons],
        **overrides,
    }
    return BoardUnit(instance_id=instance_id, team=team, x=x, y=y, **values)


def new_game(player_1: list[BoardUnit], player_2: list[BoardUnit]) -> str:
    state = EngineEndTurnRequest(
        turn=2,
        phase="Shooting",
        active_player=1,
        player_1_units=[asdict(item) for item in player_1],
        player_2_units=[asdict(item) for item in player_2],
    ).model_dump()
    session = ACTIVE_GAMES.create(state, {1: "astra-militarum", 2: "orks"})
    session.issue_player_token(2)
    session.player_2_joined = True
    return session.game_id


def shoot(game_id: str, attacker_id: str, target_id: str) -> dict:
    session = ACTIVE_GAMES.get(game_id)
    attacker = next(
        unit for unit in [*session.state["player_1_units"], *session.state["player_2_units"]]
        if unit.get("instance_id") == attacker_id
    )
    player_id = int(attacker["team"])
    request = EngineActionRequest(
        game_id=game_id,
        player_id=player_id,
        action_data={"attacker_id": attacker_id, "target_id": target_id},
    )
    api.authenticated_engine_action(request, f"Bearer {session.player_tokens[player_id]}")
    return ENDPOINTS["/api/engine/shoot"](request)["combat_result"]


# The squad's model stands 1.5" from the enemy's: inside the 2" Engagement Range.
ENGAGED_X = 11.5


class TestPistolsInEngagementRange:
    def test_a_unit_in_combat_fires_only_its_pistol(self):
        game_id = new_game(
            [unit("squad", 1, x=10, weapons=[BOLT_RIFLE, PLASMA_PISTOL, CHAINSWORD])],
            [unit("enemy", 2, x=ENGAGED_X)],
        )

        result = shoot(game_id, "squad", "enemy")

        assert result["weapon_names"] == ["Plasma pistol"]
        assert len(result["hit_rolls"]) == 1

    def test_the_same_unit_out_of_combat_fires_both_guns(self):
        game_id = new_game(
            [unit("squad", 1, x=10, weapons=[BOLT_RIFLE, PLASMA_PISTOL, CHAINSWORD])],
            [unit("enemy", 2, x=20)],
        )

        assert shoot(game_id, "squad", "enemy")["weapon_names"] == ["Bolt rifle", "Plasma pistol"]

    def test_a_unit_in_combat_without_pistols_cannot_shoot(self):
        game_id = new_game(
            [unit("squad", 1, x=10, weapons=[BOLT_RIFLE, CHAINSWORD])],
            [unit("enemy", 2, x=ENGAGED_X)],
        )

        with pytest.raises(HTTPException, match="Only Pistols can fire in Engagement Range"):
            shoot(game_id, "squad", "enemy")
        assert ACTIVE_GAMES.get(game_id).pending_combat is None


class TestMonstersAndVehicles:
    def test_a_vehicle_in_combat_fires_its_main_gun_and_heavy_bolter(self):
        tank = unit("tank", 1, x=10, weapons=[BATTLE_CANNON, HEAVY_BOLTER], keywords=["Vehicle"])
        game_id = new_game([tank], [unit("enemy", 2, x=ENGAGED_X)])

        result = shoot(game_id, "tank", "enemy")

        assert result["weapon_names"] == ["Battle cannon", "Heavy bolter"]

    def test_a_monster_in_combat_fires_every_weapon(self):
        beast = unit("beast", 1, x=10, weapons=[HEAVY_BOLTER, PLASMA_PISTOL], keywords=["Monster"])
        game_id = new_game([beast], [unit("enemy", 2, x=ENGAGED_X)])

        assert shoot(game_id, "beast", "enemy")["weapon_names"] == ["Heavy bolter", "Plasma pistol"]


class TestTargetRestriction:
    def test_a_unit_in_combat_cannot_shoot_a_different_unit_10_inches_away(self):
        game_id = new_game(
            [unit("squad", 1, x=10, weapons=[BOLT_RIFLE, PLASMA_PISTOL])],
            [unit("enemy", 2, x=ENGAGED_X), unit("other", 2, x=10, y=20)],
        )

        with pytest.raises(HTTPException, match="only shoot at the enemy units it is engaged with"):
            shoot(game_id, "squad", "other")
        assert ACTIVE_GAMES.get(game_id).state["player_1_units"][0]["has_shot"] is False

    def test_a_vehicle_in_combat_is_also_limited_to_the_unit_it_is_engaged_with(self):
        tank = unit("tank", 1, x=10, weapons=[BATTLE_CANNON, HEAVY_BOLTER], keywords=["Vehicle"])
        game_id = new_game([tank], [unit("enemy", 2, x=ENGAGED_X), unit("other", 2, x=10, y=20)])

        with pytest.raises(HTTPException, match="only shoot at the enemy units it is engaged with"):
            shoot(game_id, "tank", "other")

    def test_a_unit_engaged_with_two_enemies_can_shoot_either(self):
        game_id = new_game(
            [unit("squad", 1, x=10, weapons=[PLASMA_PISTOL])],
            [unit("enemy", 2, x=ENGAGED_X), unit("second", 2, x=10, y=11.5)],
        )

        assert shoot(game_id, "squad", "second")["weapon_names"] == ["Plasma pistol"]
