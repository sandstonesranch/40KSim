import asyncio

from roster_creator import api


def test_detachment_details_use_only_the_pinned_11e_catalogue(monkeypatch):
    from wh40kdc import describe_ability

    detachment = next(
        item for item in api.ds.detachments if item.get("id") == "gladius-task-force"
    )

    def forbidden_local_data(*args, **kwargs):
        raise AssertionError("11th-edition references must not read the legacy MCP data")

    async def forbidden_mcp_tool(*args, **kwargs):
        raise AssertionError("11th-edition references must not query the legacy MCP server")

    monkeypatch.setattr(api, "load_mcp_faction_file", forbidden_local_data)
    monkeypatch.setattr(api, "call_40k_tool", forbidden_mcp_tool)

    details = asyncio.run(api.get_detachment_details(detachment["id"]))
    rule_ability = api.ds.abilities.find(detachment["detachment_rule_id"])
    assert rule_ability is not None
    faction = next(item for item in api.ds.factions if item.id == detachment["faction_id"])
    faction_rule_ids = faction.raw.get("faction_rule_ids", [])

    assert details["name"] == detachment["name"]
    assert len(details["army_rules"]) == len(faction_rule_ids)
    assert details["rules"] == [{
        "name": rule_ability.name,
        "description": describe_ability(rule_ability.raw),
        "source": "40kdc-ability-dsl",
    }]
    assert {item["id"] for item in details["stratagems"]} == set(detachment["stratagem_ids"])
    assert {item["id"] for item in details["enhancements"]} == set(detachment["enhancement_ids"])
    assert all(item["description"] for item in details["enhancements"])


