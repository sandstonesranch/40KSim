"""Attacks against attached units (Warhammer 40,000 11th edition core rules).

05.03 Save rolls / allocation order, 05.04 Inflict damage, 19.02 Toughness of an
attached unit, 19.03 keywords, 24.10 Devastating Wounds, 24.28 Precision,
15.03 Epic Challenge.
"""

from unittest.mock import patch

from roster_creator.engine import state
from roster_creator.engine.state import (
    BoardUnit,
    allocate_mortal_wounds_to_attached_unit,
    attached_unit_groups,
    calculate_shooting,
    calculate_shooting_volley,
)


def unit(instance_id: str, team: int, x: float, models: int = 1, wounds: int = 1, **overrides) -> BoardUnit:
    values = {
        "name": instance_id,
        "current_wounds": models * wounds,
        "max_wounds": models * wounds,
        "max_models": models,
        "model_count": models,
        "wounds_per_model": wounds,
        "is_deployed": True,
        "toughness": 4,
        "save": 6,
        **overrides,
    }
    return BoardUnit(instance_id=instance_id, team=team, x=x, y=30.0, **values)


def gun(**overrides) -> dict:
    return {"name": "Gun", "range": "24\"", "A": "4", "BS": "3+", "S": "4", "AP": "0", "D": "2", "keywords": [], **overrides}


def rolls(*values):
    sequence = iter(values)
    return patch.object(state.random, "randint", lambda a, b: next(sequence))


def shooter() -> BoardUnit:
    return unit("shooter", 1, 10.0)


def attached(bodyguard_models: int = 1, **leader) -> tuple[BoardUnit, BoardUnit]:
    bodyguard = unit("bodyguard", 2, 20.0, models=bodyguard_models)
    values = {"wounds": 4, "save": 4, "keywords": ["Character", "Infantry"],
              "is_attached_leader": True, "attached_to": "bodyguard", **leader}
    captain = unit("captain", 2, 20.0, **values)
    return bodyguard, captain


# 05.03/05.04: once the bodyguard models are destroyed, the next group takes the attacks.
def test_excess_attacks_carry_on_into_the_character_after_the_bodyguard_dies():
    bodyguard, captain = attached()
    with rolls(5, 5, 5, 5, 5, 5, 5, 5, 1, 1, 1, 1):
        result = calculate_shooting(shooter(), bodyguard, gun(), distance=10.0, attached_characters=[captain])
    assert result["damage_by_unit"] == {"bodyguard": 1, "captain": 4}
    assert result["damage"] == 5
    assert result["save_allocation"] == ["bodyguard", "captain", "captain", None]


# 05.04: saves are resolved from the lowest result; each uses the current group's Sv.
def test_lowest_saves_go_to_the_bodyguard_and_the_character_uses_its_own_save():
    bodyguard, captain = attached(save=2)
    with rolls(5, 5, 5, 5, 5, 5, 6, 1, 3):    # 3 attacks... hit, wound, save
        result = calculate_shooting(shooter(), bodyguard, gun(A="3"), distance=10.0, attached_characters=[captain])
    assert result["save_rolls"] == [6, 1, 3]
    # Roll 1 -> bodyguard (fails, model dies); 3 then 6 -> captain's 2+ save (both pass).
    assert result["save_results"] == [True, False, True]
    assert result["save_targets"] == [2, 6, 2]
    assert result["damage_by_unit"] == {"bodyguard": 1, "captain": 0}


def test_the_character_uses_its_own_invulnerable_save():
    bodyguard, captain = attached(save=3, invulnerable_save=4)
    with rolls(5, 5, 5, 5, 1, 4):
        result = calculate_shooting(shooter(), bodyguard, gun(A="2", AP="-3"), distance=10.0,
                                    attached_characters=[captain])
    # Roll 1 kills the bodyguard (6+ at AP-3 is impossible); roll 4 meets the
    # captain's 4+ invulnerable save (its 3+ armour would be 6+ at AP-3).
    assert result["save_targets"] == [7, 4]
    assert result["damage_by_unit"]["captain"] == 0


# 19.02: Toughness is the bodyguard's, or the leader's once only leader models remain.
def test_toughness_is_the_bodyguards_while_any_bodyguard_model_lives():
    bodyguard, captain = attached(toughness=8)
    with rolls(5, 4, 1):
        result = calculate_shooting(shooter(), bodyguard, gun(A="1", S="4"), distance=10.0,
                                    attached_characters=[captain])
    assert result["wound_target"] == 4


