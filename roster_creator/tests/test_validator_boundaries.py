"""Boundary / edge-case tests for roster_creator.validator.

Run: cd roster_creator && python -m pytest tests/test_validator_boundaries.py -v
Tests marked BUG_* assert the CORRECT behaviour and currently fail against
validator.py; the rest pin down behaviour that already works.
"""
import pytest
from wh40kdc import Dataset
from roster_creator.validator import Roster, RosterEntry, validate, compute_points, compute_points_by_entry

# NOTE: all datasheet ids below are the dataset's slug ids (e.g. "captain"),
# not display names -- the existing tests pass names, which only works because
# ds.units.find() happens to accept both.


@pytest.fixture(scope="module")
def ds():
    return Dataset.embedded()


def roster(limit, *entries, faction="adeptus-astartes", detachment="gladius-task-force"):
    return Roster(faction_id=faction, detachment_id=detachment,
                  points_limit=limit, entries=list(entries))


def E(iid, ds_id, size=1, **kw):
    return RosterEntry(instance_id=iid, datasheet_id=ds_id, size=size, **kw)


def codes(r, ds):
    return [v.code for v in validate(r, ds)]


# ───────────── 1. points boundaries ─────────────

def test_points_exactly_at_limit_is_legal(ds):
    # Captain = 90 pts in the pinned 11th-edition catalogue.
    r = roster(90, E("a", "captain", is_warlord=True))
    assert compute_points(r, ds) == 90
    assert "POINTS_EXCEEDED" not in codes(r, ds)


def test_points_one_over_limit_is_illegal(ds):
    r = roster(89, E("a", "captain", is_warlord=True))
    v = [x for x in validate(r, ds) if x.code == "POINTS_EXCEEDED"]
    assert len(v) == 1 and "1 pts over" in v[0].message


@pytest.mark.parametrize("size,expected", [(5, 85), (10, 170)])
def test_intercessor_tier_boundaries(ds, size, expected):
    r = roster(2000, E("a", "intercessor-squad", size))
    assert compute_points(r, ds) == expected


@pytest.mark.parametrize("size", [0, 1, 4, 6, 9, 11, 20])
def test_intercessor_invalid_sizes(ds, size):
    r = roster(2000, E("c", "captain", is_warlord=True),
               E("a", "intercessor-squad", size))
    assert "INVALID_UNIT_SIZE" in codes(r, ds)


def test_assault_intercessor_tier_edges(ds):
    # The pinned catalogue defines 5- and 10-model points tiers.
    for size, cost in [(5, 85), (10, 170)]:
        assert compute_points(roster(2000, E("a", "assault-intercessor-squad", size)), ds) == cost


def test_assault_intercessor_rejects_unpriced_squad_size(ds):
    r = roster(2000, E("a", "assault-intercessor-squad", 9))
    assert compute_points(r, ds) == 0
    assert "INVALID_UNIT_SIZE" in codes(r, ds)


def test_negative_size_is_invalid(ds):
    r = roster(2000, E("c", "captain", is_warlord=True), E("a", "intercessor-squad", -5))
    assert "INVALID_UNIT_SIZE" in codes(r, ds)


@pytest.mark.parametrize("squads", [11, 24, 37])
def test_exact_fill_is_legal_and_one_point_less_is_not(ds, squads):
    entries = [E("c", "captain", is_warlord=True)] + [
        E(f"i{k}", "intercessor-squad", 5) for k in range(squads)]
    total = compute_points(roster(0, *entries), ds)
    assert total == 90 + 85 * squads
    assert "POINTS_EXCEEDED" not in codes(roster(total, *entries), ds)
    assert "POINTS_EXCEEDED" in codes(roster(total - 1, *entries), ds)


def test_invalid_size_prices_as_zero_points(ds):
    # An out-of-tier size must not be priced at the nearest tier: it contributes
    # 0 pts here, and validate() reports INVALID_UNIT_SIZE for the entry.
    r = roster(2000, E("a", "intercessor-squad", 4))
    assert compute_points(r, ds) == 0
    assert "INVALID_UNIT_SIZE" in codes(r, ds)


def test_BUG_unit_count_tiers_are_ignored(ds):
    # Rhino: 70 pts each for 1-3 in the list, 80 pts each at 4+.
    # compute_points() only matches on `models`, so it always picks the first tier.
    four = roster(2000, *[E(f"r{k}", "rhino", 1) for k in range(4)])
    assert compute_points(four, ds) == 4 * 80
    three = roster(2000, *[E(f"r{k}", "rhino", 1) for k in range(3)])
    assert compute_points(three, ds) == 3 * 70


def test_entry_point_breakdown_uses_roster_wide_copy_tiers(ds):
    four = roster(2000, *[E(f"r{k}", "rhino", 1) for k in range(4)])
    three = roster(2000, *[E(f"r{k}", "rhino", 1) for k in range(3)])

    assert compute_points_by_entry(four, ds) == {f"r{k}": 80 for k in range(4)}
    assert compute_points_by_entry(three, ds) == {f"r{k}": 70 for k in range(3)}


