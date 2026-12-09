"""11th Edition detachments: Detachment Points, subfaction detachments, per-unit detachments."""
import asyncio
import pytest
from wh40kdc import Dataset

from roster_creator.api import (
    EntryData,
    RosterData,
    get_detachment_details,
    get_detachments,
    validate_roster,
)
from roster_creator.validator import Roster, RosterEntry, validate


@pytest.fixture(scope="module")
def ds():
    return Dataset.embedded()


def salamanders(*entries, detachments=("forgefathers-seekers",), points=2000, subfaction="Salamanders") -> Roster:
    return Roster(
        faction_id="adeptus-astartes",
        detachment_id=detachments[0],
        points_limit=points,
        entries=list(entries),
        detachment_ids=list(detachments),
        subfaction=subfaction,
    )


def E(iid, datasheet, size=1, **kw):
    return RosterEntry(instance_id=iid, datasheet_id=datasheet, size=size, **kw)


WARLORD = E("warlord", "captain", is_warlord=True)


def codes(roster, ds):
    return [violation.code for violation in validate(roster, ds)]


class TestDetachmentList:
    def test_chapter_detachments_are_listed_separately(self):
        body = get_detachments(faction_id="adeptus-astartes|Salamanders")

        assert body["faction_name"] == "Adeptus Astartes"
        assert body["subfaction"] == "Salamanders"
        assert [d["name"] for d in body["subfaction_detachments"]] == ["Forgefather’s Seekers"]
        assert "Gladius Task Force" in [d["name"] for d in body["generic_detachments"]]

    def test_generic_detachments_are_not_repeated_in_the_chapter_list(self):
        body = get_detachments(faction_id="adeptus-astartes|Salamanders")

        generic = {d["name"] for d in body["generic_detachments"]}
        assert not generic & {d["name"] for d in body["subfaction_detachments"]}
        assert all(d["id"] for d in body["generic_detachments"])

    def test_detachment_points_come_from_the_data(self):
        body = get_detachments(faction_id="adeptus-astartes|Salamanders")
        by_name = {d["name"]: d["detachment_points"] for d in body["generic_detachments"] + body["subfaction_detachments"]}

        assert by_name["Gladius Task Force"] == 3
        assert by_name["Forgefather’s Seekers"] == 2

    def test_subfaction_can_be_sent_as_its_own_parameter(self):
        body = get_detachments(faction_id="adeptus-astartes", subfaction="Salamanders")

        assert [d["id"] for d in body["subfaction_detachments"]] == ["forgefathers-seekers"]

    def test_lists_are_sorted_by_name(self):
        names = [d["name"] for d in get_detachments(faction_id="adeptus-astartes")["generic_detachments"]]

        assert names == sorted(names)

    @pytest.mark.parametrize("faction", ["necrons", "necrons|Sautekh"])
    def test_factions_without_subfaction_detachments_are_all_generic(self, faction):
        body = get_detachments(faction_id=faction)

        assert body["generic_detachments"]
        assert body["subfaction_detachments"] == []

    def test_sautekh_keeps_necron_detachments_available(self):
        necrons = get_detachments(faction_id="necrons")
        sautekh = get_detachments(faction_id="necrons|Sautekh")

        assert [d["id"] for d in sautekh["generic_detachments"]] == [
            d["id"] for d in necrons["generic_detachments"]
        ]
        assert sautekh["subfaction_detachments"] == []

    def test_every_dataset_detachment_has_a_valid_point_cost(self, ds):
        for detachment in ds.detachments:
            assert detachment.get("detachment_points") in {1, 2, 3}, detachment.get("id")

    def test_no_chapter_means_no_chapter_detachments(self):
        assert get_detachments(faction_id="adeptus-astartes")["subfaction_detachments"] == []

    @pytest.mark.parametrize("points, limit", [(500, 2), (1000, 2), (2000, 3)])
    def test_budget_follows_the_battle_size(self, points, limit):
        assert get_detachments(faction_id="necrons", points_limit=points)["detachment_point_limit"] == limit


class TestDetachmentPoints:
    def test_detachments_within_the_budget_are_legal(self, ds):
        # Forgefather's Seekers (2) + Stormlance Task Force (1) = 3 DP at 2000 pts.
        roster = salamanders(WARLORD, detachments=("forgefathers-seekers", "stormlance-task-force"))

        assert codes(roster, ds) == []

    def test_going_over_the_budget_is_an_error(self, ds):
        roster = salamanders(WARLORD, detachments=("forgefathers-seekers", "gladius-task-force"))

        assert "DETACHMENT_POINTS_EXCEEDED" in codes(roster, ds)

    def test_incursion_allows_two_detachment_points(self, ds):
        roster = salamanders(WARLORD, detachments=("gladius-task-force",), points=1000)

        assert codes(roster, ds) == ["DETACHMENT_POINTS_EXCEEDED"]

    def test_an_army_needs_a_detachment(self, ds):
        roster = Roster(faction_id="adeptus-astartes", detachment_id="none", points_limit=2000, entries=[WARLORD])

        assert codes(roster, ds) == ["NO_DETACHMENT"]

    def test_a_detachment_cannot_be_taken_twice(self, ds):
        roster = salamanders(WARLORD, detachments=("stormlance-task-force", "stormlance-task-force"))

        assert "DUPLICATE_DETACHMENT" in codes(roster, ds)