def test_detachment_details_render_sororitas_11e_rule_from_catalogue(monkeypatch):
    from wh40kdc import describe_ability

    detachment = next(
        item for item in api.ds.detachments if item.get("id") == "sacred-champions"
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("11th-edition references must use the pinned catalogue")

    monkeypatch.setattr(api, "load_mcp_faction_file", forbidden)
    monkeypatch.setattr(api, "call_40k_tool", forbidden)

    details = asyncio.run(api.get_detachment_details("sacred-champions"))
    ability = api.ds.abilities.find(detachment["detachment_rule_id"])

    assert details["rules"] == [{
        "name": ability.name,
        "description": describe_ability(ability.raw),
        "source": "40kdc-ability-dsl",
    }]


def test_unit_datacard_uses_pinned_11e_points_and_generated_ability_summaries():
    from wh40kdc import describe_ability

    unit = api.ds.units.find("captain")
    assert unit is not None
    details = api.get_unit_details("captain", detachment_id="gladius-task-force")
    expected_ability = next(a for a in unit.abilities if a.id == "finest-hour-adeptus-astartes")

    assert details["points_options"] == [
        {"models": tier["models"], "cost": tier["cost"]} for tier in unit.points
    ]
    assert details["points_options"] == [{"models": 1, "cost": 90}]
    assert {ability["name"]: ability["text"] for ability in details["abilities"]}[
        expected_ability.name
    ] == describe_ability(expected_ability.raw)


def test_unit_datacard_reports_wargear_quantity_caps_for_each_model_size():
    wraithlord = api.get_unit_details("wraithlord")
    flamer_option = next(
        option for option in wraithlord["wargear_options"]
        if any("flamer" in choice.lower() for choice in option["choices"])
    )
    assert flamer_option["quantity_limit_by_size"]["1"] == 2

    death_company = api.get_unit_details("death-company-marines")
    eviscerator_option = next(
        option for option in death_company["wargear_options"]
        if any("eviscerator" in choice.lower() for choice in option["choices"])
    )
    assert eviscerator_option["quantity_limit_by_size"]["5"] == 1
    assert eviscerator_option["quantity_limit_by_size"]["10"] == 2


def test_vulkan_hestan_datacard_api_includes_invulnerable_save():
    details = api.get_unit_details("vulkan-hestan")

    assert details["game_version"] == {"dataslate": "2026-10-14", "edition": "11th"}
    assert details["stats"] == {
        "M": 6,
        "T": 5,
        "SV": 2,
        "INV": 4,
        "W": 5,
        "LD": 6,
        "OC": 1,
    }
    assert {weapon["name"]: weapon["stats"] for weapon in details["weapons"]} == {
        "Bolt Pistol": {"Range": 12, "A": 1, "BS": 2, "WS": "-", "S": 5, "AP": -1, "D": 1},
        "Gauntlet of the Forge": {"Range": 12, "A": "D6+3", "BS": "-", "WS": "-", "S": 6, "AP": -1, "D": 1},
        "Spear of Vulkan": {"Range": "Melee", "A": 6, "BS": "-", "WS": 2, "S": 7, "AP": -2, "D": 2},
    }
    assert details["points_options"] == [{"models": 1, "cost": 105}]


def test_melee_weapon_skill_is_not_exposed_as_ballistic_skill():
    details = api.get_unit_details("vulkan-hestan")
    bolt_pistol = next(weapon for weapon in details["weapons"] if weapon["name"] == "Bolt Pistol")
    spear = next(weapon for weapon in details["weapons"] if weapon["name"] == "Spear of Vulkan")

    assert bolt_pistol["stats"]["BS"] == 2
    assert bolt_pistol["stats"]["WS"] == "-"
    assert spear["stats"]["BS"] == "-"
    assert spear["stats"]["WS"] == 2


def test_faction_preview_uses_all_pinned_11e_army_rules():
    from wh40kdc import describe_ability

    faction = next(item for item in api.ds.factions if item.id == "adeptus-astartes")
    expected = []
    for ability_id in faction.raw.get("faction_rule_ids", []):
        ability = api.ds.abilities.find(ability_id)
        assert ability is not None
        expected.append({
            "name": ability.name,
            "description": describe_ability(ability.raw) or "Structured army rule needs review.",
            "source": "40kdc-ability-dsl",
        })

    details = api.get_faction_metadata("adeptus-astartes")

    assert details["army_rules"] == expected
    assert details["army_rule"] == expected[0]


def test_roster_search_hides_provisional_units_without_points():
    grouped = api.search_units(q="Sir Hekhtur", faction_id="imperial-knights", limit=500)

    assert all(
        unit["id"] != "sir-hekhtur"
        for group in grouped.values()
        for unit in group
    )


def test_unit_datacard_resolves_wargear_names_and_model_limits():
    details = api.get_unit_details("reiver-squad")
    grapnel = next(
        option for option in details["wargear_options"]
        if option["replaces"] == []
    )

    assert "Grapnel Launcher" in grapnel["choices"]
    assert grapnel["model_constraint"]["max_count"] == 1
    assert grapnel["quantity_limit_by_size"]["5"] == 1
    assert details["points_options"] == [{"models": 5, "cost": 85}, {"models": 10, "cost": 165}]


def test_unit_datacard_expands_range_tiers_into_legal_model_sizes():
    unit = api.ds.units.find("celestian-sacresants")
    assert unit is not None
    details = api.get_unit_details(unit.id)

    actual = {
        (item["models"], item["cost"], item.get("unit_count_min"), item.get("unit_count_max"))
        for item in details["points_options"]
    }
    expected = {
        (5, 75, 1, 2),
        (5, 85, 3, None),
        *[(size, 150, 1, 2) for size in range(6, 11)],
        *[(size, 160, 3, None) for size in range(6, 11)],
    }
    assert actual == expected


def test_translate_ability_dsl_handles_shoot_after_advance():
    assert api.translate_ability_dsl({"effect": "shoot_after_advance"}) == (
        "This unit is eligible to shoot in a turn in which it Advanced."
    )


def test_extract_mcp_detachment_text_rejects_index_diagnostics_and_matches_name():
    assert api.extract_mcp_detachment_text(
        "Vector index not built.",
        "Forgefather’s Seekers",
        "Vulkan’s Quest",
    ) is None
    response = (
        "### 1. [detachment_rule] (93.0% match)\n"
        "**Detachment:** Forgefather's Seekers\n"
        "[Detachment Rule: Forgefather's Seekers] (Space Marines) Vulkan's Quest: "
        "This unit can re-roll Hit rolls."
    )
    assert api.extract_mcp_detachment_text(
        response,
        "Forgefather’s Seekers",
        "Vulkan’s Quest",
    ) == "This unit can re-roll Hit rolls."
