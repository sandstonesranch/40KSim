import pytest
from wh40kdc import Dataset
from roster_creator.validator import (
    Roster, RosterEntry, WargearSelection, validate, compute_points,
    DEFAULT_DETACHMENT_POINTS, detachment_points,
)


@pytest.fixture(scope="module")
def ds():
    return Dataset.embedded()


# Gladius Task Force costs 3 Detachment Points, more than the 2 an Incursion (up to
# 1000 pts) allows, so small rosters that test other rules use a 1 DP detachment.
SMALL_DETACHMENT = "stormlance-task-force"


def make_roster(points_limit, entries, detachment_id="gladius-task-force"):
    return Roster(
        faction_id="adeptus-astartes",
        detachment_id=detachment_id,
        points_limit=points_limit,
        entries=entries,
    )


def test_missing_detachment_points_default_to_three():
    assert DEFAULT_DETACHMENT_POINTS == 3
    assert detachment_points({"id": "missing-points"}) == 3


def test_wargear_budget_rejects_excess_quantity(ds):
    roster = Roster(
        faction_id="deathwatch",
        detachment_id="deathwatch-support",
        points_limit=2000,
        entries=[RosterEntry(
            instance_id="veterans",
            datasheet_id="deathwatch-veterans",
            size=5,
            wargear=[WargearSelection(name="Heavy Thunder Hammer", quantity=3)],
        )],
    )

    violations = validate(roster, ds)

    assert [violation.code for violation in violations].count("WARGEAR_LIMIT_EXCEEDED") == 1
    wargear_violation = next(
        violation for violation in violations if violation.code == "WARGEAR_LIMIT_EXCEEDED"
    )
    assert "exceeds the most a legal loadout carries (2)" in wargear_violation.message
    assert "3 × heavy-thunder-hammer" in wargear_violation.message


def test_wargear_choice_must_be_a_permitted_datasheet_replacement(ds):
    roster = Roster(
        faction_id="adepta-sororitas",
        detachment_id="sacred-champions",
        points_limit=1000,
        entries=[RosterEntry(
            instance_id="palatine",
            datasheet_id="palatine",
            size=1,
            is_warlord=True,
            wargear=[WargearSelection(
                name="Illegal Missile Launcher",
                replaced=["Bolt Pistol"],
            )],
        )],
    )

    violations = validate(roster, ds)

    assert any(violation.code == "INVALID_WARGEAR_SELECTION" for violation in violations)


def test_valid_wargear_replacement_is_accepted(ds):
    roster = Roster(
        faction_id="adepta-sororitas",
        detachment_id="sacred-champions",
        points_limit=1000,
        entries=[RosterEntry(
            instance_id="palatine",
            datasheet_id="palatine",
            size=1,
            is_warlord=True,
            wargear=[WargearSelection(
                name="Plasma pistol",
                replaced=["Bolt Pistol"],
            )],
        )],
    )

    violations = validate(roster, ds)

    assert not any(violation.code == "INVALID_WARGEAR_SELECTION" for violation in violations)


def test_wargear_model_constraint_max_count_is_enforced(ds):
    roster = Roster(
        faction_id="adeptus-astartes",
        detachment_id=SMALL_DETACHMENT,
        points_limit=1000,
        entries=[RosterEntry(
            instance_id="reivers",
            datasheet_id="reiver-squad",
            size=5,
            wargear=[WargearSelection(name="grapnel-launcher", quantity=2)],
        )],
    )

    violations = validate(roster, ds)

    assert any(violation.code == "WARGEAR_LIMIT_EXCEEDED" for violation in violations)


def test_wargear_per_n_models_limit_is_enforced(ds):
    roster = Roster(
        faction_id="adeptus-astartes",
        detachment_id=SMALL_DETACHMENT,
        points_limit=1000,
        entries=[RosterEntry(
            instance_id="death-company",
            datasheet_id="death-company-marines",
            size=5,
            wargear=[WargearSelection(
                name="Eviscerator",
                replaced=["Chainsword"],
                quantity=2,
            )],
        )],
    )

    violations = validate(roster, ds)

    assert any(violation.code == "WARGEAR_LIMIT_EXCEEDED" for violation in violations)