class TestSubfactionDetachments:
    def test_generic_and_chapter_units_can_join_a_chapter_army(self, ds):
        roster = salamanders(WARLORD, E("squad", "intercessor-squad", size=5), E("hero", "adrax-agatone"))

        assert codes(roster, ds) == []

    def test_a_different_chapters_unit_is_refused(self, ds):
        roster = salamanders(WARLORD, E("priest", "sanguinary-priest"))

        violations = [v for v in validate(roster, ds) if v.code == "SUBFACTION_MISMATCH"]
        assert [v.entry_id for v in violations] == ["priest"]
        assert "Salamanders" in violations[0].message

    def test_chapter_detachment_needs_that_chapter(self, ds):
        assert "DETACHMENT_FACTION_MISMATCH" in codes(salamanders(WARLORD, subfaction=None), ds)
        assert "DETACHMENT_FACTION_MISMATCH" in codes(salamanders(WARLORD, subfaction="Blood Angels"), ds)

    def test_other_chapter_units_are_fine_without_a_chapter_detachment(self, ds):
        roster = salamanders(WARLORD, E("priest", "sanguinary-priest"), detachments=("stormlance-task-force",))

        assert "SUBFACTION_MISMATCH" not in codes(roster, ds)


class TestEnhancementsFollowTheUnitsDetachment:
    def test_enhancement_from_the_units_own_detachment(self, ds):
        roster = salamanders(
            E("warlord", "captain", is_warlord=True, enhancement="Immolator",
              assigned_detachment="forgefathers-seekers"),
            detachments=("stormlance-task-force", "forgefathers-seekers"),
        )

        assert codes(roster, ds) == []

    def test_enhancement_from_another_detachment_is_refused(self, ds):
        roster = salamanders(
            E("warlord", "captain", is_warlord=True, enhancement="Immolator",
              assigned_detachment="stormlance-task-force"),
            detachments=("stormlance-task-force", "forgefathers-seekers"),
        )

        assert codes(roster, ds) == ["UNKNOWN_ENHANCEMENT"]

    def test_unassigned_units_use_the_first_detachment(self, ds):
        roster = salamanders(
            E("warlord", "captain", is_warlord=True, enhancement="Immolator"),
            detachments=("forgefathers-seekers", "stormlance-task-force"),
        )

        assert codes(roster, ds) == []


def test_validate_endpoint_reads_detachments_and_subfaction():
    body = validate_roster(RosterData(
        faction_id="adeptus-astartes",
        subfaction="Salamanders",
        detachment_id="stormlance-task-force",
        detachments=["stormlance-task-force", "forgefathers-seekers"],
        points_limit=2000,
        entries=[EntryData(
            instance_id="warlord", datasheet_id="captain", size=1, is_warlord=True,
            enhancement="Immolator", assigned_detachment="forgefathers-seekers",
        )],
    ))

    assert body["violations"] == []


def test_validate_endpoint_checks_submitted_wargear_quantities():
    body = validate_roster(RosterData(
        faction_id="deathwatch",
        detachment_id="deathwatch-support",
        points_limit=2000,
        entries=[EntryData(
            instance_id="veterans",
            datasheet_id="deathwatch-veterans",
            size=5,
            wargear=[{"name": "Heavy Thunder Hammer", "quantity": 3}],
        )],
    ))

    assert any(
        violation["code"] == "WARGEAR_LIMIT_EXCEEDED"
        for violation in body["violations"]
    )


def test_validate_endpoint_returns_mfm_points_breakdown_by_entry():
    body = validate_roster(RosterData(
        faction_id="adeptus-astartes",
        detachment_id="stormlance-task-force",
        points_limit=1000,
        entries=[
            EntryData(instance_id=f"rhino-{index}", datasheet_id="rhino", size=1)
            for index in range(4)
        ],
    ))

    assert body["points_total"] == 320
    assert body["points_by_entry"] == {f"rhino-{index}": 80 for index in range(4)}


def test_field_manual_uses_the_selected_detachment_rule_name(monkeypatch):
    from wh40kdc import describe_ability
    from roster_creator import api

    monkeypatch.setattr("roster_creator.api.call_40k_tool", lambda *args, **kwargs: None)
    body = asyncio.run(get_detachment_details("forgefathers-seekers"))
    detachment = next(item for item in api.ds.detachments if item["id"] == "forgefathers-seekers")
    ability = api.ds.abilities.find(detachment["detachment_rule_id"])

    assert body["army_rule"]["name"] == "Combat Doctrines"
    assert body["rules"][0]["name"] == ability.name
    assert body["rules"][0]["description"] == describe_ability(ability.raw)
    assert body["rules"][0]["source"] == "40kdc-ability-dsl"
