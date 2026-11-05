import asyncio

import pytest
from fastapi import HTTPException

from roster_creator import api


@pytest.mark.parametrize("mcp_enhancement_data", [True, False])
def test_detachment_details_include_army_rule_and_local_enhancement_fallback(
    monkeypatch, mcp_enhancement_data
):
    detachment = next(
        item for item in api.ds.detachments if item.get("id") == "awakened-dynasty"
    )
    local_enhancement = api.ds.enhancements.find(detachment["enhancement_ids"][0])
    assert isinstance(local_enhancement, dict)
    text_enhancement = api.ds.enhancements.find(detachment["enhancement_ids"][1])
    assert isinstance(text_enhancement, dict)

    def load_faction_file(faction_id, filename):
        if filename == "detachments.json":
            return [{
                "name": detachment["name"],
                "ruleName": "Command Protocols",
                "ruleText": "Leaders improve their unit's Hit rolls.",
            }]
        if not mcp_enhancement_data:
            raise HTTPException(status_code=503, detail="Enhancement data unavailable")
        return [
            {"name": local_enhancement["name"], "effect": ""},
            {
                "name": text_enhancement["name"],
                "effect": "This enhancement has MCP rules text.",
            },
        ]

    async def call_mcp_tool(tool_name, arguments):
        return "No stratagems found."

    monkeypatch.setattr(api, "load_mcp_faction_file", load_faction_file)
    monkeypatch.setattr(api, "call_40k_tool", call_mcp_tool)

    details = asyncio.run(api.get_detachment_details("awakened-dynasty"))

    assert details["army_rule"] == {
        "name": "Reanimation Protocols",
        "description": "Heal D3 wounds at the end of the Command phase.",
    }
    assert details["rules"] == [{
        "name": "Command Protocols",
        "description": "Leaders improve their unit's Hit rolls.",
    }]
    assert len(details["enhancements"]) == len(detachment["enhancement_ids"])
    fallback = next(
        enhancement
        for enhancement in details["enhancements"]
        if enhancement["id"] == local_enhancement["id"]
    )
    assert fallback["name"] == local_enhancement["name"]
    assert fallback["cost"] == local_enhancement["cost"]
    assert fallback["description"] == "Rules text pending MCP update"
    text = next(
        enhancement
        for enhancement in details["enhancements"]
        if enhancement["id"] == text_enhancement["id"]
    )
    assert text["description"] == (
        "This enhancement has MCP rules text."
        if mcp_enhancement_data
        else "Rules text pending MCP update"
    )
