import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
from wh40kdc import Dataset


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"


@dataclass
class Violation:
    code: str
    severity: Severity
    message: str
    entry_id: Optional[str] = None


@dataclass
class WargearSelection:
    name: str
    replaced: list[str] = field(default_factory=list)
    quantity: int = 1


@dataclass
class RosterEntry:
    instance_id: str
    datasheet_id: str
    size: int
    wargear: list[str | WargearSelection] = field(default_factory=list)
    enhancement: Optional[str] = None
    attached_to: Optional[str] = None
    is_warlord: bool = False
    # 11th Edition: each unit belongs to one of the army's detachments.
    assigned_detachment: Optional[str] = None


@dataclass
class Roster:
    faction_id: str
    detachment_id: str
    points_limit: int
    entries: list[RosterEntry] = field(default_factory=list)
    # All selected detachments. Empty means the single detachment_id above.
    detachment_ids: list[str] = field(default_factory=list)
    # The chosen subfaction, such as a Space Marine Chapter ("Salamanders").
    subfaction: Optional[str] = None
    force_disposition: str = "Take and Hold"


DEFAULT_DETACHMENT_POINTS = 3


def selected_detachment_ids(roster: Roster) -> list[str]:
    return list(roster.detachment_ids) or [roster.detachment_id]


def entry_detachment_id(roster: Roster, entry: RosterEntry) -> str:
    """The detachment a unit belongs to; units without a valid one use the first."""
    selected = selected_detachment_ids(roster)
    if entry.assigned_detachment in selected:
        return entry.assigned_detachment
    return selected[0]


def detachment_point_limit(points_limit: int) -> int:
    """Detachment Points allowed: 2 for Incursion (up to 1000 pts), 3 above that."""
    return 2 if points_limit <= 1000 else 3


def detachment_points(detachment: dict) -> int:
    value = detachment.get("detachment_points")
    return (
        value
        if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 3
        else DEFAULT_DETACHMENT_POINTS
    )


def subfaction_faction(ds: Dataset, faction_id: str, subfaction: Optional[str]):
    """Return the dataset faction for a subfaction that has its own detachments.

    Space Marine Chapters are separate factions in the dataset (Salamanders has
    Forgefather's Seekers). Necron Dynasties and Ork Clans are not, so they have none.
    """
    if not subfaction:
        return None
    return next(
        (
            faction for faction in ds.factions
            if faction.id != faction_id and faction.name.casefold() == subfaction.casefold()
        ),
        None,
    )


def _find_detachment(ds: Dataset, detachment_id: str) -> Optional[dict]:
    return next((d for d in ds.detachments if d.get("id") == detachment_id), None)


def _enhancement_cost(roster: Roster, entry: RosterEntry, ds: Dataset) -> int:
    if not entry.enhancement:
        return 0
    det = _find_detachment(ds, entry_detachment_id(roster, entry))
    for eid in (det or {}).get("enhancement_ids", []):
        enh = ds.enhancements.find(eid)
        if enh and enh.get("name") == entry.enhancement:
            return enh.get("cost", 0)
    return 0


def _tier_for(unit, size: int, copies: int):
    """First tier matching model count AND the roster-wide copy count."""
    for tier in unit.points:
        lo, hi = tier["models"], tier.get("models_max", tier["models"])
        cmin = tier.get("unit_count_min") or 1
        cmax = tier.get("unit_count_max")
        if lo <= size <= hi and copies >= cmin and (cmax is None or copies <= cmax):
            return tier
    return None


def _normalized_wargear_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip()


def _selected_wargear(entry: RosterEntry):
    for selection in entry.wargear:
        if isinstance(selection, str):
            name, quantity = selection, 1
        elif isinstance(selection, dict):
            name = selection.get("name", "")
            quantity = selection.get("quantity", 1)
        else:
            name = selection.name
            quantity = selection.quantity
        if not isinstance(name, str) or not name.strip():
            continue
        if not isinstance(quantity, int) or quantity < 1:
            continue
        for item_name in name.split(" + "):
            yield item_name.strip(), quantity


