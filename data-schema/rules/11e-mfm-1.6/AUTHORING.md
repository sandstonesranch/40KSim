# 11th-edition rule-summary authoring contract

Target: Warhammer 40,000 11th Edition, MFM 1.6. This is a writing and data-quality contract, not a rules source.

## Voice and structure

- Write original, plain-language text; do not copy Games Workshop wording or paste another catalogue's summaries.
- Prefer one short sentence for the practical effect, followed by a second only for timing, restrictions, or an important exception.
- Lead with what the player does or what changes in play. Use active voice, familiar tabletop terms, and concrete subjects; remove filler and repeated rule names.
- Keep each summary at or below 55 words. Brevity must not erase conditions, timing, limits, or exceptions.
- Use stable rule IDs and state the exact edition and rules release. A new rules version gets its own records or an explicit, reviewed migration.

## Accuracy and simulation

- Cite the official source document and precise section/page for every rule.
- Store game effects as structured fields separate from display text. The summary explains the rule; the effect record drives the simulator.
- Mark a rule `reference_only` until its effect is implemented and tested. Mark uncertain or conflicting interpretation `needs_review`; never guess.
- Validate examples against the source and a tabletop scenario. Review all affected records when a source pin changes.
- Use VS Data only as a coverage comparison, not as copy-ready 40Ksim prose. Preserve upstream attribution and applicable license notices for any permitted input.

## Pinned runtime catalogue

- Runtime catalogue: `wh40kdc==1.5.4`, repository revision `4f06f681b98e235f45cd4dd59ef3732c48f731d9`, target dataslate `2026-10-14`.
- The package is MIT-licensed; preserve its license notice and visibly attribute public deployments as “Powered by 40kdc-data”. See `source_manifest.json` for the exact wheel digest and source record.
- The package snapshot contains versioned records. A record whose `game_version` predates the latest dataslate is not automatically obsolete; use the package's resolved snapshot and exact record metadata rather than filtering only for `2026-10-14`.
- Do not silently merge in local MCP datasets: those are not the pinned 11th-edition source.
- Use structured-data-generated descriptions for reference text. If 40Ksim edits a generated summary for clarity, keep it original, preserve every condition/timing/limit, and test it against the same effect data.

## Current migration boundary

The roster dependency and catalogue manifest now pin the 11th-edition `wh40kdc` snapshot. The reference API migration is in progress. The tabletop engine still contains legacy assumptions and is **not yet an 11th-edition rules implementation**; do not label the playable engine as 11th edition until its mechanics, missions, and scenario data are audited and tested against this same version.
