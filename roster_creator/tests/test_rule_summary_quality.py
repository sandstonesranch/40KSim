from roster_creator.catalogue_quality import validate_rule_summary


def test_accepts_a_concise_cited_11th_edition_summary_with_structured_effects():
    record = {
        "id": "example.rule",
        "name": "Example Rule",
        "edition": 11,
        "rules_version": "MFM 1.6",
        "summary": "When the stated condition applies, this rule changes one game value.",
        "citations": [
            {
                "document": "Warhammer 40,000 Core Rules",
                "section": "Example section",
                "url": "https://www.warhammer-community.com/en-gb/downloads/warhammer-40000/",
            }
        ],
        "engine_status": "implemented",
        "effects": [
            {
                "kind": "example_modifier",
                "when": "The stated condition applies",
                "parameters": {"value": 1},
            }
        ],
    }

    assert validate_rule_summary(record) == []


def test_requires_an_official_source_section_citation():
    record = {
        "id": "example.rule",
        "name": "Example Rule",
        "edition": 11,
        "rules_version": "MFM 1.6",
        "summary": "When the stated condition applies, this rule changes one game value.",
        "citations": [],
        "engine_status": "reference_only",
        "effects": [],
    }

    assert "citations must include an official document and section" in validate_rule_summary(record)


def test_rejects_a_rules_document_for_an_older_rules_release():
    from roster_creator.catalogue_quality import validate_rule_document

    document = {"edition": 11, "rules_version": "MFM 1.5", "rules": []}

    assert "rules_version must be 'MFM 1.6'" in validate_rule_document(document)


def test_file_validator_exits_nonzero_for_a_wrong_release(tmp_path, capsys):
    import json
    from roster_creator.catalogue_quality import main

    source = tmp_path / "rules.json"
    source.write_text(
        json.dumps({"edition": 11, "rules_version": "MFM 1.5", "rules": []}),
        encoding="utf-8",
    )

    assert main([str(source)]) == 1
    assert "rules_version must be 'MFM 1.6'" in capsys.readouterr().out