def _wargear_budget_names(ds: Dataset, item_ids: list[str]) -> tuple[set[str], str]:
    names = set()
    display_names = []
    for item_id in item_ids:
        names.add(_normalized_wargear_name(item_id.replace("-", " ")))
        item = ds.weapons.find(item_id)
        if item is None:
            item = ds.wargear.find(item_id)
        item_name = getattr(item, "name", None) if item else None
        if isinstance(item_name, str):
            names.add(_normalized_wargear_name(item_name))
            display_names.append(item_name)
        else:
            display_names.append(item_id.replace("-", " "))
    return names, ", ".join(display_names)


def _wargear_budget_violations(entry: RosterEntry, unit, ds: Dataset) -> list[Violation]:
    budgets = unit.raw.get("wargear_budgets", []) if hasattr(unit, "raw") else []
    if not isinstance(budgets, list):
        return []

    selected = [
        (_normalized_wargear_name(name), quantity)
        for name, quantity in _selected_wargear(entry)
    ]
    violations = []
    for budget in budgets:
        if not isinstance(budget, dict):
            continue
        item_ids = budget.get("items")
        count = budget.get("count")
        per_models = budget.get("per_models", 0)
        if (
            not isinstance(item_ids, list)
            or not item_ids
            or not isinstance(count, int)
            or count < 0
            or not isinstance(per_models, int)
        ):
            continue

        names, display_names = _wargear_budget_names(ds, item_ids)
        selected_count = sum(
            quantity for name, quantity in selected if name in names
        )
        limit = count if per_models <= 0 else count * entry.size // per_models
        if selected_count > limit:
            violations.append(Violation(
                "WARGEAR_LIMIT_EXCEEDED",
                Severity.ERROR,
                f"{unit.name} may take at most {limit} of {display_names} at "
                f"{entry.size} models (found {selected_count}).",
                entry.instance_id,
            ))
    return violations


def _battle_size_limits(points_limit: int) -> tuple[str, int, int]:
    if points_limit <= 1000:
        return "Incursion", 2, 2
    if points_limit <= 2000:
        return "Strike Force", 3, 4
    return "Onslaught", 3, 4


def compute_points(roster: Roster, ds: Dataset) -> int:
    copies: dict[str, int] = {}
    for e in roster.entries:
        copies[e.datasheet_id] = copies.get(e.datasheet_id, 0) + 1
    total = 0
    for entry in roster.entries:
        unit = ds.units.find(entry.datasheet_id)
        if unit is None:
            continue
        tier = _tier_for(unit, entry.size, copies[entry.datasheet_id])
        if tier is None:
            # Invalid unit size: do not price it from the nearest tier.
            # validate() reports INVALID_UNIT_SIZE for this entry instead, and
            # pricing it here would hide that violation from the points readout.
            continue
        if tier:
            total += tier["cost"]
        total += _enhancement_cost(roster, entry, ds)
    return total


