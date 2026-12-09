"""Quality checks for original, versioned 11th-edition rule summaries."""

import argparse
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

TARGET_EDITION = 11
TARGET_RULES_VERSION = "MFM 1.6"
MAX_SUMMARY_WORDS = 55
ENGINE_STATUSES = {"implemented", "reference_only", "needs_review"}


def validate_rule_summary(record: Mapping[str, Any]) -> list[str]:
    """Return editorial/data-contract issues for one rule summary record."""
    errors: list[str] = []
    if not isinstance(record, Mapping):
        return ["record must be an object"]

    for field in ("id", "name"):
        if not isinstance(record.get(field), str) or not record[field].strip():
            errors.append(f"{field} must be a non-empty string")

    if record.get("edition") != TARGET_EDITION:
        errors.append(f"edition must be {TARGET_EDITION}")
    if record.get("rules_version") != TARGET_RULES_VERSION:
        errors.append(f"rules_version must be {TARGET_RULES_VERSION!r}")

    summary = record.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        errors.append("summary must be a non-empty original plain-language summary")
    elif len(summary.split()) > MAX_SUMMARY_WORDS:
        errors.append(f"summary must be no more than {MAX_SUMMARY_WORDS} words")

    citations = record.get("citations")
    valid_citation = isinstance(citations, list) and any(
        isinstance(item, Mapping)
        and isinstance(item.get("document"), str)
        and bool(item["document"].strip())
        and isinstance(item.get("section"), str)
        and bool(item["section"].strip())
        for item in citations
    )
    if not valid_citation:
        errors.append("citations must include an official document and section")

    status = record.get("engine_status")
    if status not in ENGINE_STATUSES:
        errors.append(f"engine_status must be one of {sorted(ENGINE_STATUSES)}")

    effects = record.get("effects")
    if not isinstance(effects, list):
        errors.append("effects must be a list of structured effects")
    else:
        for index, effect in enumerate(effects):
            if not isinstance(effect, Mapping) or not isinstance(effect.get("kind"), str) or not effect["kind"].strip():
                errors.append(f"effects[{index}] must have a non-empty kind")
            elif not isinstance(effect.get("when"), str) or not effect["when"].strip():
                errors.append(f"effects[{index}] must have a non-empty when condition")
            elif not isinstance(effect.get("parameters"), Mapping):
                errors.append(f"effects[{index}].parameters must be an object")
        if status == "implemented" and not effects:
            errors.append("implemented rules must have at least one structured effect")

    return errors


def validate_rule_document(document: Mapping[str, Any]) -> list[str]:
    """Validate the edition envelope and each record in a rules JSON document."""
    if not isinstance(document, Mapping):
        return ["document must be an object"]

    errors: list[str] = []
    if document.get("edition") != TARGET_EDITION:
        errors.append(f"edition must be {TARGET_EDITION}")
    if document.get("rules_version") != TARGET_RULES_VERSION:
        errors.append(f"rules_version must be {TARGET_RULES_VERSION!r}")

    rules = document.get("rules")
    if not isinstance(rules, list):
        errors.append("rules must be a list")
        return errors

    for index, record in enumerate(rules):
        errors.extend(
            f"rules[{index}].{issue}" for issue in validate_rule_summary(record)
        )
    return errors


def main(argv: Sequence[str] | None = None) -> int:
    """Validate one versioned rule-summary JSON file from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="JSON document containing edition, rules_version, and rules")
    args = parser.parse_args(argv)

    try:
        document = json.loads(args.path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Could not read JSON document: {exc}")
        return 1

    errors = validate_rule_document(document)
    if errors:
        print("Rule-summary validation failed:")
        for error in errors:
            print(f"- {error}")
        return 1

    print(
        f"Validated {len(document['rules'])} rule records for "
        f"11th Edition {TARGET_RULES_VERSION}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
