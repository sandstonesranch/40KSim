import sys
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "roster_creator" / "src"),
)

from roster_creator.engine.state import create_game_from_rosters


roster_1 = {
    "faction_id": "necrons",
    "entries": [
        {
            "instance_id": "necron-warriors-1",
            "datasheet_id": "necron-warriors",
            "size": 10,
        },
        {
            "instance_id": "overlord-1",
            "datasheet_id": "overlord",
            "size": 1,
        },
    ],
}

roster_2 = {
    "faction_id": "adeptus-astartes",
    "entries": [
        {
            "instance_id": "intercessor-squad-1",
            "datasheet_id": "intercessor-squad",
            "size": 5,
        },
    ],
}

game_state = create_game_from_rosters(roster_1, roster_2)

print("GameState:", game_state)
print(f"Player 1 units: {len(game_state.player_1_units)}")
print(f"Player 2 units: {len(game_state.player_2_units)}")

for player_label, units in (
    ("Player 1 first unit", game_state.player_1_units),
    ("Player 2 first unit", game_state.player_2_units),
):
    unit = units[0]
    print(
        f"{player_label}: {unit.name}, "
        f"max wounds={unit.max_wounds}, coordinates=({unit.x}, {unit.y})"
    )

captain_roster = {
    "faction_id": "adeptus-astartes",
    "entries": [
        {
            "instance_id": "captain-with-jump-pack-1",
            "datasheet_id": "captain-with-jump-pack",
            "size": 1,
            "wargear": [
                {"name": "Power fist", "replaced": ["Chainsword"]},
            ],
        },
    ],
}
captain_game = create_game_from_rosters(captain_roster, {"entries": []})
captain_weapons = [
    weapon["name"] for weapon in captain_game.player_1_units[0].weapons
]

assert any(name.casefold() == "power fist" for name in captain_weapons), captain_weapons
assert not any("chainsword" in name.casefold() for name in captain_weapons), captain_weapons
assert {name.casefold() for name in captain_weapons} == {
    "heavy bolt pistol",
    "power fist",
}, captain_weapons
print(f"Captain replacement verified: {captain_weapons}")
