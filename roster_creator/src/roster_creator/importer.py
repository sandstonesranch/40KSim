from typing import Any

from .validator import Roster, RosterEntry, WargearSelection


def _import_wargear(wargear: list[Any]) -> list[str | WargearSelection]:
    selections = []
    for selection in wargear:
        if isinstance(selection, str):
            selections.append(selection)
        elif isinstance(selection, dict) and isinstance(selection.get("name"), str):
            replaced = selection.get("replaced", [])
            quantity = selection.get("quantity", 1)
            if (
                not isinstance(replaced, list)
                or any(not isinstance(name, str) for name in replaced)
                or not isinstance(quantity, int)
                or isinstance(quantity, bool)
                or quantity < 1
            ):
                raise ValueError(f"Invalid wargear selection: {selection!r}")
            selections.append(WargearSelection(
                name=selection["name"],
                replaced=replaced,
                quantity=quantity,
            ))
        else:
            raise ValueError(f"Invalid wargear selection: {selection!r}")
    return selections


def import_simple_list(data: dict) -> Roster:
    """
    Converts a simple dictionary (simulating a NewRecruit file)
    into our internal Roster object.
    """
    detachments = data.get("detachments")
    if detachments is None:
        detachments = [data.get("detachment", "gladius-task-force")]
    if not isinstance(detachments, list) or any(
        not isinstance(detachment, str) or not detachment
        for detachment in detachments
    ):
        raise ValueError("detachments must be a list of non-empty strings")

    entries = []
    for i, unit_data in enumerate(data.get("units", [])):
        wargear = unit_data.get("wargear", [])
        if not isinstance(wargear, list):
            raise ValueError(f"Unit {i} wargear must be a list")
        entry = RosterEntry(
            instance_id=f"imported-{i}",
            datasheet_id=unit_data["name"],
            size=unit_data.get("size", 1),
            wargear=_import_wargear(wargear),
            is_warlord=unit_data.get("is_warlord", False),
            enhancement=unit_data.get("enhancement", None),
            assigned_detachment=unit_data.get("assigned_detachment"),
        )
        entries.append(entry)

    return Roster(
        faction_id=data.get("faction", "adeptus-astartes"),
        detachment_id=detachments[0] if detachments else data.get(
            "detachment", "gladius-task-force"
        ),
        points_limit=data.get("points_limit", 2000),
        entries=entries,
        detachment_ids=detachments,
        subfaction=data.get("subfaction"),
    )