def validate(roster: Roster, ds: Dataset) -> list[Violation]:
    violations: list[Violation] = []
    battle_size, copy_limit, enhancement_limit = _battle_size_limits(roster.points_limit)

    # Rule 1: points limit
    total = compute_points(roster, ds)
    if total > roster.points_limit:
        violations.append(Violation(
            code="POINTS_EXCEEDED",
            severity=Severity.ERROR,
            message=f"Roster is {total} pts, limit is {roster.points_limit} "
                    f"({total - roster.points_limit} pts over)",
        ))

    # Rule 2 & 3: exactly one Warlord (and must be a Character)
    warlords = [e for e in roster.entries if e.is_warlord]
    if len(warlords) == 0:
        violations.append(Violation(
            code="NO_WARLORD",
            severity=Severity.ERROR,
            message="Roster must nominate exactly one Warlord, but none was nominated",
        ))
    elif len(warlords) > 1:
        violations.append(Violation(
            code="MULTIPLE_WARLORDS",
            severity=Severity.ERROR,
            message=f"Roster must have exactly one Warlord, but {len(warlords)} were nominated",
            entry_id=warlords[1].instance_id,
        ))
    elif len(warlords) > 1:
        violations.append(Violation(
            code="MULTIPLE_WARLORDS",
            severity=Severity.ERROR,
            message=f"Roster must have exactly one Warlord, but {len(warlords)} were nominated",
            entry_id=warlords[1].instance_id,
        ))

    # A Warlord must be a CHARACTER: check at the point of entry for every
    # nominated Warlord, so the violation is reported even when the roster
    # nominates more than one (the count errors above do not suppress it).
    for warlord_entry in warlords:
        unit = ds.units.find(warlord_entry.datasheet_id)
        if unit:
            keywords = [k.upper() for k in unit.keywords]
            if "CHARACTER" not in keywords:
                violations.append(Violation(
                    code="WARLORD_NOT_CHARACTER",
                    severity=Severity.ERROR,
                    message=f"{unit.name} cannot be the Warlord because it lacks the CHARACTER keyword.",
                    entry_id=warlord_entry.instance_id,
                ))

    # Rule 4: Duplicate EPIC HEROES
    epic_heroes_seen = set()
    for entry in roster.entries:
        unit = ds.units.find(entry.datasheet_id)
        if unit:
            keywords = [k.upper() for k in unit.keywords]
            if "EPIC HERO" in keywords:
                if entry.datasheet_id in epic_heroes_seen:
                    violations.append(Violation(
                        code="DUPLICATE_EPIC_HERO",
                        severity=Severity.ERROR,
                        message=f"{unit.name} is an EPIC HERO and can only be taken once.",
                        entry_id=entry.instance_id,
                    ))
                else:
                    epic_heroes_seen.add(entry.datasheet_id)

    # Rule 5: Invalid Unit Size
    for entry in roster.entries:
        unit = ds.units.find(entry.datasheet_id)
        if unit:
            valid_size = any(
                tier["models"] <= entry.size <= tier.get("models_max", tier["models"])
                for tier in unit.points
            )
            if not valid_size:
                violations.append(Violation(
                    code="INVALID_UNIT_SIZE",
                    severity=Severity.ERROR,
                    message=f"{unit.name} cannot be taken in a squad of {entry.size} models.",
                    entry_id=entry.instance_id,
                ))
            violations.extend(_wargear_budget_violations(entry, unit, ds))

    # Rule 6: battle-size datasheet limits
    datasheet_counts = {}
    for entry in roster.entries:
        datasheet_counts[entry.datasheet_id] = datasheet_counts.get(entry.datasheet_id, 0) + 1

    for datasheet_id, count in datasheet_counts.items():
        unit = ds.units.find(datasheet_id)
        if unit:
            keywords = {keyword.upper() for keyword in unit.keywords}
            unit_limit = copy_limit * (2 if "BATTLELINE" in keywords else 1)
            if count > unit_limit and "DEDICATED TRANSPORT" not in keywords:
                violations.append(Violation(
                    code="RULE_OF_THREE",
                    severity=Severity.ERROR,
                    message=(
                        f"{battle_size} allows at most {unit_limit} copies of "
                        f"{unit.name} (found {count})."
                    ),
                ))

    # Rule 7: Enhancements
    enhancements_count = 0

    for entry in roster.entries:
        if entry.enhancement:
            enhancements_count += 1
            unit = ds.units.find(entry.datasheet_id)
            if unit:
                keywords = [k.upper() for k in unit.keywords]
                if "CHARACTER" not in keywords:
                    violations.append(Violation(
                        code="ENHANCEMENT_ON_NON_CHARACTER",
                        severity=Severity.ERROR,
                        message=f"{unit.name} cannot take an enhancement because it lacks the CHARACTER keyword.",
                        entry_id=entry.instance_id,
                    ))

    if enhancements_count > enhancement_limit:
        violations.append(Violation(
            code="ENHANCEMENT_CAP_EXCEEDED",
            severity=Severity.ERROR,
            message=(
                f"{battle_size} allows at most {enhancement_limit} enhancements; "
                f"roster has {enhancements_count}."
            ),
        ))

    # Rule 8: Faction Mismatch
    for entry in roster.entries:
        unit = ds.units.find(entry.datasheet_id)
        if unit:
            if unit.faction_id != roster.faction_id:
                violations.append(Violation(
                    code="FACTION_MISMATCH",
                    severity=Severity.ERROR,
                    message=f"{unit.name} belongs to {unit.faction_id}, not {roster.faction_id}.",
                    entry_id=entry.instance_id,
                ))

    # Rule 9: Duplicate Enhancements
    seen_enhancements = set()
    for entry in roster.entries:
        if entry.enhancement:
            if entry.enhancement in seen_enhancements:
                violations.append(Violation(
                    code="DUPLICATE_ENHANCEMENT",
                    severity=Severity.ERROR,
                    message=f"Cannot take the enhancement '{entry.enhancement}' multiple times.",
                    entry_id=entry.instance_id,
                ))
            else:
                seen_enhancements.add(entry.enhancement)

    # Rule 10: unknown datasheets (stale save / typo) must not silently cost 0
    for entry in roster.entries:
        if ds.units.find(entry.datasheet_id) is None:
            violations.append(Violation("UNKNOWN_DATASHEET", Severity.ERROR,
                f"Unknown unit '{entry.datasheet_id}'.", entry.instance_id))

    # Rule 11: leader attachments must target a legal bodyguard and be acyclic.
    entries_by_id = {entry.instance_id: entry for entry in roster.entries}
    for entry in roster.entries:
        if not entry.attached_to:
            continue
        if entry.attached_to == entry.instance_id:
            violations.append(Violation(
                "LEADER_ATTACHMENT_SELF",
                Severity.ERROR,
                "A unit cannot attach to itself.",
                entry.instance_id,
            ))
            continue

        target = entries_by_id.get(entry.attached_to)
        if target is None:
            violations.append(Violation(
                "LEADER_ATTACHMENT_TARGET_NOT_FOUND",
                Severity.ERROR,
                f"Attached unit '{entry.attached_to}' is not in the roster.",
                entry.instance_id,
            ))
            continue

        leader = ds.units.find(entry.datasheet_id)
        target_unit = ds.units.find(target.datasheet_id)
        if leader is None or target_unit is None:
            continue

        legal_bodyguard_ids = {
            bodyguard.id for bodyguard in ds.bodyguards_attachable_from(leader.id)
        }
        if target_unit.id not in legal_bodyguard_ids:
            violations.append(Violation(
                "ILLEGAL_LEADER_ATTACHMENT",
                Severity.ERROR,
                f"{leader.name} cannot attach to {target_unit.name}.",
                entry.instance_id,
            ))

    completed_attachment_paths = set()
    for entry in roster.entries:
        path = []
        path_positions = {}
        current = entry
        while current is not None and current.instance_id not in completed_attachment_paths:
            if current.instance_id in path_positions:
                cycle = path[path_positions[current.instance_id]:]
                if len(cycle) > 1:
                    violations.append(Violation(
                        "LEADER_ATTACHMENT_CYCLE",
                        Severity.ERROR,
                        "Leader attachments cannot create a cycle.",
                        current.instance_id,
                    ))
                break
            path_positions[current.instance_id] = len(path)
            path.append(current)
            current = entries_by_id.get(current.attached_to) if current.attached_to else None
        completed_attachment_paths.update(item.instance_id for item in path)

    # Rule 12: every detachment must exist and belong to the army's faction or subfaction
    chapter = subfaction_faction(ds, roster.faction_id, roster.subfaction)
    allowed_faction_ids = {roster.faction_id} | ({chapter.id} if chapter else set())
    detachments: dict[str, dict] = {}
    selected_ids = [
        detachment_id for detachment_id in selected_detachment_ids(roster)
        if detachment_id and detachment_id != "none"
    ]
    if not selected_ids:
        violations.append(Violation("NO_DETACHMENT", Severity.ERROR,
            "Select at least one detachment."))
    for detachment_id in selected_ids:
        det = _find_detachment(ds, detachment_id)
        if det is None:
            violations.append(Violation("UNKNOWN_DETACHMENT", Severity.ERROR,
                f"Unknown detachment '{detachment_id}'."))
        elif detachment_id in detachments:
            violations.append(Violation("DUPLICATE_DETACHMENT", Severity.ERROR,
                f"{det.get('name')} can only be selected once."))
        elif det.get("faction_id") not in allowed_faction_ids:
            violations.append(Violation("DETACHMENT_FACTION_MISMATCH", Severity.ERROR,
                f"{det.get('name')} is not a {roster.subfaction or roster.faction_id} detachment."))
        else:
            detachments[detachment_id] = det

    # Rule 14: the detachments' Detachment Points must fit the battle size
    used_points = sum(detachment_points(det) for det in detachments.values())
    point_limit = detachment_point_limit(roster.points_limit)
    if used_points > point_limit:
        violations.append(Violation("DETACHMENT_POINTS_EXCEEDED", Severity.ERROR,
            f"{battle_size} allows {point_limit} Detachment Points; "
            f"the selected detachments cost {used_points}."))

    # Rule 15: a subfaction detachment (e.g. Forgefather's Seekers) needs an army of that
    # subfaction. Generic units carry only the parent faction keyword and take on the
    # Chapter keyword, so only units of a different subfaction are refused.
    parent = next((faction for faction in ds.factions if faction.id == roster.faction_id), None)
    generic_keywords = {"imperium", (parent.name if parent else roster.faction_id).casefold()}
    factions_by_id = {faction.id: faction for faction in ds.factions}
    for det in detachments.values():
        owner = factions_by_id.get(det.get("faction_id"))
        if owner is None or det.get("faction_id") == roster.faction_id:
            continue
        for entry in roster.entries:
            unit = ds.units.find(entry.datasheet_id)
            if unit is None:
                continue
            keywords = {keyword.casefold() for keyword in unit.faction_keywords}
            if owner.name.casefold() in keywords or keywords <= generic_keywords:
                continue
            violations.append(Violation("SUBFACTION_MISMATCH", Severity.ERROR,
                f"{unit.name} is not a {owner.name} unit, but {det.get('name')} "
                f"requires every unit to be {owner.name}.", entry.instance_id))

    # Rule 12b: an enhancement must come from its unit's own detachment, and be eligible
    for entry in roster.entries:
        if not entry.enhancement:
            continue
        det = detachments.get(entry_detachment_id(roster, entry))
        if det is None:
            continue
        by_name = {}
        for eid in det.get("enhancement_ids", []):
            enh = ds.enhancements.find(eid)
            if enh:
                by_name[enh["name"]] = enh
        unit = ds.units.find(entry.datasheet_id)
        enh = by_name.get(entry.enhancement)
        if enh is None:
            violations.append(Violation("UNKNOWN_ENHANCEMENT", Severity.ERROR,
                f"'{entry.enhancement}' is not an enhancement of {det['name']}.", entry.instance_id))
        elif unit is not None:
            have = {k.upper() for k in unit.keywords} | {k.upper() for k in unit.faction_keywords} | {unit.name.upper()}
            need = {k.upper() for k in enh.get("keyword_restrictions", [])}
            if need and not (need & have):
                violations.append(Violation("ENHANCEMENT_RESTRICTED", Severity.ERROR,
                    f"{unit.name} is not eligible for {enh['name']}.", entry.instance_id))

    # Rule 13: Epic Heroes cannot take enhancements
    for entry in roster.entries:
        unit = ds.units.find(entry.datasheet_id)
        if entry.enhancement and unit and "EPIC HERO" in [k.upper() for k in unit.keywords]:
            violations.append(Violation("ENHANCEMENT_ON_EPIC_HERO", Severity.ERROR,
                f"{unit.name} is an EPIC HERO and cannot take an enhancement.", entry.instance_id))

    return violations