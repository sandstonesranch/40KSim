import pytest
from wh40kdc import Dataset
from roster_creator.importer import import_simple_list
from roster_creator.validator import WargearSelection, validate


@pytest.fixture(scope="module")
def ds():
    return Dataset.embedded()


def test_import_from_external_json(ds):
    # Simulate a JSON file a user might upload
    mock_json_data = {
        "faction": "adeptus-astartes",
        # 1 DP: Gladius Task Force (3 DP) is over the 2 DP an Incursion allows.
        "detachment": "stormlance-task-force",
        "points_limit": 1000,
        "units": [
            {"name": "Captain", "size": 1, "is_warlord": True},
            {"name": "Intercessor Squad", "size": 5},
            {"name": "Terminator Squad", "size": 5},
        ],
    }

    roster = import_simple_list(mock_json_data)

    assert len(roster.entries) == 3
    assert roster.entries[0].datasheet_id == "Captain"
    assert roster.entries[1].size == 5

    violations = validate(roster, ds)
    assert len(violations) == 0


def test_import_preserves_multiple_detachments_and_unit_assignments():
    roster = import_simple_list({
        "faction": "adeptus-astartes",
        "subfaction": "Salamanders",
        "detachments": ["stormlance-task-force", "forgefathers-seekers"],
        "points_limit": 2000,
        "units": [{
            "name": "Captain",
            "size": 1,
            "assigned_detachment": "forgefathers-seekers",
            "wargear": [{"name": "Power Fist", "replaced": ["Bolt Pistol"], "quantity": 1}],
        }],
    })

    assert roster.detachment_ids == ["stormlance-task-force", "forgefathers-seekers"]
    assert roster.entries[0].assigned_detachment == "forgefathers-seekers"
    assert roster.entries[0].wargear == [
        WargearSelection(name="Power Fist", replaced=["Bolt Pistol"], quantity=1)
    ]