def test_wargear_any_number_multi_take_allows_two_items_on_one_model(ds):
    roster = Roster(
        faction_id="aeldari",
        detachment_id="saim-hann-wild-host",
        points_limit=2000,
        entries=[RosterEntry(
            instance_id="wraithlord",
            datasheet_id="wraithlord",
            size=1,
            wargear=[WargearSelection(
                name="Flamer",
                replaced=["Shuriken Catapult"],
                quantity=2,
            )],
        )],
    )

    violations = validate(roster, ds)

    assert not any(
        violation.code in {"INVALID_WARGEAR_SELECTION", "WARGEAR_LIMIT_EXCEEDED"}
        for violation in violations
    )


# ---------- points rule ----------

def test_compute_points_single_unit(ds):
    roster = make_roster(500, [RosterEntry(instance_id="a1", datasheet_id="Intercessor Squad", size=5)])
    assert compute_points(roster, ds) == 85


def test_points_within_limit_no_violations(ds):
    roster = make_roster(500, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True),
    ], detachment_id=SMALL_DETACHMENT)
    assert validate(roster, ds) == []


def test_points_exceeded_returns_violation(ds):
    roster = make_roster(50, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True),
    ], detachment_id=SMALL_DETACHMENT)
    violations = validate(roster, ds)
    assert len(violations) == 1
    assert violations[0].code == "POINTS_EXCEEDED"


# ---------- warlord rules ----------

def test_no_warlord_returns_violation(ds):
    roster = make_roster(500, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1),
    ], detachment_id=SMALL_DETACHMENT)
    violations = validate(roster, ds)
    assert len(violations) == 1
    assert violations[0].code == "NO_WARLORD"


def test_multiple_warlords_returns_violation(ds):
    roster = make_roster(500, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True),
        RosterEntry(instance_id="a2", datasheet_id="Captain", size=1, is_warlord=True),
    ])
    codes = {v.code for v in validate(roster, ds)}
    assert "MULTIPLE_WARLORDS" in codes


def test_warlord_must_be_character(ds):
    # Intercessors are not Characters, so they can't be the Warlord
    roster = make_roster(500, [
        RosterEntry(instance_id="a1", datasheet_id="Intercessor Squad", size=5, is_warlord=True),
    ], detachment_id=SMALL_DETACHMENT)
    violations = validate(roster, ds)
    assert len(violations) == 1
    assert violations[0].code == "WARLORD_NOT_CHARACTER"
    assert violations[0].entry_id == "a1"


def test_valid_character_warlord_passes(ds):
    # Captains are Characters, so they are valid
    roster = make_roster(500, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True),
        RosterEntry(instance_id="a2", datasheet_id="Intercessor Squad", size=5),
    ], detachment_id=SMALL_DETACHMENT)
    assert validate(roster, ds) == []


# ---------- Epic Hero rules ----------

