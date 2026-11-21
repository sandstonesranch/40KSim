import json
from dataclasses import asdict
from .validator import Roster, RosterEntry, WargearSelection


def save_roster(roster: Roster, filepath: str) -> None:
    """Saves a Roster object to a JSON file."""
    with open(filepath, "w") as f:
        data = asdict(roster)
        data["detachments"] = data.pop("detachment_ids")
        json.dump(data, f, indent=2)


def load_roster(filepath: str) -> Roster:
    """Loads a Roster object from a JSON file."""
    with open(filepath, "r") as f:
        data = json.load(f)

    entries = []
    for entry_data in data.get("entries", []):
        entry_data = dict(entry_data)
        entry_data["wargear"] = [
            WargearSelection(**selection)
            if isinstance(selection, dict) and isinstance(selection.get("name"), str)
            else selection
            for selection in entry_data.get("wargear", [])
        ]
        entries.append(RosterEntry(**entry_data))

    # Reconstruct the main Roster dataclass
    return Roster(
        faction_id=data["faction_id"],
        detachment_id=data["detachment_id"],
        points_limit=data["points_limit"],
        entries=entries,
        detachment_ids=data.get("detachments", data.get("detachment_ids", [])),
        subfaction=data.get("subfaction"),
        force_disposition=data.get("force_disposition", "Take and Hold"),
    )
