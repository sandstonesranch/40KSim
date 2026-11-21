from roster_creator.storage import load_roster, save_roster
import json

from roster_creator.validator import Roster, RosterEntry, WargearSelection


def test_save_and_load_roster_round_trip(tmp_path):
    roster = Roster(
        faction_id="adeptus-astartes",
        detachment_id="gladius-task-force",
        points_limit=1000,
        detachment_ids=["gladius-task-force", "librarius-conclave"],
        subfaction="Salamanders",
        force_disposition="Reconnaissance",
        entries=[
            RosterEntry(
                instance_id="a1",
                datasheet_id="Captain",
                size=1,
                wargear=[WargearSelection(name="Power Fist", quantity=1)],
                enhancement="Artificer Armour",
                is_warlord=True,
                assigned_detachment="librarius-conclave",
            ),
        ],
    )
    filepath = tmp_path / "roster.json"

    save_roster(roster, str(filepath))

    saved_data = json.loads(filepath.read_text())
    assert saved_data["detachments"] == roster.detachment_ids
    assert saved_data["force_disposition"] == "Reconnaissance"
    assert saved_data["entries"][0]["assigned_detachment"] == "librarius-conclave"
    assert load_roster(str(filepath)) == roster