def test_toughness_is_the_leaders_once_the_bodyguard_is_gone():
    bodyguard, captain = attached(toughness=8)
    bodyguard.current_wounds = 0
    with rolls(5, 6, 1):
        result = calculate_shooting(shooter(), bodyguard, gun(A="1", S="4"), distance=10.0,
                                    attached_characters=[captain])
    assert result["wound_target"] == 6    # S4 vs the captain's T8


# 24.28: Precision attacks can be allocated to a visible CHARACTER group first.
def test_precision_attacks_hit_the_character_first():
    bodyguard, captain = attached(bodyguard_models=5)
    with rolls(5, 5, 5, 5, 1, 1):
        result = calculate_shooting(shooter(), bodyguard, gun(A="2", keywords=["Precision"]), distance=10.0,
                                    attached_characters=[captain])
    assert result["damage_by_unit"] == {"captain": 4, "bodyguard": 0}
    assert result["precision_character_id"] == "captain"


# 15.03: Epic Challenge gives a CHARACTER's melee weapons [PRECISION].
def test_epic_challenge_melee_attacks_hit_the_character_first():
    bodyguard, captain = attached(bodyguard_models=5)
    hero = unit("hero", 1, 18.5, keywords=["Character"], turn_buffs=[state.EPIC_CHALLENGE_BUFF])
    sword = {"name": "Sword", "range": "Melee", "A": "2", "WS": "2+", "S": "4", "AP": "0", "D": "2", "keywords": []}
    with rolls(5, 5, 5, 5, 1, 1):
        result = calculate_shooting(hero, bodyguard, sword, distance=1.0, attached_characters=[captain])
    assert result["damage_by_unit"]["captain"] == 4
    assert result["damage_by_unit"]["bodyguard"] == 0


def test_without_precision_the_character_is_allocated_last():
    bodyguard, captain = attached(bodyguard_models=5)
    with rolls(5, 5, 5, 5, 1, 1):
        result = calculate_shooting(shooter(), bodyguard, gun(A="2"), distance=10.0, attached_characters=[captain])
    assert result["damage_by_unit"] == {"bodyguard": 2, "captain": 0}


# 24.10: Devastating Wounds mortal wounds come after normal damage, one model per crit.
def test_devastating_wounds_follow_allocation_order_after_normal_damage():
    bodyguard, captain = attached()
    with rolls(5, 5, 6, 6):    # two hits; two critical wounds; no saves
        result = calculate_shooting(shooter(), bodyguard, gun(A="2", D="3", keywords=["Devastating Wounds"]),
                                    distance=10.0, attached_characters=[captain])
    # First crit: bodyguard model (1 wound, rest lost). Second crit: captain loses 3.
    assert result["damage_by_unit"] == {"bodyguard": 1, "captain": 3}


# 19.03: the attached unit has the keywords of all its component units.
def test_anti_keyword_uses_the_leaders_keywords():
    bodyguard, captain = attached(keywords=["Character", "Psyker"])
    with rolls(5, 4, 1):
        result = calculate_shooting(shooter(), bodyguard, gun(A="1", S="1", keywords=["Anti-Psyker 4+"]),
                                    distance=10.0, attached_characters=[captain])
    assert result["critical_wound_on"] == 4
    assert result["wound_results"] == [True]


# Volleys: later weapons see the CHARACTER as earlier weapons left it.
def test_volley_tracks_damage_on_the_character_between_weapons():
    bodyguard, captain = attached()
    weapons = [gun(name="First", A="2"), gun(name="Second", A="2")]
    with rolls(5, 5, 5, 5, 1, 1, 5, 5, 5, 5, 1, 1):
        result = calculate_shooting_volley(shooter(), bodyguard, weapons, distance=10.0,
                                           attached_characters=[captain])
    # First weapon: bodyguard 1, captain 2. Second weapon: captain's last 2 wounds.
    assert result["damage_by_unit"] == {"bodyguard": 1, "captain": 4}


def test_wounded_characters_are_allocated_before_unwounded_ones():
    bodyguard, captain = attached()
    lieutenant = unit("lieutenant", 2, 20.0, wounds=4, keywords=["Character"])
    lieutenant.current_wounds = 3
    groups = attached_unit_groups(bodyguard, [captain, lieutenant])
    assert [group.instance_id for group in groups] == ["bodyguard", "lieutenant", "captain"]


def test_mortal_wounds_spill_from_the_bodyguard_into_the_character():
    bodyguard, captain = attached(bodyguard_models=2)
    damage = allocate_mortal_wounds_to_attached_unit(bodyguard, [captain], 4)
    assert damage == {"bodyguard": 2, "captain": 2}
    assert bodyguard.current_wounds == 0
    assert captain.current_wounds == 2
