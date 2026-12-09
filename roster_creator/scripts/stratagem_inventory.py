"""Inventory + coverage map of every detachment stratagem in the wh40kdc dataset.

Run from the roster_creator/ directory:

    venv/Scripts/python.exe scripts/stratagem_inventory.py

Writes (relative to the repo root):
    docs/stratagems/inventory.json   one entry per detachment stratagem
    docs/stratagems/coverage.md      totals, effect-node-type table, examples, priority map

Read-only with respect to engine/API code: it only imports the dataset through
roster_creator.api (ds) and reads client/src/pages/GameBoard.tsx and
engine/state.py as text.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

ROSTER_CREATOR = Path(__file__).resolve().parents[1]
REPO = ROSTER_CREATOR.parent
sys.path.insert(0, str(ROSTER_CREATOR / "src"))

from roster_creator import api  # noqa: E402

ds = api.ds

OUT_DIR = REPO / "docs" / "stratagems"
GAMEBOARD = REPO / "client" / "src" / "pages" / "GameBoard.tsx"
STATE_PY = ROSTER_CREATOR / "src" / "roster_creator" / "engine" / "state.py"

# Task definition of "simple" effect node types.
SIMPLE_TYPES = {
    "stat-modifier", "roll-modifier", "re-roll", "weapon-ability-grant",
    "keyword-grant", "feel-no-pain", "invulnerable-save", "conditional",
    "sequence", "select-units", "no-effect",
}

# Keys of an effect node whose values are themselves effect nodes. Everything else
# that carries a "type" (condition / eligibility / operands / ends_when /
# target_condition / weapons filters / modifier) is a predicate or parameter, not
# an effect node, and is deliberately not counted.
EFFECT_CHILD_KEYS = ("effect", "steps", "options", "on_success", "on_failure", "else", "then",
                     "applies", "outcomes")  # designate-target.applies.effect, dice-table.outcomes[].effect
PREDICATE_KEYS = {"condition", "operands", "eligibility", "ends_when", "target_condition",
                  "weapons", "modifier", "parameters", "filter", "selector", "select", "trigger"}


def walk_effect(node, out: list, unknown_keys: collections.Counter, path: str = "effect"):
    """Collect every effect node (dict with a string `type`) reachable via effect child keys."""
    if isinstance(node, list):
        for item in node:
            walk_effect(item, out, unknown_keys, path)
        return
    if not isinstance(node, dict):
        return
    t = node.get("type")
    if isinstance(t, str):
        out.append(node)
    for key, value in node.items():
        if key in EFFECT_CHILD_KEYS:
            walk_effect(value, out, unknown_keys, f"{path}.{key}")
        elif key not in PREDICATE_KEYS and _contains_typed_dict(value):
            # A typed child under a key we do not classify: surface it in the report
            # instead of silently ignoring it.
            unknown_keys[(t, key)] += 1


def _contains_typed_dict(value) -> bool:
    if isinstance(value, dict):
        return isinstance(value.get("type"), str) or any(_contains_typed_dict(v) for v in value.values())
    if isinstance(value, list):
        return any(_contains_typed_dict(v) for v in value)
    return False


def compact(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def pretty(obj) -> str:
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False)


def main() -> None:
    abilities = ds.abilities
    detachments_by_key: dict[tuple[str, str], dict] = {}
    for d in ds.detachments:
        detachments_by_key[(d.get("faction_id", ""), d["id"])] = d
    factions = {f.raw["id"]: f.raw for f in ds.factions}

    entries: list[dict] = []
    node_examples: dict[str, list[tuple[int, str, dict]]] = collections.defaultdict(list)
    node_occurrences: collections.Counter = collections.Counter()
    unknown_keys: collections.Counter = collections.Counter()
    faction_mismatch = 0

    detachment_stratagems = [s for s in ds.stratagems if s.get("category") == "detachment" or s.get("detachment_id")]
    for s in detachment_stratagems:
        ab = abilities.get(s["ability_id"])
        raw = ab.raw if ab is not None else {}
        faction_id = raw.get("faction_id")
        det_id = s.get("detachment_id")
        det = detachments_by_key.get((faction_id, det_id))
        if det is None:
            # Fall back to the detachment that lists this stratagem id.
            det = next((d for d in ds.detachments if d["id"] == det_id and s["id"] in d.get("stratagem_ids", [])), None)
            if det is not None:
                faction_mismatch += 1  # keep the ability's faction_id; only borrow the detachment name
        nodes: list[dict] = []
        walk_effect(raw.get("effect"), nodes, unknown_keys)
        types = sorted({n["type"] for n in nodes})
        for n in nodes:
            node_occurrences[n["type"]] += 1
        for t in types:
            first = next(n for n in nodes if n["type"] == t)
            node_examples[t].append((len(compact(first)), s["id"], first))
        entries.append({
            "id": s["id"],
            "name": s.get("name"),
            "faction_id": faction_id,
            "detachment_id": det_id,
            "detachment_name": det.get("name") if det else None,
            "cp_cost": s.get("cp_cost"),
            "phases": s.get("phases"),
            "player_turn": s.get("player_turn"),
            "timing": s.get("timing"),
            "strategem_type": s.get("type"),
            "applies_to": raw.get("applies_to"),
            "scope": raw.get("scope"),
            "ability_id": s.get("ability_id"),
            "effect_node_types": types,
            "effect_node_count": len(nodes),
            "simple_only": bool(types) and set(types) <= SIMPLE_TYPES,
            "non_simple_types": sorted(set(types) - SIMPLE_TYPES),
            "community_notes": raw.get("community_notes"),
        })
    for e in entries:  # fix spelling of key kept consistent with the task wording
        e["stratagem_type"] = e.pop("strategem_type")

    entries.sort(key=lambda e: (e["faction_id"] or "", e["detachment_id"] or "", e["id"]))

    # ---- priority detection -------------------------------------------------
    priority_sources: list[dict] = []   # {faction_id, detachment_id|None, source, why}
    if GAMEBOARD.exists():
        text = GAMEBOARD.read_text(encoding="utf-8")
        for m in re.finditer(r"const\s+(\w+)\s*:\s*EngineRosterPayload\s*=\s*\{", text):
            start = m.end()
            end = text.find("\n};", start)
            block = text[start:end]
            fid = re.search(r"faction_id:\s*'([^']+)'", block)
            did = re.search(r"detachment_id:\s*'([^']+)'", block)
            enh_ids = re.findall(r"enhancement_id:\s*'([^']+)'", block)
            priority_sources.append({
                "const": m.group(1),
                "faction_id": fid.group(1) if fid else None,
                "detachment_id": did.group(1) if did else None,
                "enhancement_ids": enh_ids,
            })
    enh_to_det: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    for d in ds.detachments:
        for eid in d.get("enhancement_ids", []):
            enh_to_det[eid].append((d.get("faction_id"), d["id"]))

    priority_detachments: dict[tuple[str, str], list[str]] = collections.defaultdict(list)
    priority_factions: dict[str, list[str]] = collections.defaultdict(list)
    for src in priority_sources:
        label = f"GameBoard.tsx `{src['const']}`"
        fid = src["faction_id"]
        if fid:
            priority_factions[fid].append(label)
        if src["detachment_id"] and src["detachment_id"] != "none" and fid:
            priority_detachments[(fid, src["detachment_id"])].append(f"{label} detachment_id")
        for eid in src["enhancement_ids"]:
            # The client uses ids without the trailing faction suffix the dataset
            # appends (`...-war-horde` vs `...-war-horde-orks`); accept both.
            cands = enh_to_det.get(eid, []) + (enh_to_det.get(f"{eid}-{fid}", []) if fid else [])
            for dfid, did in cands:
                if dfid == fid:
                    priority_detachments[(dfid, did)].append(f"{label} enhancement `{eid}`")

    # Detachment ids hard-coded in engine/state.py (apply_detachment_buffs etc.).
    if STATE_PY.exists():
        state_text = STATE_PY.read_text(encoding="utf-8")
        for (fid, did), d in detachments_by_key.items():
            if fid in priority_factions and re.search(r'["\']' + re.escape(did) + r'["\']', state_text):
                priority_detachments[(fid, did)].append("engine/state.py hard-codes this detachment id")

    entry_det_keys = {(e["faction_id"], e["detachment_id"]) for e in entries}
    for key in list(priority_detachments):
        if key not in entry_det_keys:
            priority_detachments[key].append("(no stratagems in dataset for this detachment)")
    for e in entries:
        key = (e["faction_id"], e["detachment_id"])
        if key in priority_detachments:
            e["priority"] = "P1-detachment"
        elif e["faction_id"] in priority_factions:
            e["priority"] = "P2-faction"
        else:
            e["priority"] = None

    # ---- write inventory.json ----------------------------------------------
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "inventory.json").write_text(
        json.dumps({
            "generated_by": "roster_creator/scripts/stratagem_inventory.py",
            "dataset": "wh40kdc (11th edition)",
            "stratagem_count": len(entries),
            "simple_types": sorted(SIMPLE_TYPES),
            "stratagems": entries,
        }, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # ---- coverage.md --------------------------------------------------------
    total = len(entries)
    simple_only = sum(1 for e in entries if e["simple_only"])
    no_nodes = sum(1 for e in entries if not e["effect_node_types"])
    per_faction = collections.defaultdict(lambda: [0, 0])
    per_det = collections.defaultdict(lambda: [0, 0])
    for e in entries:
        per_faction[e["faction_id"]][0] += 1
        per_faction[e["faction_id"]][1] += e["simple_only"]
        per_det[(e["faction_id"], e["detachment_id"], e["detachment_name"])][0] += 1
        per_det[(e["faction_id"], e["detachment_id"], e["detachment_name"])][1] += e["simple_only"]
    strat_per_type = collections.Counter(t for e in entries for t in e["effect_node_types"])
    only_simple_by_type = collections.Counter(t for e in entries if e["simple_only"] for t in e["effect_node_types"])
    # How many are blocked only by one non-simple type (cheapest next unlock)
    blocked_by = collections.Counter()
    for e in entries:
        if len(e["non_simple_types"]) == 1:
            blocked_by[e["non_simple_types"][0]] += 1

    L: list[str] = []
    L.append("# Detachment stratagem coverage map\n")
    L.append("Generated by `roster_creator/scripts/stratagem_inventory.py` from the `wh40kdc` dataset "
             "(11th edition) via `roster_creator.api.ds`. Full per-stratagem data: `docs/stratagems/inventory.json`.\n")
    L.append("Effect nodes are collected recursively through `effect`, `steps`, `options`, `on_success`, "
             "`applies` (designate-target) and `outcomes` (dice-table). Typed dicts under `condition`, `operands`, `eligibility`, "
             "`ends_when`, `target_condition`, `weapons` and `modifier` are predicates/parameters, not effect nodes, "
             "and are not counted. "
             "\"Simple-only\" = every effect node type of the stratagem is in: "
             + ", ".join(f"`{t}`" for t in sorted(SIMPLE_TYPES)) + ".\n")

    L.append("## Summary\n")
    L.append(f"- Detachment stratagems: **{total}** across **{len(per_faction)}** factions and **{len(per_det)}** detachments.")
    L.append(f"- Simple-only stratagems: **{simple_only}** ({simple_only * 100 / total:.1f}%).")
    L.append(f"- Stratagems with at least one non-simple node type: **{total - simple_only - no_nodes}**.")
    L.append(f"- Stratagems with no effect nodes at all: **{no_nodes}**.")
    L.append(f"- Total effect nodes walked: **{sum(node_occurrences.values())}**; distinct node types: **{len(node_occurrences)}**.")
    if faction_mismatch:
        L.append(f"- {faction_mismatch} stratagem(s) had an ability `faction_id` that did not match any (faction, detachment) pair in `ds.detachments` (Deathwatch Support is only defined under other factions); they keep the ability's `faction_id` and borrow the detachment name via `stratagem_ids`.")
    L.append("")
    if unknown_keys:
        L.append("**Walker check:** typed dicts found under keys the walker does not descend into:\n")
        for (parent, key), c in sorted(unknown_keys.items(), key=lambda x: -x[1]):
            L.append(f"- parent `{parent}` key `{key}`: {c}")
        L.append("")
    else:
        L.append("**Walker check:** no typed dicts were found under unclassified keys (every effect node is reachable via `effect`/`steps`/`options`/`on_success`/`applies`/`outcomes`).\n")

    L.append("## Priority: factions/detachments the app ships\n")
    L.append("Sources searched: `client/src/pages/GameBoard.tsx` roster payload constants "
             "(`EngineRosterPayload`), enhancement ids inside them (resolved to detachments through the dataset), "
             "and detachment ids hard-coded in `roster_creator/src/roster_creator/engine/state.py`. "
             "`roster_creator/active_games.json` is gitignored runtime state, so it is not treated as a shipped default.\n")
    L.append("| Roster constant | faction_id | detachment_id | enhancement ids |")
    L.append("|---|---|---|---|")
    for src in priority_sources:
        L.append(f"| `{src['const']}` | `{src['faction_id']}` | `{src['detachment_id']}` | "
                 + (", ".join(f"`{x}`" for x in src["enhancement_ids"]) or "-") + " |")
    L.append("")
    L.append("`detachment_id: 'none'` means the shipped sample rosters select no detachment, so priority is "
             "assigned at faction level (**P2**: every detachment of a shipped sample faction) and at detachment level "
             "(**P1**: a detachment the sample roster or engine concretely references).\n")
    L.append("| Priority | faction_id | detachment_id | Detachment | Stratagems | Simple-only | Why |")
    L.append("|---|---|---|---|---:|---:|---|")
    for (fid, did), why in sorted(priority_detachments.items()):
        n, s_ = per_det.get((fid, did, (detachments_by_key.get((fid, did)) or {}).get("name")), [0, 0])
        L.append(f"| **P1** | `{fid}` | `{did}` | {(detachments_by_key.get((fid, did)) or {}).get('name', '?')} | {n} | {s_} | "
                 + "; ".join(sorted(set(why))) + " |")
    for fid in sorted(priority_factions):
        for (f, did, dname), (n, s_) in sorted(per_det.items(), key=lambda x: (x[0][0] or "", x[0][1] or "")):
            if f != fid or (fid, did) in priority_detachments:
                continue
            L.append(f"| P2 | `{fid}` | `{did}` | {dname} | {n} | {s_} | faction in " + ", ".join(priority_factions[fid]) + " |")
    L.append("")
    p1 = [e for e in entries if e["priority"] == "P1-detachment"]
    p2 = [e for e in entries if e["priority"] == "P2-faction"]
    L.append(f"Priority totals: P1 detachment stratagems **{len(p1)}** ({sum(e['simple_only'] for e in p1)} simple-only); "
             f"P2 faction stratagems **{len(p2)}** ({sum(e['simple_only'] for e in p2)} simple-only).\n")

    L.append("## Effect node types\n")
    L.append("| Node type | Stratagems using it | Total node occurrences | Simple type? | Stratagems using ONLY simple types that include it |")
    L.append("|---|---:|---:|:--:|---:|")
    for t, c in sorted(strat_per_type.items(), key=lambda x: (-x[1], x[0])):
        L.append(f"| `{t}` | {c} | {node_occurrences[t]} | {'yes' if t in SIMPLE_TYPES else 'no'} | {only_simple_by_type.get(t, 0)} |")
    L.append("")
    L.append(f"**Stratagems using ONLY simple types: {simple_only} of {total}.**\n")
    L.append("Non-simple types that are the *sole* blocker for a stratagem (implementing one of these makes that many stratagems fully simple):\n")
    L.append("| Sole non-simple type | Stratagems unlocked |")
    L.append("|---|---:|")
    for t, c in blocked_by.most_common():
        L.append(f"| `{t}` | {c} |")
    L.append("")

    L.append("## Totals per faction\n")
    L.append("| faction_id | Detachments | Stratagems | Simple-only | Priority |")
    L.append("|---|---:|---:|---:|---|")
    det_count = collections.Counter(k[0] for k in per_det)
    for fid, (n, s_) in sorted(per_faction.items(), key=lambda x: x[0] or ""):
        L.append(f"| `{fid}` | {det_count[fid]} | {n} | {s_} | {'P2 (sample roster faction)' if fid in priority_factions else ''} |")
    L.append(f"| **Total** | **{len(per_det)}** | **{total}** | **{simple_only}** | |")
    L.append("")

    L.append("## Totals per detachment\n")
    for fid in sorted(per_faction, key=lambda x: x or ""):
        L.append(f"### {fid}\n")
        L.append("| detachment_id | Detachment | Stratagems | Simple-only | Priority |")
        L.append("|---|---|---:|---:|---|")
        for (f, did, dname), (n, s_) in sorted(per_det.items(), key=lambda x: (x[0][0] or "", x[0][1] or "")):
            if f != fid:
                continue
            pr = "**P1**" if (f, did) in priority_detachments else ("P2" if f in priority_factions else "")
            L.append(f"| `{did}` | {dname} | {n} | {s_} | {pr} |")
        L.append("")

    L.append("## Examples per effect node type\n")
    L.append("Each example is the node itself (not the whole effect tree), from two different stratagems "
             "(different factions where possible); picked deterministically as the smallest nodes of that type.\n")
    entry_by_id = {e["id"]: e for e in entries}
    for t, c in sorted(strat_per_type.items(), key=lambda x: (-x[1], x[0])):
        L.append(f"### `{t}` ({c} stratagems)\n")
        picks: list[tuple[int, str, dict]] = []
        seen_factions: set = set()
        cands = sorted(node_examples[t], key=lambda x: (x[0], x[1]))
        for cand in cands:
            if entry_by_id[cand[1]]["faction_id"] not in seen_factions:
                picks.append(cand)
                seen_factions.add(entry_by_id[cand[1]]["faction_id"])
            if len(picks) == 2:
                break
        for cand in cands:
            if len(picks) == 2:
                break
            if cand not in picks:
                picks.append(cand)
        for _, sid, node in picks:
            e = entry_by_id[sid]
            L.append(f"**{e['name']}** (`{sid}`, {e['faction_id']} / {e['detachment_id']}, {e['cp_cost']}CP, "
                     f"{', '.join(e['phases'] or [])} / {e['player_turn']})\n")
            L.append("```json")
            L.append(pretty(node))
            L.append("```\n")

    (OUT_DIR / "coverage.md").write_text("\n".join(L) + "\n", encoding="utf-8")

    print(f"stratagems={total} factions={len(per_faction)} detachments={len(per_det)} "
          f"simple_only={simple_only} no_nodes={no_nodes} node_types={len(node_occurrences)}")
    print(f"unclassified typed keys: {dict(unknown_keys)}")
    print(f"priority P1 detachments: {sorted(priority_detachments)}; P2 factions: {sorted(priority_factions)}")
    print(f"wrote {OUT_DIR / 'inventory.json'} and {OUT_DIR / 'coverage.md'}")


if __name__ == "__main__":
    main()
