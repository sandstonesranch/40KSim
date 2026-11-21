"""11th Edition measuring: from the closest model in one unit to the closest model in the other."""
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from roster_creator.api import (
    EngineChargeRequest,
    EngineShootRequest,
    resolve_engine_charge,
    shoot_engine_attack,
)
from roster_creator.engine.state import (
    BoardUnit,
    Model,
    Terrain,
    check_line_of_sight,
    get_closest_model_distance,
)

GUN = {"name": "Gun", "range": 24, "A": 1, "BS": 3, "S": 4, "AP": 0, "D": 1, "keywords": []}


def model(model_id: str, x: float, y: float, wounds: int = 1, base_size: float = 1.0) -> dict:
    return {"model_id": model_id, "x": x, "y": y, "wounds": wounds, "base_size": base_size}


def unit(instance_id: str, team: int, models: list[dict]) -> BoardUnit:
    return BoardUnit(
        instance_id=instance_id,
        name=instance_id,
        team=team,
        current_wounds=len(models),
        max_wounds=len(models),
        is_deployed=True,
        models=[Model(**item) for item in models],
    )


# The unit's centre is at x = 2.5, but one model has moved 10" ahead of the rest.
STRETCHED = [model("rear-1", 0, 0), model("rear-2", 0, 1), model("rear-3", 0, 2), model("front", 10, 1)]
HUDDLED = [model("rear-1", 0, 0), model("rear-2", 0, 1), model("rear-3", 0, 2), model("rear-4", 0, 1.5)]


class TestClosestModelDistance:
    def test_measures_base_edge_to_base_edge(self):
        # Centres 10" apart, two 1" bases: 0.5" of each base is in the gap.
        assert get_closest_model_distance(
            unit("a", 1, [model("a1", 0, 0)]),
            unit("b", 2, [model("b1", 10, 0)]),
        ) == pytest.approx(9.0)

    def test_uses_the_closest_pair_of_models(self):
        shooter = unit("a", 1, STRETCHED)
        target = unit("b", 2, [model("b1", 30, 1), model("b2", 40, 1)])

        # Front model (10, 1) to the nearer target model (30, 1), less two half-inch radii.
        assert get_closest_model_distance(shooter, target) == pytest.approx(19.0)

    def test_respects_base_size(self):
        big = unit("a", 1, [model("a1", 0, 0, base_size=4.0)])

        assert get_closest_model_distance(big, unit("b", 2, [model("b1", 10, 0)])) == pytest.approx(7.5)

    def test_touching_bases_are_zero_apart(self):
        assert get_closest_model_distance(
            unit("a", 1, [model("a1", 0, 0)]),
            unit("b", 2, [model("b1", 0.5, 0)]),
        ) == 0.0

    def test_destroyed_models_are_ignored(self):
        shooter = unit("a", 1, [model("rear", 0, 0), model("front", 10, 0, wounds=0)])

        assert get_closest_model_distance(shooter, unit("b", 2, [model("b1", 30, 0)])) == pytest.approx(29.0)

    def test_measurement_is_horizontal(self):
        high = unit("a", 1, [model("a1", 0, 0)])
        high.models[0].z = 6.0

        assert get_closest_model_distance(high, unit("b", 2, [model("b1", 10, 0)])) == pytest.approx(9.0)


def shoot(attacker_models: list[dict]):
    return shoot_engine_attack(EngineShootRequest(
        attacker_id="squad",
        attacker_name="Squad",
        attacker_model_count=len(attacker_models),
        attacker_current_wounds=len(attacker_models),
        attacker_max_wounds=len(attacker_models),
        attacker_models=attacker_models,
        target_id="enemy",
        target_name="Enemy",
        target_current_wounds=1,
        target_max_wounds=1,
        target_model_count=1,
        target_models=[model("enemy-1", 30, 1)],
        weapon=GUN,
    ))


class TestShootingRange:
    def test_a_model_stretched_forward_brings_the_target_into_range(self):
        # Unit centre to target: 27.5". Front model to target: 19".
        result = shoot(STRETCHED)

        assert result["has_shot"] is True

    def test_the_same_unit_without_the_forward_model_is_out_of_range(self):
        with pytest.raises(HTTPException, match="out of weapon range"):
            shoot(HUDDLED)


def charge(attacker_models: list[dict], roll: int):
    request = EngineChargeRequest(
        turn=1,
        phase="Charge",
        active_player=1,
        player_1_units=[{
            "instance_id": "charger", "name": "Charger", "team": 1, "is_deployed": True,
            "current_wounds": len(attacker_models), "max_wounds": len(attacker_models),
            "models": attacker_models,
        }],
        player_2_units=[{
            "instance_id": "enemy", "name": "Enemy", "team": 2, "is_deployed": True,
            "current_wounds": 1, "max_wounds": 1, "models": [model("enemy-1", 20, 1)],
        }],
        attacker_id="charger",
        attacker_name="Charger",
        target_id="enemy",
        target_name="Enemy",
        distance=0,
        overwatch_decision="no",
    )
    with patch("roster_creator.engine.state.random.randint", return_value=roll):
        return resolve_engine_charge(request)


class TestChargeRange:
    # A charge ends within Engagement Range (2"), so the roll must cover the gap less 2".

    def test_a_forward_model_can_declare_a_charge_beyond_the_centre(self):
        # Unit centre to target: 17.5" (over 12"). Front model to target: 9", so 7 is enough.
        result = charge(STRETCHED, roll=4)

        assert result["charge_result"]["total"] == 8
        assert result["charge_result"]["success"] is True

    def test_the_roll_is_measured_from_the_closest_model(self):
        # 3 + 3 = 6 falls 1" short of the 7" the front model needs.
        result = charge(STRETCHED, roll=3)

        assert result["charge_result"]["success"] is False

    def test_a_huddled_unit_is_too_far_to_declare(self):
        with pytest.raises(HTTPException, match="more than 12 inches"):
            charge(HUDDLED, roll=6)


class TestLineOfSight:
    # A wall between y = -3 and y = 3 blocks every view along y = 0.
    WALL = Terrain(id="wall", x=8, y=-3, width=2, depth=6, blocks_los=True, type="building", height=5)

    def test_a_unit_behind_the_wall_cannot_see(self):
        shooter = unit("a", 1, [model("a1", 0, 0)])

        assert check_line_of_sight(shooter, unit("b", 2, [model("b1", 20, 0)]), [self.WALL]) is False

    def test_one_model_with_a_clear_view_gives_the_unit_line_of_sight(self):
        # The closest pair (0, 0) -> (20, 0) is blocked; the model at (0, 10) sees over the wall's end.
        shooter = unit("a", 1, [model("a1", 0, 0), model("a2", 0, 10)])

        assert check_line_of_sight(shooter, unit("b", 2, [model("b1", 20, 0)]), [self.WALL]) is True