def test_duplicate_epic_hero_fails(ds):
    # Marneus Calgar is an Epic Hero, taking two should fail
    roster = make_roster(1000, [
        RosterEntry(instance_id="a1", datasheet_id="Marneus Calgar in Armour of Antilochus", size=1, is_warlord=True),
        RosterEntry(instance_id="a2", datasheet_id="Marneus Calgar in Armour of Antilochus", size=1),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "DUPLICATE_EPIC_HERO" in codes


def test_unique_epic_hero_passes(ds):
    # One Epic Hero and one regular Captain is fine
    roster = make_roster(1000, [
        RosterEntry(instance_id="a1", datasheet_id="Marneus Calgar in Armour of Antilochus", size=1, is_warlord=True),
        RosterEntry(instance_id="a2", datasheet_id="Captain", size=1),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "DUPLICATE_EPIC_HERO" not in codes


# ---------- Unit Size rules ----------

def test_invalid_unit_size_fails(ds):
    # A Captain is a single model, so size=5 is invalid
    roster = make_roster(500, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=5, is_warlord=True),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "INVALID_UNIT_SIZE" in codes


def test_valid_unit_size_passes(ds):
    # Intercessors can be taken in squads of 5
    roster = make_roster(500, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True),
        RosterEntry(instance_id="a2", datasheet_id="Intercessor Squad", size=5),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "INVALID_UNIT_SIZE" not in codes


def test_range_priced_unit_size_is_valid_and_costed(ds):
    roster = Roster(
        faction_id="adepta-sororitas",
        detachment_id="penitent-host",
        points_limit=500,
        entries=[RosterEntry(instance_id="a1", datasheet_id="arco-flagellants", size=7)],
    )

    assert compute_points(roster, ds) == 140
    codes = {violation.code for violation in validate(roster, ds)}
    assert "INVALID_UNIT_SIZE" not in codes


# ---------- Rule of Three ----------

def test_rule_of_three_fails(ds):
    # Terminators are not Battleline, so taking 4 should fail
    roster = make_roster(2000, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True),
        RosterEntry(instance_id="a2", datasheet_id="Terminator Squad", size=5),
        RosterEntry(instance_id="a3", datasheet_id="Terminator Squad", size=5),
        RosterEntry(instance_id="a4", datasheet_id="Terminator Squad", size=5),
        RosterEntry(instance_id="a5", datasheet_id="Terminator Squad", size=5),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "RULE_OF_THREE" in codes


def test_rule_of_three_battleline_passes(ds):
    # Intercessors have the BATTLELINE keyword, so taking 4 is allowed
    roster = make_roster(2000, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True),
        RosterEntry(instance_id="a2", datasheet_id="Intercessor Squad", size=5),
        RosterEntry(instance_id="a3", datasheet_id="Intercessor Squad", size=5),
        RosterEntry(instance_id="a4", datasheet_id="Intercessor Squad", size=5),
        RosterEntry(instance_id="a5", datasheet_id="Intercessor Squad", size=5),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "RULE_OF_THREE" not in codes


# ---------- Enhancement rules ----------

def test_enhancement_on_non_character_fails(ds):
    # Intercessors are not Characters, so they can't take an enhancement
    roster = make_roster(500, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True),
        RosterEntry(instance_id="a2", datasheet_id="Intercessor Squad", size=5, enhancement="Artificer Armour"),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "ENHANCEMENT_ON_NON_CHARACTER" in codes


def test_enhancement_cap_exceeded_fails(ds):
    # Strike Force allows 4 enhancements; taking 5 should fail.
    roster = make_roster(2000, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True, enhancement="Artificer Armour"),
        RosterEntry(instance_id="a2", datasheet_id="Captain", size=1, enhancement="Bolter Discipline"),
        RosterEntry(instance_id="a3", datasheet_id="Captain", size=1, enhancement="Adept of the Codex"),
        RosterEntry(instance_id="a4", datasheet_id="Captain", size=1, enhancement="Fire Discipline"),
        RosterEntry(instance_id="a5", datasheet_id="Captain", size=1, enhancement="Enhancement Five"),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "ENHANCEMENT_CAP_EXCEEDED" in codes


def test_valid_enhancements_pass(ds):
    # 2 enhancements on valid characters is perfectly legal
    roster = make_roster(1000, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True, enhancement="Artificer Armour"),
        RosterEntry(instance_id="a2", datasheet_id="Captain", size=1, enhancement="Bolter Discipline"),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "ENHANCEMENT_ON_NON_CHARACTER" not in codes
    assert "ENHANCEMENT_CAP_EXCEEDED" not in codes


# ---------- Faction rules ----------

def test_faction_mismatch_fails(ds):
    # Roster is Space Marines, but this entry is a Necron unit
    roster = make_roster(1000, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True),
        RosterEntry(instance_id="a2", datasheet_id="Necron Warriors", size=10),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "FACTION_MISMATCH" in codes


def test_same_faction_passes(ds):
    # Both units are Space Marines
    roster = make_roster(1000, [
        RosterEntry(instance_id="a1", datasheet_id="Captain", size=1, is_warlord=True),
        RosterEntry(instance_id="a2", datasheet_id="Intercessor Squad", size=5),
    ])
    violations = validate(roster, ds)
    codes = {v.code for v in violations}
    assert "FACTION_MISMATCH" not in codes