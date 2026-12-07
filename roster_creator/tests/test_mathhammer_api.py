"""API-level checks for /api/mathhammer datasheet lookup.

The MCP units.json files carry 10th-edition stats and are plain dicts (no
weapon objects), so the endpoint must only resolve attackers from the
11th-edition wh40kdc dataset and answer 404 for anything else.
"""

from fastapi.testclient import TestClient

from roster_creator import api
from roster_creator.api import app

PAYLOAD = {
    "weapon_id": "x",
    "defender_toughness": 4,
    "defender_save": 3,
    "defender_wounds": 2,
}


def test_mcp_only_attacker_returns_404_not_500():
    name = "Celestian Sacresant Aveline"  # present in MCP units.json only
    assert api.ds.units.find(name) is None
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/api/mathhammer", json={"attacker_id": name, **PAYLOAD})
    assert response.status_code == 404
    assert response.json()["detail"] == "Attacker datasheet not found"


def test_unknown_attacker_returns_404():
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/api/mathhammer", json={"attacker_id": "not-a-real-unit", **PAYLOAD})
    assert response.status_code == 404