def test_BUG_enhancement_cost_is_not_counted(ds):
    # Captain and enhancement use their current MFM values.
    r = roster(99, E("a", "captain", is_warlord=True, enhancement="Artificer Armour"))
    assert compute_points(r, ds) == 105
    assert "POINTS_EXCEEDED" in codes(r, ds)


def test_BUG_unknown_datasheet_is_reported(ds):
    # Stale saved roster / typo: currently skipped everywhere -> "valid, 0 pts".
    r = roster(500, E("c", "captain", is_warlord=True), E("x", "no-such-unit", 5))
    assert "UNKNOWN_DATASHEET" in codes(r, ds)


# ───────────── 2. Warlord ─────────────

def test_empty_roster_reports_no_warlord_only(ds):
    assert codes(roster(2000), ds) == ["NO_WARLORD"]


def test_warlord_on_epic_hero_is_fine(ds):
    # A 1 DP detachment: Gladius (3 DP) is over the Incursion budget.
    r = roster(500, E("a", "marneus-calgar-in-armour-of-antilochus", is_warlord=True),
               detachment="stormlance-task-force")
    assert validate(r, ds) == []


def test_warlord_character_check_applies_to_each_warlord(ds):
    # With multiple Warlords, MULTIPLE_WARLORDS is reported and every nominated
    # Warlord is still checked for the CHARACTER keyword at the point of entry.
    r = roster(2000, E("a", "captain", is_warlord=True),
               E("b", "intercessor-squad", 5, is_warlord=True))
    assert codes(r, ds) == ["MULTIPLE_WARLORDS", "WARLORD_NOT_CHARACTER"]


# ───────────── 3. Rule of Three ─────────────

def test_rule_of_three_exactly_three_is_legal(ds):
    r = roster(2000, E("c", "captain", is_warlord=True),
               *[E(f"t{k}", "terminator-squad", 5) for k in range(3)])
    assert "RULE_OF_THREE" not in codes(r, ds)


def test_rule_of_three_four_captains_fails(ds):
    r = roster(2000, E("c0", "captain", is_warlord=True),
               *[E(f"c{k}", "captain") for k in range(1, 4)])
    assert "RULE_OF_THREE" in codes(r, ds)


def test_rule_of_three_dedicated_transport_exempt(ds):
    r = roster(2000, E("c", "captain", is_warlord=True),
               *[E(f"r{k}", "rhino") for k in range(5)])
    assert "RULE_OF_THREE" not in codes(r, ds)


def test_rule_of_three_is_per_datasheet_not_per_role(ds):
    # 3 Terminator + 3 Hellblaster squads is fine; the cap is per datasheet.
    r = roster(3000, E("c", "captain", is_warlord=True),
               *[E(f"t{k}", "terminator-squad", 5) for k in range(3)],
               *[E(f"h{k}", "hellblaster-squad", 5) for k in range(3)])
    assert "RULE_OF_THREE" not in codes(r, ds)


def test_rule_of_three_violation_has_no_entry_id(ds):
    # UI cannot highlight the offending entries. Suggest attaching entry_id of the 4th.
    r = roster(2000, E("c0", "captain", is_warlord=True),
               *[E(f"c{k}", "captain") for k in range(1, 4)])
    v = next(x for x in validate(r, ds) if x.code == "RULE_OF_THREE")
    assert v.entry_id is None


# ───────────── 4. Epic Heroes ─────────────

def test_three_epic_heroes_report_two_duplicates(ds):
    mc = "marneus-calgar-in-armour-of-antilochus"
    r = roster(2000, E("a", mc, is_warlord=True), E("b", mc), E("c", mc))
    dup = [v for v in validate(r, ds) if v.code == "DUPLICATE_EPIC_HERO"]
    assert [v.entry_id for v in dup] == ["b", "c"]


def test_BUG_epic_hero_cannot_take_enhancement(ds):
    r = roster(500, E("a", "marneus-calgar-in-armour-of-antilochus",
                      is_warlord=True, enhancement="Artificer Armour"))
    assert "ENHANCEMENT_ON_EPIC_HERO" in codes(r, ds)


# ───────────── 5. Enhancements ─────────────

def test_exactly_three_enhancements_is_legal(ds):
    r = roster(2000,
               E("a", "captain", is_warlord=True, enhancement="Artificer Armour"),
               E("b", "captain", enhancement="The Honour Vehement"),
               E("c", "captain", enhancement="Fire Discipline"))
    assert "ENHANCEMENT_CAP_EXCEEDED" not in codes(r, ds)


def test_duplicate_enhancement_fails(ds):
    r = roster(2000,
               E("a", "captain", is_warlord=True, enhancement="Artificer Armour"),
               E("b", "captain", enhancement="Artificer Armour"))
    assert "DUPLICATE_ENHANCEMENT" in codes(r, ds)


def test_BUG_enhancement_must_belong_to_detachment(ds):
    # The existing cap test uses "Bolter Discipline", which is NOT a Gladius
    # enhancement -- it only passes because nothing checks the name.
    r = roster(500, E("a", "captain", is_warlord=True, enhancement="Bolter Discipline"))
    assert "UNKNOWN_ENHANCEMENT" in codes(r, ds)


def test_BUG_enhancement_keyword_restriction_enforced(ds):
    # "Adept of the Codex" lists keyword_restrictions=["Captain"]. NB the plain Captain
    # datasheet has no "Captain" keyword -- match against keywords + faction_keywords + name.
    r = roster(500, E("a", "marneus-calgar-in-armour-of-antilochus", is_warlord=True),
               E("b", "chaplain", enhancement="Adept of the Codex"))
    assert "ENHANCEMENT_RESTRICTED" in codes(r, ds)


# ───────────── 6. Detachment / faction ─────────────

def test_BUG_detachment_must_belong_to_faction(ds):
    r = roster(500, E("a", "captain", is_warlord=True), detachment="cryptek-conclave")
    assert "DETACHMENT_FACTION_MISMATCH" in codes(r, ds)


def test_BUG_nonexistent_detachment_rejected(ds):
    r = roster(500, E("a", "captain", is_warlord=True), detachment="totally-fake")
    assert "UNKNOWN_DETACHMENT" in codes(r, ds)


def test_faction_mismatch_names_each_offender(ds):
    r = roster(2000, E("c", "captain", is_warlord=True),
               E("n1", "necron-warriors", 10), E("n2", "necron-warriors", 10))
    mism = [v.entry_id for v in validate(r, ds) if v.code == "FACTION_MISMATCH"]
    assert mism == ["n1", "n2"]


# ───────────── 7. Battle-size copy and enhancement caps ─────────────

@pytest.mark.parametrize(
    "limit,count,expected_violation",
    [(1000, 2, False), (1000, 3, True), (2000, 3, False), (2000, 4, True)],
)
def test_character_copy_limit_scales_with_battle_size(ds, limit, count, expected_violation):
    entries = [E(f"captain-{index}", "captain", is_warlord=index == 0) for index in range(count)]
    assert ("RULE_OF_THREE" in codes(roster(limit, *entries), ds)) is expected_violation


@pytest.mark.parametrize(
    "limit,count,expected_violation",
    [(1000, 4, False), (1000, 5, True), (2000, 6, False), (2000, 7, True)],
)
def test_battleline_copy_limit_is_double(ds, limit, count, expected_violation):
    entries = [E("captain", "captain", is_warlord=True)] + [
        E(f"intercessors-{index}", "intercessor-squad", 5)
        for index in range(count)
    ]
    assert ("RULE_OF_THREE" in codes(roster(limit, *entries), ds)) is expected_violation


@pytest.mark.parametrize(
    "limit,count,expected_violation",
    [(1000, 2, False), (1000, 3, True), (2000, 4, False), (2000, 5, True)],
)
def test_enhancement_cap_scales_with_battle_size(ds, limit, count, expected_violation):
    entries = [
        E(
            f"captain-{index}",
            "captain",
            is_warlord=index == 0,
            enhancement=f"Enhancement {index}",
        )
        for index in range(count)
    ]
    assert ("ENHANCEMENT_CAP_EXCEEDED" in codes(roster(limit, *entries), ds)) is expected_violation


# ───────────── 8. Leader attachments ─────────────

def test_legal_leader_bodyguard_attachment_passes(ds):
    r = roster(
        2000,
        E("captain", "captain", is_warlord=True, attached_to="intercessors"),
        E("intercessors", "intercessor-squad", 5),
    )
    assert "ILLEGAL_LEADER_ATTACHMENT" not in codes(r, ds)


def test_leader_cannot_attach_to_non_bodyguard(ds):
    r = roster(
        2000,
        E("captain", "captain", is_warlord=True, attached_to="rhino"),
        E("rhino", "rhino"),
    )
    assert "ILLEGAL_LEADER_ATTACHMENT" in codes(r, ds)


def test_unit_cannot_attach_to_itself(ds):
    r = roster(2000, E("captain", "captain", is_warlord=True, attached_to="captain"))
    assert "LEADER_ATTACHMENT_SELF" in codes(r, ds)


def test_leader_attachment_cycle_is_reported(ds):
    r = roster(
        2000,
        E("captain", "captain", is_warlord=True, attached_to="intercessors"),
        E("intercessors", "intercessor-squad", 5, attached_to="captain"),
    )
    assert "LEADER_ATTACHMENT_CYCLE" in codes(r, ds)
