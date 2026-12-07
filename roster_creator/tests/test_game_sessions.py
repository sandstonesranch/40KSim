"""Server-authoritative games: the client sends an authenticated action, never state."""
import asyncio
import json
import os
import time
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from roster_creator import api
from roster_creator.api import (
    ACTIVE_GAMES,
    EngineActionRequest,
    EngineEndTurnRequest,
    EngineStartGameRequest,
    PrimaryMissionRequest,
    app,
)
from roster_creator.engine.state import BoardUnit, SECONDARY_MISSION_DECK, Terrain
from roster_creator.engine.state import floor_under_model, get_model_count, unit_is_coherent
from roster_creator.game_sessions import PERSIST_DEBOUNCE_MS, GameStore, PendingCombat

GUN = {"name": "Gun", "range": 24, "A": 4, "BS": 3, "S": 4, "AP": 0, "D": 1, "keywords": []}
SWORD = {"name": "Sword", "range": "Melee", "A": 4, "WS": 3, "S": 4, "AP": 0, "D": 1, "keywords": []}
GUARD_ROSTER = {
    "faction_id": "astra-militarum",
    "detachment_id": "none",
    "points_limit": 2000,
    "entries": [{"instance_id": "squad", "datasheet_id": "cadian-shock-troops", "size": 10}],
}

# A three-level ruin covering x 12-16, y 8-12. Its upper floors are open platforms.
RUIN = {
    "id": "ruin",
    "x": 12,
    "y": 8,
    "width": 4,
    "depth": 4,
    "blocks_los": False,
    "type": "ruin",
    "height": 7,
    "breachable": True,
    "floors": [
        {"z_height": 0, "footprint": {"width": 4, "depth": 4}, "blocks_los": True},
        {"z_height": 3, "footprint": {"width": 4, "depth": 4}, "blocks_los": False},
        {"z_height": 6, "footprint": {"width": 4, "depth": 4}, "blocks_los": False},
    ],
}

ENDPOINTS = {route.path: route.endpoint for route in app.routes if hasattr(route, "endpoint")}


@pytest.fixture(autouse=True)
def clear_games():
    persistence_path = ACTIVE_GAMES.persistence_path
    ACTIVE_GAMES.persistence_path = None
    ACTIVE_GAMES.clear()
    yield
    ACTIVE_GAMES.clear()
    ACTIVE_GAMES.persistence_path = persistence_path


def act(game_id: str, action: str, *, player_id: int | None = None, **action_data) -> dict:
    """Call a route exactly as FastAPI would after parsing the JSON body."""
    try:
        session = ACTIVE_GAMES.get(game_id)
    except api.GameNotFound:
        request = EngineActionRequest(game_id=game_id, player_id=1, action_data=action_data)
        api.authenticated_engine_action(request, "Bearer invalid")
        raise AssertionError("Missing game should have raised an HTTP error.")
    if player_id is None:
        actor_ids = [
            action_data[key]
            for key in ("unit_id", "attacker_id", "shooter_id", "officer_id", "transport_id", "passenger_id")
            if isinstance(action_data.get(key), str)
        ]
        actor_id = next(
            (item for item in actor_ids if any(
                unit.get("instance_id") == item for unit in [*session.state["player_1_units"], *session.state["player_2_units"]]
            )),
            None,
        )
        unit = next(
            (unit for unit in [*session.state["player_1_units"], *session.state["player_2_units"]]
             if unit.get("instance_id") == actor_id),
            None,
        )
        player_id = int(unit["team"]) if unit is not None else int(session.state.get("active_player", 1))
    request = EngineActionRequest(game_id=game_id, player_id=player_id, action_data=action_data)
    authorized = api.authenticated_engine_action(request, f"Bearer {session.player_tokens[player_id]}")
    return ENDPOINTS[f"/api/engine/{action}"](authorized)


def rejected(game_id: str, action: str, **action_data) -> HTTPException:
    with pytest.raises(HTTPException) as error:
        act(game_id, action, **action_data)
    return error.value


def make_unit(instance_id: str, team: int, x: float, y: float = 10.0, **overrides) -> BoardUnit:
    values = {
        "name": instance_id,
        "current_wounds": 10,
        "max_wounds": 10,
        "max_models": 10,
        "model_count": 10,
        "is_deployed": True,
        "weapons": [GUN, SWORD],
        **overrides,
    }
    return BoardUnit(instance_id=instance_id, team=team, x=x, y=y, **values)


def new_game(player_1=(), player_2=(), **overrides) -> str:
    """Store a game in a chosen position, as if it had been played to this point."""
    state = EngineEndTurnRequest(**{
        "turn": 2,
        "phase": "Shooting",
        "active_player": 1,
        "player_1_units": [asdict(unit) for unit in player_1],
        "player_2_units": [asdict(unit) for unit in player_2],
        **overrides,
    }).model_dump()
    session = ACTIVE_GAMES.create(state, {1: "astra-militarum", 2: "orks"})
    session.issue_player_token(2)
    session.player_2_joined = True
    return session.game_id


def stored(game_id: str) -> dict:
    return ACTIVE_GAMES.get(game_id).state


def stored_unit(game_id: str, unit_id: str) -> dict | None:
    state = stored(game_id)
    return next(
        (unit for unit in [*state["player_1_units"], *state["player_2_units"]] if unit["instance_id"] == unit_id),
        None,
    )


def shooting_game(**overrides) -> str:
    return new_game(
        # One model with four shots cannot destroy a ten-wound target.
        [make_unit("shooter", 1, x=10, model_count=1, max_models=1)],
        [make_unit("target", 2, x=20, toughness=3, save=6)],
        **overrides,
    )


def reveal_all(game_id: str) -> dict:
    result = act(game_id, "combat-step")
    return act(game_id, "combat-step") if result["combat_result"]["revealed_stage"] != "save" else result


class TestStartGame:
    def start(self, roster_1=GUARD_ROSTER) -> dict:
        return api.start_engine_session(EngineStartGameRequest(roster_1=roster_1, roster_2=GUARD_ROSTER))

    def test_start_game_returns_a_game_id_and_stores_the_state(self):
        body = self.start()

        assert body["game_id"] in ACTIVE_GAMES
        assert len(body["join_code"]) == 6
        assert body["join_code"].isalnum()
        assert body["player_2_joined"] is False
        assert body["player_token"] == ACTIVE_GAMES.get(body["game_id"]).player_tokens[1]
        assert stored(body["game_id"])["phase"] == body["game_state"]["phase"] == "Deployment"

    def test_game_store_persists_and_restores_a_session(self, tmp_path):
        path = tmp_path / "active_games.json"
        store = GameStore(persistence_path=path)
        session = store.create(
            {"phase": "Shooting", "player_1_units": [], "player_2_units": []},
            {1: "astra-militarum", 2: "orks"},
            {1: "Blayde", 2: "Ork Player"},
        )
        assert path.is_file()

        session.issue_player_token(2)
        session.player_2_joined = True
        session.game_configured = True
        session.pending_combat = PendingCombat(
            attacker_id="guard",
            target_id="ork",
            attacker_team=1,
            target_team=2,
            is_melee=False,
            result={"hit_rolls": [6]},
            revealed_stage="wound",
            rerolled_stages={"hit"},
        )
        session.model_move_origins = {"guard": {"model-1": (10.0, 10.0, 0.0)}}
        session.melee_attackers.add("ork")
        store.persist()

        restored = GameStore(persistence_path=path)
        loaded = restored.get(session.game_id)

        assert loaded.state == session.state
        assert loaded.join_code == session.join_code
        assert loaded.player_names == {1: "Blayde", 2: "Ork Player"}
        assert loaded.player_tokens == session.player_tokens
        assert loaded.player_2_joined is True
        assert loaded.game_configured is True
        assert loaded.pending_combat is not None
        assert loaded.pending_combat.rerolled_stages == {"hit"}
        assert loaded.model_move_origins["guard"]["model-1"] == (10.0, 10.0, 0.0)
        assert "ork" in loaded.melee_attackers
        assert restored.get_by_join_code(session.join_code).game_id == session.game_id

    def test_partial_write_keeps_previous_json_and_uses_atomic_replace(self, tmp_path, monkeypatch):
        path = tmp_path / "games.json"
        store = GameStore(persistence_path=path)
        session = store.create(
            {"phase": "Deployment", "player_1_units": [], "player_2_units": []},
            {1: "astra-militarum", 2: "orks"},
        )
        previous_file = path.read_bytes()
        session.state["phase"] = "Movement"
        replace_calls = []
        real_replace = os.replace

        def record_replace(source, destination):
            replace_calls.append((Path(source), Path(destination)))
            real_replace(source, destination)

        def fail_mid_write(payload, file, **kwargs):
            file.write('{"partial":')
            file.flush()
            raise OSError("simulated mid-write crash")

        with monkeypatch.context() as patch:
            patch.setattr(json, "dump", fail_mid_write)
            patch.setattr(os, "replace", record_replace)
            with pytest.raises(OSError, match="simulated mid-write crash"):
                store._persist_now()

        assert path.read_bytes() == previous_file
        assert json.loads(path.read_text(encoding="utf-8"))["sessions"][0]["state"]["phase"] == "Deployment"
        assert replace_calls == []

        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", record_replace)
            store._persist_now()
        assert replace_calls == [(path.with_name("games.json.tmp"), path)]
        assert json.loads(path.read_text(encoding="utf-8"))["sessions"][0]["state"]["phase"] == "Movement"

    def test_persistence_runs_in_background_and_debounces_repeated_mutations(self, tmp_path):
        store = GameStore(persistence_path=tmp_path / "games.json")
        writes: list[float] = []
        persist_now = store._persist_now

        def record_write():
            writes.append(time.monotonic())
            persist_now()

        store._persist_now = record_write

        async def exercise_scheduler():
            await store.start_persistence()
            store.create(
                {"phase": "Deployment", "player_1_units": [], "player_2_units": []},
                {1: "astra-militarum", 2: "orks"},
            )
            store.persist()
            store.persist()
            await asyncio.sleep(PERSIST_DEBOUNCE_MS / 1000 * 1.5)
            assert len(writes) == 1

            store.persist()
            await asyncio.sleep(PERSIST_DEBOUNCE_MS / 2000)
            assert len(writes) == 1
            await asyncio.sleep(PERSIST_DEBOUNCE_MS / 1000)
            await store.stop_persistence()

        asyncio.run(exercise_scheduler())
        assert len(writes) == 2
        assert writes[1] - writes[0] >= PERSIST_DEBOUNCE_MS / 1000

    def test_game_store_discards_legacy_sessions_without_player_tokens(self, tmp_path, caplog):
        path = tmp_path / "active_games.json"
        store = GameStore(persistence_path=path)
        session = store.create(
            {"phase": "Deployment", "player_1_units": [], "player_2_units": []},
            {1: "astra-militarum", 2: "orks"},
        )
        serialized = store._serialize_session(session)
        serialized.pop("player_tokens")
        path.write_text(json.dumps({"version": 1, "sessions": [serialized]}), encoding="utf-8")

        caplog.set_level("WARNING", logger="roster_creator.game_sessions")
        restored = GameStore(persistence_path=path)

        assert len(restored) == 0
        assert "without Player 1 credentials" in caplog.text
        assert json.loads(path.read_text(encoding="utf-8"))["sessions"] == []

    def test_corrupt_json_is_quarantined_and_app_still_boots(
        self, tmp_path, caplog, monkeypatch
    ):
        path = tmp_path / "games.json"
        path.write_text('{"sessions":[', encoding="utf-8")
        caplog.set_level("ERROR", logger="roster_creator.game_sessions")

        with monkeypatch.context() as patch:
            patch.setattr(ACTIVE_GAMES, "persistence_path", path)
            assert ACTIVE_GAMES.load() == 0
            with TestClient(app) as client:
                response = client.get("/openapi.json")

        quarantined_files = list(tmp_path.glob("games.corrupt.*.json"))
        assert len(ACTIVE_GAMES) == 0
        assert len(quarantined_files) == 1
        assert not path.exists()
        assert "Could not parse active game sessions" in caplog.text
        assert response.status_code == 200

    def test_start_and_join_http_responses_include_the_player_token(self):
        with TestClient(app) as client:
            response = client.post(
                "/api/engine/start-game",
                json={"roster_1": GUARD_ROSTER, "roster_2": GUARD_ROSTER},
            )
            assert response.status_code == 200
            player_1 = response.json()

            joined_response = client.post(
                f"/api/engine/join-game/{player_1['join_code']}",
                json={"display_name": "Ork Player"},
            )
            assert joined_response.status_code == 200
            player_2 = joined_response.json()

        assert player_1["player_id"] == 1
        assert player_1["game_id"]
        assert isinstance(player_1["player_token"], str) and player_1["player_token"]
        assert player_2["player_id"] == 2
        assert player_2["game_id"] == player_1["game_id"]
        assert isinstance(player_2["player_token"], str) and player_2["player_token"]
        assert player_2["player_token"] != player_1["player_token"]

    def test_each_game_gets_its_own_id(self):
        assert self.start()["game_id"] != self.start()["game_id"]

    def test_player_names_are_saved_and_sent_when_each_player_joins(self):
        created = api.start_engine_session(EngineStartGameRequest(
            roster_1=GUARD_ROSTER,
            roster_2=GUARD_ROSTER,
            display_name="  Blayde  ",
        ))

        joined = api.join_engine_game(
            created["join_code"],
            api.EngineJoinGameRequest(display_name=" Ork Player "),
        )

        assert joined["player_names"] == {1: "Blayde", 2: "Ork Player"}
        assert joined["game_state"]["display_names"] == {"1": "Blayde", "2": "Ork Player"}

    def test_join_code_assigns_player_two_and_returns_the_current_state(self):
        created = self.start()

        joined = api.join_engine_game(created["join_code"].lower())

        assert joined["game_id"] == created["game_id"]
        assert joined["game_state"]["phase"] == created["game_state"]["phase"]
        assert joined["game_state"]["player_1_units"] == created["game_state"]["player_1_units"]
        assert joined["player_id"] == 2
        assert joined["player_token"] == ACTIVE_GAMES.get(created["game_id"]).player_tokens[2]
        assert joined["player_2_joined"] is True
        assert ACTIVE_GAMES.get(created["game_id"]).player_2_joined is True

    def test_unknown_join_code_is_rejected(self):
        with pytest.raises(HTTPException) as error:
            api.join_engine_game("XXXXXX")

        assert error.value.status_code == 404

    def test_second_player_cannot_claim_an_occupied_seat(self):
        created = self.start()

        with TestClient(app) as client:
            joined = api.join_engine_game(created["join_code"])
            with client.websocket_connect(
                f"/ws/game/{created['game_id']}/2?token={joined['player_token']}"
            ) as player_2:
                assert player_2.receive_json()["type"] == "snapshot"
                with pytest.raises(HTTPException) as error:
                    api.join_engine_game(created["join_code"])
            with client.websocket_connect(
                f"/ws/game/{created['game_id']}/2?token={joined['player_token']}"
            ) as reconnected_player_2:
                assert reconnected_player_2.receive_json()["type"] == "snapshot"

        assert error.value.status_code == 409

    def test_configuring_game_keeps_the_existing_room_and_updates_its_state(self):
        created = self.start()
        request = api.EngineGameSetupRequest(
            player_id=1,
            deployment_map="Hammer and Anvil",
            mission_mode="Matched Play",
        )

        configured = api.configure_engine_game(
            created["game_id"],
            request,
            f"Bearer {ACTIVE_GAMES.get(created['game_id']).player_tokens[1]}",
        )

        assert configured["game_id"] == created["game_id"]
        assert configured["game_state"]["deployment_map"] == "Hammer and Anvil"
        assert stored(created["game_id"])["deployment_map"] == "Hammer and Anvil"

    def test_websocket_room_broadcasts_join_and_successful_action_updates(self):
        game_id = shooting_game()
        session = ACTIVE_GAMES.get(game_id)

        with TestClient(app) as client:
            with client.websocket_connect(
                f"/ws/game/{game_id}/1?token={session.player_tokens[1]}"
            ) as player_1:
                initial = player_1.receive_json()
                assert initial["type"] == "snapshot"
                assert initial["game_id"] == game_id

                api.join_engine_game(session.join_code)
                joined = player_1.receive_json()
                assert joined["type"] == "player_joined"
                assert joined["player_2_joined"] is True
                # Nobody gave a name, so Player 2 gets the default.
                assert joined["player_names"]["2"] == "Player 2"

                player_2_token = ACTIVE_GAMES.get(game_id).player_tokens[2]
                with client.websocket_connect(
                    f"/ws/game/{game_id}/2?token={player_2_token}"
                ) as player_2:
                    assert player_2.receive_json()["type"] == "snapshot"
                    act(game_id, "start-charge")

                    first_update = player_1.receive_json()
                    second_update = player_2.receive_json()
                    assert first_update["type"] == second_update["type"] == "state_update"
                    assert first_update["game_state"]["phase"] == "Charge"
                    assert second_update["game_state"]["phase"] == "Charge"
                left = player_1.receive_json()
                assert left["type"] == "player_disconnected"
                assert left["player_2_joined"] is True

    def test_editing_the_returned_state_does_not_change_the_server(self):
        body = self.start()
        body["game_state"]["player_1_cp"] = 6
        body["game_state"]["player_1_vp"] = 100
        body["game_state"]["player_2_units"].clear()

        session = ACTIVE_GAMES.get(body["game_id"])
        server = api.get_engine_game(
            body["game_id"],
            player_id=1,
            authorization=f"Bearer {session.player_tokens[1]}",
        )["game_state"]

        assert server["player_1_cp"] == 0
        assert server["player_1_vp"] == 0
        assert len(server["player_2_units"]) == 1

    def test_roster_cannot_grant_itself_saves(self):
        roster = {
            **GUARD_ROSTER,
            "entries": [{**GUARD_ROSTER["entries"][0], "invulnerable_save": 2, "feel_no_pain": 2}],
        }

        squad = self.start(roster)["game_state"]["player_1_units"][0]

        assert squad["invulnerable_save"] is None
        assert squad["feel_no_pain"] is None

    def test_roster_choices_still_work(self):
        roster = {
            **GUARD_ROSTER,
            "entries": [{**GUARD_ROSTER["entries"][0], "size": 20, "unknown_cheat": True}],
        }

        squad = self.start(roster)["game_state"]["player_1_units"][0]

        assert squad["model_count"] == 20

    def test_force_dispositions_generate_matched_play_mission(self):
        player_1_disposition = api.DEFAULT_PLAYER_1_DISPOSITION
        player_2_disposition = api.DEFAULT_PLAYER_2_DISPOSITION
        body = api.start_engine_session(EngineStartGameRequest(
            roster_1={**GUARD_ROSTER, "force_disposition": player_1_disposition},
            roster_2={**GUARD_ROSTER, "force_disposition": player_2_disposition},
        ))

        assert body["game_state"]["mission_mode"] == "Matched Play"
        assert body["game_state"]["player_1_force_disposition"] == player_1_disposition
        assert body["game_state"]["player_2_force_disposition"] == player_2_disposition
        assert body["game_state"]["primary_mission"] == api.MISSION_MATRIX[
            (player_1_disposition, player_2_disposition)
        ]
        assert body["game_state"]["player_2_primary_mission"] == api.MISSION_MATRIX[
            (player_2_disposition, player_1_disposition)
        ]

    def test_invalid_force_disposition_is_rejected(self):
        with pytest.raises(HTTPException) as error:
            api.start_engine_session(EngineStartGameRequest(
                roster_1={**GUARD_ROSTER, "force_disposition": "Cheat"},
                roster_2=GUARD_ROSTER,
            ))

        assert error.value.status_code == 422


class TestDisplayNames:
    def start(self, display_name: str | None = None) -> dict:
        return api.start_engine_session(EngineStartGameRequest(
            roster_1=GUARD_ROSTER,
            roster_2=GUARD_ROSTER,
            display_name=display_name,
        ))

    def join(self, created: dict, display_name: str | None = None) -> dict:
        return api.join_engine_game(created["join_code"], api.EngineJoinGameRequest(display_name=display_name))

    def rename(self, created: dict, player_id: int, display_name: str | None) -> dict:
        token = ACTIVE_GAMES.get(created["game_id"]).player_tokens[player_id]
        return api.update_engine_player_name(
            created["game_id"],
            api.EnginePlayerNameRequest(player_id=player_id, display_name=display_name),
            f"Bearer {token}",
        )

    # --- Default naming -----------------------------------------------------

    def test_players_without_a_name_are_called_player_1_and_player_2(self):
        created = self.start()
        joined = self.join(created)

        assert created["player_names"][1] == "Player 1"
        assert joined["player_names"] == {1: "Player 1", 2: "Player 2"}
        assert joined["game_state"]["display_names"] == {"1": "Player 1", "2": "Player 2"}

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_a_blank_name_counts_as_no_name(self, blank):
        created = self.start(blank)

        assert self.join(created, blank)["player_names"] == {1: "Player 1", 2: "Player 2"}

    def test_names_are_stripped_and_saved_with_the_player(self):
        created = self.start("  Blayde  ")
        self.join(created, "\tWarboss Grukk ")

        session = ACTIVE_GAMES.get(created["game_id"])
        assert session.player_names == {1: "Blayde", 2: "Warboss Grukk"}
        assert set(session.player_tokens) == {1, 2}

    def test_names_longer_than_32_characters_are_refused(self):
        with pytest.raises(ValidationError):
            api.EngineJoinGameRequest(display_name="x" * 33)
        # Whitespace is stripped before the length is checked.
        assert api.EngineJoinGameRequest(display_name=f"  {'x' * 32}  ").display_name == "x" * 32

    def test_renaming_to_nothing_restores_the_default(self):
        created = self.start("Blayde")

        assert self.rename(created, 1, None)["player_names"][1] == "Player 1"

    # --- Duplicates ---------------------------------------------------------

    def test_joining_with_the_hosts_name_is_refused_ignoring_case(self):
        created = self.start("Blayde")

        with pytest.raises(HTTPException) as error:
            self.join(created, "  bLAYDE ")

        assert error.value.status_code == 409
        session = ACTIVE_GAMES.get(created["game_id"])
        assert session.player_2_joined is False
        assert 2 not in session.player_tokens

    def test_renaming_to_the_other_players_name_is_refused(self):
        created = self.start("Blayde")
        self.join(created, "Warboss")

        with pytest.raises(HTTPException) as error:
            self.rename(created, 1, "WARBOSS")

        assert error.value.status_code == 409
        assert ACTIVE_GAMES.get(created["game_id"]).player_names[1] == "Blayde"

    def test_configuring_the_game_with_a_taken_name_is_refused(self):
        created = self.start("Blayde")
        self.join(created, "Warboss")
        token = ACTIVE_GAMES.get(created["game_id"]).player_tokens[1]

        with pytest.raises(HTTPException) as error:
            api.configure_engine_game(
                created["game_id"],
                api.EngineGameSetupRequest(
                    player_id=1, display_name="warboss",
                    deployment_map="Dawn of War", mission_mode="Matched Play",
                ),
                f"Bearer {token}",
            )

        assert error.value.status_code == 409

    def test_a_player_may_keep_their_own_name_with_different_case(self):
        created = self.start("Blayde")
        self.join(created, "Warboss")

        assert self.rename(created, 1, "BLAYDE")["player_names"][1] == "BLAYDE"

    def test_the_duplicate_check_over_http_returns_409(self):
        with TestClient(app) as client:
            created = client.post(
                "/api/engine/start-game",
                json={"roster_1": GUARD_ROSTER, "roster_2": GUARD_ROSTER, "display_name": "Blayde"},
            ).json()
            response = client.post(
                f"/api/engine/join-game/{created['join_code']}",
                json={"display_name": "blayde"},
            )

        assert response.status_code == 409

    # --- Broadcasts ---------------------------------------------------------

    def test_both_names_are_in_the_game_state_every_client_receives(self):
        created = self.start("Blayde")
        game_id = created["game_id"]
        session = ACTIVE_GAMES.get(game_id)
        both = {"1": "Blayde", "2": "Warboss"}

        with TestClient(app) as client:
            with client.websocket_connect(f"/ws/game/{game_id}/1?token={session.player_tokens[1]}") as player_1:
                assert player_1.receive_json()["game_state"]["display_names"] == {"1": "Blayde", "2": "Player 2"}

                joined = self.join(created, "Warboss")
                assert player_1.receive_json()["game_state"]["display_names"] == both

                with client.websocket_connect(f"/ws/game/{game_id}/2?token={joined['player_token']}") as player_2:
                    assert player_2.receive_json()["game_state"]["display_names"] == both

                    self.rename(created, 2, "Warboss Grukk")
                    renamed = {"1": "Blayde", "2": "Warboss Grukk"}
                    for socket in (player_1, player_2):
                        update = socket.receive_json()
                        assert update["type"] == "state_update"
                        assert update["game_state"]["display_names"] == renamed

    def test_names_are_not_written_into_the_stored_rules_state(self):
        created = self.start("Blayde")

        assert "display_names" not in stored(created["game_id"])


class TestPrimaryMissionGeneration:
    def test_open_play_draws_randomly_from_mission_table(self):
        mission_name = api.PRIMARY_MISSION_NAMES[0]
        with patch("roster_creator.api.random.choice", return_value=mission_name):
            result = api.draw_primary_mission(PrimaryMissionRequest(
                mission_mode="Open Play",
                player_1_force_disposition=api.DEFAULT_PLAYER_1_DISPOSITION,
                player_2_force_disposition=api.DEFAULT_PLAYER_2_DISPOSITION,
            ))

        assert result["primary_mission"] == mission_name
        assert result["player_2_primary_mission"] == mission_name
        assert result["mission"]["name"] == mission_name
        assert result["mission"]["desc"]


class TestClientActionStateValidation:
    def test_action_request_rejects_untrusted_game_state(self):
        with pytest.raises(ValidationError):
            EngineActionRequest(game_id="x", player_id=1, action_data={}, game_state={"player_1_cp": 6})

    def test_state_fields_in_action_data_are_rejected(self):
        game_id = shooting_game(phase="Deployment")

        error = rejected(game_id, "deploy-unit", unit_id="shooter", x=10, y=5, player_1_cp=6)

        assert error.status_code == 422
        assert "player_1_cp" in error.detail
        assert stored(game_id)["player_1_cp"] == 0


class TestMultiplayerSecurity:
    def test_player_two_cannot_move_a_player_one_unit(self):
        game_id = shooting_game(phase="Movement")
        session = ACTIVE_GAMES.get(game_id)

        with TestClient(app) as client:
            response = client.post(
                "/api/engine/move-unit",
                headers={"Authorization": f"Bearer {session.player_tokens[2]}"},
                json={
                    "game_id": game_id,
                    "player_id": 2,
                    "action_data": {"unit_id": "shooter", "x": 12, "y": 10},
                },
            )

        assert response.status_code == 403
        assert stored_unit(game_id, "shooter")["x"] == 10

    def test_actions_require_a_valid_player_token(self):
        game_id = shooting_game()

        with TestClient(app) as client:
            response = client.post(
                "/api/engine/start-charge",
                json={"game_id": game_id, "player_id": 1, "action_data": {}},
            )

        assert response.status_code == 401

    def test_websocket_broadcast_hides_opponent_cards_and_reserves(self):
        game_id = new_game(
            [make_unit("friendly", 1, x=10)],
            [make_unit("reserve", 2, x=20, is_deployed=False, is_in_reserves=True)],
        )
        session = ACTIVE_GAMES.get(game_id)
        player_1_secret = {
            "id": "p1-secret",
            "name": "Player One Secret",
            "description": "p1",
            "vp_value": 5,
            "condition_type": "destroy_unit",
        }
        player_2_secret = {
            "id": "p2-secret",
            "name": "Player Two Secret",
            "description": "p2",
            "vp_value": 5,
            "condition_type": "destroy_character",
        }
        session.state["player_1_secondary_hand"] = [player_1_secret]
        session.state["player_2_secondary_hand"] = [player_2_secret]
        session.state["secondary_hand"] = [player_1_secret]

        with TestClient(app) as client:
            with client.websocket_connect(
                f"/ws/game/{game_id}/1?token={session.player_tokens[1]}"
            ) as player_1:
                with client.websocket_connect(
                    f"/ws/game/{game_id}/2?token={session.player_tokens[2]}"
                ) as player_2:
                    player_1.receive_json()
                    player_2.receive_json()
                    api.respond(
                        session,
                        extras={"drawn_secondaries": [player_2_secret]},
                        player_id=2,
                        private_fields={"drawn_secondaries": 2},
                    )
                    player_1_update = player_1.receive_json()
                    player_2_update = player_2.receive_json()

        player_1_state = player_1_update["game_state"]
        player_2_state = player_2_update["game_state"]
        assert "Player Two Secret" not in str(player_1_update)
        assert "drawn_secondaries" not in player_1_update
        assert player_2_update["drawn_secondaries"][0]["id"] == "p2-secret"
        assert player_1_state["player_2_secondary_hand"][0]["name"] == "[HIDDEN]"
        assert player_1_state["player_2_units"] == []
        assert player_1_state["player_1_secondary_hand"][0]["name"] == "Player One Secret"
        assert player_2_state["player_2_secondary_hand"][0]["name"] == "Player Two Secret"
        assert player_2_state["player_2_units"][0]["instance_id"] == "reserve"


class TestTheClientCannotSendState:
    @pytest.mark.parametrize("field", ["phase", "active_player", "player_1_units", "winner"])
    def test_actions_without_parameters_reject_any_field(self, field):
        game_id = shooting_game()

        assert rejected(game_id, "start-charge", **{field: "anything"}).status_code == 422
        assert stored(game_id)["phase"] == "Shooting"

    def test_server_filled_values_cannot_be_supplied(self):
        game_id = shooting_game(phase="Movement")

        error = rejected(game_id, "move-unit", unit_id="shooter", x=11, y=10, movement_bonus=50)

        assert error.status_code == 422

    def test_unknown_game_is_not_found(self):
        assert rejected("does-not-exist", "end-turn").status_code == 404

    def test_finished_game_accepts_no_more_actions(self):
        game_id = shooting_game(winner="Player 1")

        assert rejected(game_id, "start-charge").status_code == 409


class TestPhases:
    def test_phases_advance_on_the_server(self):
        game_id = shooting_game()

        act(game_id, "start-charge")
        act(game_id, "start-fight")

        assert stored(game_id)["phase"] == "Fight"

    def test_a_phase_cannot_be_skipped(self):
        game_id = shooting_game()

        assert rejected(game_id, "start-fight").status_code == 409


class TestMovementOverwatch:
    def test_end_of_movement_offers_overwatch_against_a_unit_that_moved(self):
        moved_unit = make_unit("moved", 1, x=20, has_moved=True, save=6)
        shooter = make_unit(
            "shooter",
            2,
            x=12,
            current_wounds=1,
            max_wounds=1,
            max_models=1,
            model_count=1,
            weapons=[GUN],
        )
        game_id = new_game(
            [moved_unit],
            [shooter],
            phase="Movement",
            player_2_cp=1,
        )

        prompt = act(game_id, "start-shooting")

        assert prompt["overwatch_prompt"] is True
        assert prompt["overwatch_options"] == [{
            "shooter_id": "shooter",
            "shooter_name": "shooter",
            "target_id": "moved",
            "target_name": "moved",
        }]
        assert stored(game_id)["phase"] == "Overwatch"
        assert rejected(game_id, "move-unit", unit_id="moved", x=25, y=20).status_code == 409

        with patch("roster_creator.engine.state.random.randint", side_effect=[6] * 8 + [1] * 4):
            result = act(
                game_id,
                "resolve-overwatch",
                decision="yes",
                shooter_id="shooter",
                target_id="moved",
            )

        assert result["game_state"]["phase"] == "Shooting"
        assert result["game_state"]["player_2_cp"] == 0
        assert result["overwatch_result"]["hit_results"] == [True] * 4
        assert result["game_state"]["player_1_units"][0]["current_wounds"] < 10

    def test_declining_movement_overwatch_begins_shooting(self):
        moved_unit = make_unit("moved", 1, x=20, has_moved=True)
        shooter = make_unit("shooter", 2, x=12)
        game_id = new_game(
            [moved_unit],
            [shooter],
            phase="Movement",
            player_2_cp=1,
        )

        act(game_id, "start-shooting")
        result = act(game_id, "resolve-overwatch", decision="no")

        assert result["game_state"]["phase"] == "Shooting"
        assert result["game_state"]["player_2_cp"] == 1

    def test_no_overwatch_prompt_without_an_enemy_unit_within_24_inches(self):
        # 15.09 snap shooting: only a visible enemy unit within 24" can be targeted.
        stationary = make_unit("far-away", 1, x=60, has_moved=True)
        shooter = make_unit("shooter", 2, x=12, weapons=[GUN])
        game_id = new_game(
            [stationary],
            [shooter],
            phase="Movement",
            player_2_cp=1,
        )

        result = act(game_id, "start-shooting")

        assert "overwatch_prompt" not in result
        assert result["game_state"]["phase"] == "Shooting"
        assert stored(game_id)["phase"] == "Shooting"

    def test_end_turn_uses_the_stored_turn_and_player(self):
        game_id = shooting_game(phase="Fight")

        body = act(game_id, "end-turn")

        assert body["game_state"]["active_player"] == 2
        assert stored(game_id)["active_player"] == 2


class TestSecondaryMissions:
    @staticmethod
    def card(card_id: str) -> dict:
        return next(card.copy() for card in SECONDARY_MISSION_DECK if card["id"] == card_id)

    def test_draw_fills_active_hand_to_two_and_only_once_per_command_phase(self):
        game_id = new_game(
            phase="Command",
            secondary_deck=[
                self.card("cleanse"),
                self.card("assassination"),
                self.card("bring-it-down"),
            ],
        )

        body = act(game_id, "draw-secondary-missions")

        assert len(body["drawn_secondaries"]) == 2
        assert len(stored(game_id)["player_1_secondary_hand"]) == 2
        assert body["game_state"]["secondary_hand"] == stored(game_id)["player_1_secondary_hand"]
        assert all({"id", "name", "description", "vp_value", "condition_type"} <= card.keys()
                   for card in body["drawn_secondaries"])
        assert len(stored(game_id)["secondary_deck"]) == 1
        assert rejected(game_id, "draw-secondary-missions").status_code == 409

    def test_draw_recycles_discard_when_the_deck_is_empty(self):
        game_id = new_game(
            phase="Command",
            secondary_deck=[],
            secondary_discard_pile=[self.card("cleanse"), self.card("assassination")],
        )

        body = act(game_id, "draw-secondary-missions")

        assert len(body["drawn_secondaries"]) == 2
        assert stored(game_id)["secondary_discard_pile"] == []
        assert stored(game_id)["secondary_hand"] == body["drawn_secondaries"]

    def test_secondary_hand_tracks_the_next_player(self):
        game_id = new_game(
            phase="Command",
            secondary_deck=[
                self.card("cleanse"),
                self.card("assassination"),
                self.card("bring-it-down"),
                self.card("no-prisoners"),
            ],
        )
        player_1_draw = act(game_id, "draw-secondary-missions")["drawn_secondaries"]

        next_player = act(game_id, "end-turn")["game_state"]
        assert next_player["active_player"] == 2
        assert next_player["secondary_hand"] == player_1_draw
        assert next_player["player_2_secondary_hand"] == []

        player_2_draw = act(game_id, "draw-secondary-missions")["drawn_secondaries"]

        assert len(player_1_draw) == len(player_2_draw) == 2
        assert stored(game_id)["player_1_secondary_hand"] == player_1_draw
        assert stored(game_id)["player_2_secondary_hand"] == player_2_draw

    def test_destroying_vehicle_automatically_scores_and_discards_bring_it_down(self):
        card = self.card("bring-it-down")
        game_id = new_game(
            [make_unit("shooter", 1, x=10)],
            [make_unit(
                "target",
                2,
                x=20,
                current_wounds=1,
                max_wounds=10,
                model_count=1,
                wounds_per_model=10,
                toughness=1,
                save=7,
                keywords=["Vehicle"],
            )],
            player_1_secondary_hand=[card],
            secondary_hand=[card.copy()],
        )
        with patch("roster_creator.engine.state.random.randint", return_value=6):
            act(game_id, "shoot", attacker_id="shooter", target_id="target")
        reveal_all(game_id)

        body = act(game_id, "apply-damage")

        assert body["target_destroyed"] is True
        assert body["game_state"]["player_1_vp"] == 5
        assert body["game_state"]["player_1_secondary_hand"] == []
        assert body["game_state"]["secondary_hand"] == []
        assert stored(game_id)["secondary_discard_pile"] == [card]
        assert body["secondary_objectives_completed"] == [{
            "id": "bring-it-down",
            "name": "Bring It Down",
            "vp_awarded": 5,
            "message": "Secondary Objective Completed: Bring It Down (+5 VP)",
        }]

    def test_destroying_character_completes_assassination(self):
        card = self.card("assassination")
        game_id = new_game(
            [make_unit("shooter", 1, x=10)],
            [make_unit(
                "target",
                2,
                x=20,
                current_wounds=1,
                max_wounds=1,
                model_count=1,
                toughness=1,
                save=7,
                keywords=["Character", "Infantry"],
            )],
            player_1_secondary_hand=[card],
            secondary_hand=[card.copy()],
        )
        with patch("roster_creator.engine.state.random.randint", return_value=6):
            act(game_id, "shoot", attacker_id="shooter", target_id="target")
        reveal_all(game_id)

        result = act(game_id, "apply-damage")

        assert result["game_state"]["player_1_vp"] == 5
        assert result["secondary_objectives_completed"][0]["id"] == "assassination"


class TestShooting:
    def test_shoot_endpoint_uses_model_elevations_and_terrain_floors_for_los(self):
        shooter = make_unit(
            "shooter",
            1,
            x=10,
            y=10,
            current_wounds=1,
            max_wounds=1,
            max_models=1,
            model_count=1,
            models=[{
                "model_id": "shooter:model-1",
                "x": 10,
                "y": 10,
                "z": 0,
                "wounds": 1,
                "base_size": 1,
            }],
            weapons=[{**GUN, "range": 24}],
        )
        target = make_unit(
            "target",
            2,
            x=20,
            y=10,
            current_wounds=1,
            max_wounds=1,
            max_models=1,
            model_count=1,
            models=[{
                "model_id": "target:model-1",
                "x": 20,
                "y": 10,
                "z": 6,
                "wounds": 1,
                "base_size": 1,
            }],
        )
        game_id = new_game([shooter], [target], phase="Shooting")
        stored(game_id)["terrain"] = [{
            "id": "upper-platform",
            "x": 10,
            "y": 8,
            "width": 10,
            "depth": 4,
            "blocks_los": False,
            "type": "ruin",
            "height": 1,
            "breachable": True,
            "floors": [{
                "z_height": 3,
                "footprint": {"width": 10, "length": 4},
                "blocks_los": True,
            }],
        }]

        error = rejected(
            game_id,
            "shoot",
            attacker_id="shooter",
            target_id="target",
        )

        assert error.status_code == 422
        assert error.detail == "Line of Sight blocked by terrain."

    def test_attack_uses_server_stats_not_client_values(self):
        game_id = shooting_game()

        act(game_id, "shoot", attacker_id="shooter", target_id="target")

        assert ACTIVE_GAMES.get(game_id).pending_combat.result["hit_target"] == 3

    def test_client_cannot_send_unit_stats(self):
        game_id = shooting_game()

        error = rejected(
            game_id, "shoot", attacker_id="shooter", target_id="target", target_toughness=1,
        )

        assert error.status_code == 422

    def test_damage_is_applied_by_the_server(self):
        game_id = shooting_game()
        act(game_id, "shoot", attacker_id="shooter", target_id="target")
        damage = ACTIVE_GAMES.get(game_id).pending_combat.result["damage"]
        reveal_all(game_id)

        body = act(game_id, "apply-damage")

        assert body["damage_applied"] == damage
        assert stored_unit(game_id, "target")["current_wounds"] == 10 - damage

    def test_a_destroyed_unit_is_removed_by_the_server(self):
        game_id = new_game(
            [make_unit("shooter", 1, x=10)],
            [make_unit("target", 2, x=20, current_wounds=1, max_wounds=1, model_count=1, toughness=1, save=7)],
        )
        with patch("roster_creator.engine.state.random.randint", return_value=6):
            act(game_id, "shoot", attacker_id="shooter", target_id="target")
        reveal_all(game_id)

        body = act(game_id, "apply-damage")

        assert body["target_destroyed"] is True
        assert stored_unit(game_id, "target") is None

    def test_later_dice_are_hidden_until_revealed(self):
        game_id = shooting_game()

        first = act(game_id, "shoot", attacker_id="shooter", target_id="target")
        second = act(game_id, "combat-step")

        assert first["combat_result"]["revealed_stage"] == "hit"
        assert first["combat_result"]["wound_rolls"] == []
        assert first["combat_result"]["save_rolls"] == []
        assert first["combat_result"]["damage"] == 0
        pending = ACTIVE_GAMES.get(game_id).pending_combat.result
        assert second["combat_result"]["wound_rolls"] == pending["wound_rolls"]
        assert second["combat_result"]["save_rolls"] == []

    def test_damage_cannot_be_applied_before_every_die_is_seen(self):
        game_id = shooting_game()
        act(game_id, "shoot", attacker_id="shooter", target_id="target")

        assert rejected(game_id, "apply-damage").status_code == 409

    def test_a_unit_can_only_shoot_once(self):
        game_id = shooting_game()
        act(game_id, "shoot", attacker_id="shooter", target_id="target")

        assert stored_unit(game_id, "shooter")["has_shot"] is True
        assert rejected(
            game_id, "shoot", attacker_id="shooter", target_id="target",
        ).status_code == 409

    def test_an_unconfirmed_attack_still_deals_damage(self):
        game_id = shooting_game()
        act(game_id, "shoot", attacker_id="shooter", target_id="target")
        damage = ACTIVE_GAMES.get(game_id).pending_combat.result["damage"]

        act(game_id, "start-charge")

        assert stored_unit(game_id, "target")["current_wounds"] == 10 - damage
        assert ACTIVE_GAMES.get(game_id).pending_combat is None

    def test_out_of_range_target_is_refused(self):
        game_id = new_game([make_unit("shooter", 1, x=0)], [make_unit("target", 2, x=40)])

        assert rejected(
            game_id, "shoot", attacker_id="shooter", target_id="target",
        ).status_code == 422

    def test_weapon_must_belong_to_the_attacker(self):
        game_id = shooting_game()

        assert rejected(
            game_id, "shoot", attacker_id="shooter", target_id="target", weapon_index=9,
        ).status_code == 422

    def test_a_single_ranged_weapon_cannot_be_picked_to_shoot(self):
        game_id = shooting_game()

        error = rejected(game_id, "shoot", attacker_id="shooter", target_id="target", weapon_index=0)

        assert error.status_code == 422
        assert "all of its ranged weapons" in error.detail
        assert stored_unit(game_id, "shooter")["has_shot"] is False

    def test_inactive_player_cannot_shoot(self):
        game_id = shooting_game()

        assert rejected(
            game_id, "shoot", attacker_id="target", target_id="shooter",
        ).status_code == 422

    def test_melee_weapons_are_only_used_in_the_fight_phase(self):
        game_id = new_game([make_unit("shooter", 1, x=10)], [make_unit("target", 2, x=11)])

        assert rejected(
            game_id, "shoot", attacker_id="shooter", target_id="target", weapon_index=1,
        ).status_code == 409


class TestTheClientCannotFakeDamage:
    """A cheating client edits the request to deal damage its dice did not roll."""

    def missed_attack(self) -> str:
        """Every die rolls a 1, so the attack misses and deals no damage."""
        game_id = shooting_game()
        with patch("roster_creator.engine.state.random.randint", return_value=1):
            act(game_id, "shoot", attacker_id="shooter", target_id="target")
        reveal_all(game_id)
        assert ACTIVE_GAMES.get(game_id).pending_combat.result["damage"] == 0
        return game_id

    @pytest.mark.parametrize("forged", [
        {"damage": 99},
        {"damage_applied": 99},
        {"target_destroyed": True},
        {"current_wounds": 0},
        {"target_current_wounds": 0},
        {"player_2_units": []},
        {"player_1_vp": 100},
    ])
    def test_forged_results_sent_with_apply_damage_are_rejected(self, forged):
        game_id = self.missed_attack()

        error = rejected(game_id, "apply-damage", **forged)

        assert error.status_code == 422
        assert stored_unit(game_id, "target")["current_wounds"] == 10
        assert stored(game_id)["player_1_vp"] == 0
        # The real attack is still waiting to be applied.
        assert ACTIVE_GAMES.get(game_id).pending_combat is not None

    def test_a_missed_attack_deals_no_damage_whatever_the_client_believes(self):
        game_id = self.missed_attack()

        body = act(game_id, "apply-damage")

        assert body["damage_applied"] == 0
        assert body["target_destroyed"] is False
        assert stored_unit(game_id, "target")["current_wounds"] == 10
        returned = {key: value for key, value in body["game_state"].items() if key in api.STATE_FIELDS}
        assert returned == api.project_game_state(stored(game_id), 1)

    def test_forged_dice_cannot_be_sent_with_the_attack(self):
        game_id = shooting_game()

        error = rejected(
            game_id, "shoot", attacker_id="shooter", target_id="target",
            hit_rolls=[6, 6, 6, 6], damage=99,
        )

        assert error.status_code == 422
        assert ACTIVE_GAMES.get(game_id).pending_combat is None
        assert stored_unit(game_id, "shooter")["has_shot"] is False

    def test_a_doctored_game_state_in_the_request_body_is_refused(self):
        game_id = shooting_game()
        doctored = {**stored(game_id), "player_2_units": []}

        with pytest.raises(ValidationError):
            EngineActionRequest(game_id=game_id, player_id=1, action_data={}, game_state=doctored)
        assert stored_unit(game_id, "target")["current_wounds"] == 10

    def test_damage_cannot_be_applied_twice(self):
        game_id = shooting_game()
        with patch("roster_creator.engine.state.random.randint", return_value=6):
            act(game_id, "shoot", attacker_id="shooter", target_id="target")
        reveal_all(game_id)
        act(game_id, "apply-damage")
        wounds_after_attack = stored_unit(game_id, "target")["current_wounds"]

        assert rejected(game_id, "apply-damage").status_code == 409
        assert stored_unit(game_id, "target")["current_wounds"] == wounds_after_attack

    def test_an_attack_cannot_target_a_made_up_game(self):
        assert rejected(
            "not-a-real-game", "shoot", attacker_id="shooter", target_id="target",
        ).status_code == 404


class TestRerolls:
    def game_with_failed_hits(self) -> str:
        game_id = shooting_game(player_1_cp=2)
        with patch("roster_creator.engine.state.random.randint", return_value=1):
            act(game_id, "shoot", attacker_id="shooter", target_id="target")
        return game_id

    def test_reroll_spends_cp_on_the_server(self):
        game_id = self.game_with_failed_hits()

        act(game_id, "combat-reroll", stage="hit")

        assert stored(game_id)["player_1_cp"] == 1

    def test_battle_shocked_attacker_cannot_use_command_reroll(self):
        game_id = self.game_with_failed_hits()
        stored_unit(game_id, "shooter")["is_battle_shocked"] = True

        error = rejected(game_id, "combat-reroll", stage="hit")

        assert error.status_code == 409
        assert "Battle-shocked" in error.detail
        assert stored(game_id)["player_1_cp"] == 2

    def test_dice_can_only_be_rerolled_once(self):
        game_id = self.game_with_failed_hits()
        act(game_id, "combat-reroll", stage="hit")

        assert rejected(game_id, "combat-reroll", stage="hit").status_code == 409
        assert stored(game_id)["player_1_cp"] == 1

    def test_earlier_dice_cannot_be_rerolled_after_later_ones_are_seen(self):
        game_id = self.game_with_failed_hits()
        act(game_id, "combat-step")

        assert rejected(game_id, "combat-reroll", stage="hit").status_code == 409
        assert stored(game_id)["player_1_cp"] == 2

    def test_no_cp_means_no_reroll(self):
        game_id = shooting_game(player_1_cp=0)
        with patch("roster_creator.engine.state.random.randint", return_value=1):
            act(game_id, "shoot", attacker_id="shooter", target_id="target")

        assert rejected(game_id, "combat-reroll", stage="hit").status_code == 409


class TestMovement:
    def movement_game(self) -> str:
        return new_game([make_unit("squad", 1, x=10, movement=6.0)], [make_unit("enemy", 2, x=60)], phase="Movement")

    def test_advance_must_be_declared_so_the_server_rolls_it(self):
        game_id = self.movement_game()

        assert rejected(game_id, "move-unit", unit_id="squad", x=16, y=10, advance_move=True).status_code == 409

    def test_advance_roll_is_made_once(self):
        game_id = self.movement_game()

        first = act(game_id, "declare-advance", unit_id="squad")["advance_roll"]
        again = [act(game_id, "declare-advance", unit_id="squad")["advance_roll"] for _ in range(5)]

        assert 1 <= first <= 6
        assert again == [first] * 5
        assert stored_unit(game_id, "squad")["has_advanced"] is True

    def test_advance_response_includes_roll_and_total_movement(self):
        game_id = self.movement_game()
        with patch("roster_creator.api.random.randint", return_value=4):
            result = act(game_id, "declare-advance", unit_id="squad")

        assert result["d6_result"] == 4
        assert result["advance_bonus"] == 4
        assert result["movement_allowance"] == 10.0
        assert result["has_advanced"] is True
        assert stored_unit(game_id, "squad")["advance_movement"] == 10.0

    def test_declared_advance_cannot_be_changed_to_a_normal_move(self):
        game_id = self.movement_game()
        act(game_id, "declare-advance", unit_id="squad")

        assert rejected(
            game_id, "move-unit", unit_id="squad", x=11, y=10,
        ).status_code == 409
        assert rejected(game_id, "remain-stationary", unit_id="squad").status_code == 409

    def test_advance_uses_the_server_roll(self):
        game_id = self.movement_game()
        with patch("roster_creator.api.random.randint", return_value=2):
            act(game_id, "declare-advance", unit_id="squad")

        assert rejected(game_id, "move-unit", unit_id="squad", x=18.5, y=10, advance_move=True).status_code == 422
        act(game_id, "move-unit", unit_id="squad", x=18, y=10, advance_move=True)
        assert stored_unit(game_id, "squad")["x"] == 18
        assert stored_unit(game_id, "squad")["has_advanced"] is True
        assert stored_unit(game_id, "squad")["advance_movement"] == 8.0

    # Engagement Range is measured base edge to base edge. Every model here is on a 1" base.
    def pass_by_game(self, enemy_y: float) -> str:
        return new_game(
            [make_unit("squad", 1, x=9, max_models=1, model_count=1, current_wounds=1, max_wounds=1, movement=8.0)],
            [make_unit("enemy", 2, x=13, y=enemy_y, max_models=1, model_count=1, current_wounds=1, max_wounds=1)],
            phase="Movement",
        )

    def test_can_move_through_enemy_engagement_range_if_ending_outside(self):
        # The path along y=10 passes 0.5" from the enemy's base; it ends 3.3" clear.
        game_id = self.pass_by_game(enemy_y=11.5)

        act(game_id, "move-unit", unit_id="squad", x=17, y=10)

        moved = stored_unit(game_id, "squad")
        assert moved["x"] == 17
        assert moved["models"][0]["x"] == 17

    def test_cannot_end_move_within_engagement_range_of_enemy_model(self):
        game_id = self.pass_by_game(enemy_y=10)

        # Ending at x=11 leaves 1" between the bases.
        error = rejected(game_id, "move-unit", unit_id="squad", x=11, y=10)

        assert error.status_code == 422
        assert "Engagement Range" in error.detail
        assert stored_unit(game_id, "squad")["x"] == 9

    def test_model_can_move_past_enemy_if_ending_outside_engagement_range(self):
        game_id = self.pass_by_game(enemy_y=11.5)
        model_id = stored_unit(game_id, "squad")["models"][0]["model_id"]

        act(game_id, "move-model", unit_id="squad", model_id=model_id, x=17, y=10)

        moved = stored_unit(game_id, "squad")
        assert moved["models"][0]["x"] == 17

    def test_model_cannot_end_move_within_engagement_range_of_enemy_model(self):
        game_id = self.pass_by_game(enemy_y=10)
        model_id = stored_unit(game_id, "squad")["models"][0]["model_id"]

        error = rejected(game_id, "move-model", unit_id="squad", model_id=model_id, x=11, y=10)

        assert error.status_code == 422
        assert stored_unit(game_id, "squad")["models"][0]["x"] == 9

    def test_cannot_move_through_a_friendly_unit(self):
        game_id = new_game(
            [make_unit("squad", 1, x=10), make_unit("friend", 1, x=13)],
            [make_unit("enemy", 2, x=60)],
            phase="Movement",
        )

        assert rejected(game_id, "move-unit", unit_id="squad", x=16, y=10).status_code == 422

    def test_whole_unit_move_translates_every_model(self):
        squad = make_unit("squad", 1, x=10)
        original_positions = [(model.x, model.y) for model in squad.models]
        game_id = new_game([squad], [make_unit("enemy", 2, x=60)], phase="Movement")

        act(game_id, "move-unit", unit_id="squad", x=13, y=10)

        moved = stored_unit(game_id, "squad")
        assert [
            (model["x"], model["y"]) for model in moved["models"]
        ] == [(x + 3, y) for x, y in original_positions]
        assert (moved["x"], moved["y"]) == (13, 10)

    def test_individual_model_move_updates_unit_center_and_keeps_coherency(self):
        game_id = self.movement_game()
        model = stored_unit(game_id, "squad")["models"][0]

        act(
            game_id,
            "move-model",
            unit_id="squad",
            model_id=model["model_id"],
            x=model["x"] + 0.5,
            y=model["y"],
        )

        moved = stored_unit(game_id, "squad")
        assert unit_is_coherent(BoardUnit(**moved))
        assert get_model_count(BoardUnit(**moved)) == 10
        assert moved["x"] == pytest.approx(10.05)

    def test_individual_model_move_rejects_broken_coherency_without_mutating_state(self):
        game_id = self.movement_game()
        model = stored_unit(game_id, "squad")["models"][0]
        original_position = (model["x"], model["y"])

        error = rejected(
            game_id,
            "move-model",
            unit_id="squad",
            model_id=model["model_id"],
            x=model["x"] - 2.5,
            y=model["y"],
        )

        assert error.status_code == 400
        assert error.detail == "Invalid move: Model would break Unit Coherency."
        assert (
            stored_unit(game_id, "squad")["models"][0]["x"],
            stored_unit(game_id, "squad")["models"][0]["y"],
        ) == original_position

    def test_end_turn_removes_most_isolated_models_and_returns_a_combat_log(self):
        squad = make_unit(
            "squad",
            1,
            x=10,
            y=10,
            current_wounds=3,
            max_wounds=3,
            max_models=3,
            models=[
                {"model_id": "near-1", "x": 10, "y": 10, "z": 0, "wounds": 1},
                {"model_id": "near-2", "x": 11.5, "y": 10, "z": 0, "wounds": 1},
                {"model_id": "isolated", "x": 20, "y": 10, "z": 0, "wounds": 1},
            ],
        )
        game_id = new_game(
            [squad],
            [make_unit("enemy", 2, x=60)],
            phase="Shooting",
        )

        response = act(game_id, "end-turn")

        moved = stored_unit(game_id, "squad")
        assert [model["model_id"] for model in moved["models"]] == ["near-1", "near-2"]
        assert moved["current_wounds"] == 2
        assert response["coherency_log"] == [
            "squad lost model isolated to regain Unit Coherency."
        ]

    def test_individual_model_moves_share_the_original_movement_allowance(self):
        game_id = new_game(
            [make_unit("solo", 1, x=10, max_models=1, model_count=1)],
            [make_unit("enemy", 2, x=60)],
            phase="Movement",
        )
        model_id = stored_unit(game_id, "solo")["models"][0]["model_id"]

        act(game_id, "move-model", unit_id="solo", model_id=model_id, x=13, y=10)
        error = rejected(
            game_id,
            "move-model",
            unit_id="solo",
            model_id=model_id,
            x=16.5,
            y=10,
        )

        assert error.status_code == 422
        assert error.detail == "Cannot move there. Out of movement range."
        assert stored_unit(game_id, "solo")["models"][0]["x"] == 13

    def test_vertical_model_movement_counts_toward_movement_allowance(self):
        game_id = new_game(
            [make_unit("solo", 1, x=10, movement=3, max_models=1, model_count=1)],
            [make_unit("enemy", 2, x=60)],
            phase="Movement",
        )
        model_id = stored_unit(game_id, "solo")["models"][0]["model_id"]

        rejected_move = rejected(
            game_id,
            "move-model",
            unit_id="solo",
            model_id=model_id,
            x=10,
            y=10,
            z=3.1,
        )

        assert rejected_move.status_code == 422
        assert rejected_move.detail == "Cannot move there. Out of movement range."
        assert stored_unit(game_id, "solo")["models"][0]["z"] == 0

    def climber(self, movement: float) -> tuple[str, str]:
        """A lone infantry model at (10, 10), 3" from the RUIN's second-floor spot at (13, 10)."""
        game_id = new_game(
            [make_unit("solo", 1, x=10, movement=movement, max_models=1, model_count=1, keywords=["INFANTRY"])],
            [make_unit("enemy", 2, x=60)],
            phase="Movement",
        )
        stored(game_id)["terrain"] = [RUIN]
        return game_id, stored_unit(game_id, "solo")["models"][0]["model_id"]

    def test_a_model_can_move_from_the_ground_onto_a_second_floor_platform(self):
        game_id, model_id = self.climber(movement=6)

        # 3" across plus 3" up uses exactly the 6" Movement characteristic.
        act(game_id, "move-model", unit_id="solo", model_id=model_id, x=13, y=10, z=3)

        moved = stored_unit(game_id, "solo")
        assert moved["models"][0]["z"] == 3
        assert moved["z"] == 3

    def test_climbing_counts_in_full_against_the_movement_characteristic(self):
        game_id, model_id = self.climber(movement=5)

        # In a straight line this is only 4.2", but 3" across plus 3" up is 6".
        error = rejected(game_id, "move-model", unit_id="solo", model_id=model_id, x=13, y=10, z=3)

        assert error.status_code == 422
        assert error.detail == "Cannot move there. Out of movement range."
        assert stored_unit(game_id, "solo")["models"][0]["z"] == 0

    def test_a_six_inch_move_can_climb_three_inches_but_not_six_after_moving_across(self):
        game_id, model_id = self.climber(movement=6)

        error = rejected(game_id, "move-model", unit_id="solo", model_id=model_id, x=13, y=10, z=6)

        assert error.status_code == 422
        assert error.detail == "Cannot move there. Out of movement range."
        assert stored_unit(game_id, "solo")["models"][0]["z"] == 0
        act(game_id, "move-model", unit_id="solo", model_id=model_id, x=13, y=10, z=3)
        assert stored_unit(game_id, "solo")["models"][0]["z"] == 3

    def test_jumping_down_also_counts_against_movement(self):
        game_id, model_id = self.climber(movement=6)
        model = stored_unit(game_id, "solo")["models"][0]
        model["x"], model["z"] = 13, 6  # Starts the turn on the third floor.

        error = rejected(game_id, "move-model", unit_id="solo", model_id=model_id, x=10, y=10, z=0)
        assert error.status_code == 422

        # Dropping 3" to the floor below and stepping 3" across is fine.
        act(game_id, "move-model", unit_id="solo", model_id=model_id, x=16, y=10, z=3)
        assert stored_unit(game_id, "solo")["models"][0]["z"] == 3

    def test_a_ground_model_is_not_on_the_floor_above_it_until_its_z_changes(self):
        game_id = new_game(
            [make_unit("solo", 1, x=10, movement=6, max_models=1, model_count=1, keywords=["INFANTRY"])],
            [make_unit("enemy", 2, x=60)],
            phase="Movement",
        )
        stored(game_id)["terrain"] = [RUIN]
        model_id = stored_unit(game_id, "solo")["models"][0]["model_id"]
        ruins = [Terrain(**RUIN)]

        # Moving under the platform without a z leaves the model on the ground floor.
        act(game_id, "move-model", unit_id="solo", model_id=model_id, x=13, y=10)
        model = stored_unit(game_id, "solo")["models"][0]
        assert model["z"] == 0
        assert floor_under_model(ruins, model["x"], model["y"], model["z"]) is None

        # A z between two floors is not a surface the model can stand on.
        error = rejected(game_id, "move-model", unit_id="solo", model_id=model_id, x=13, y=10, z=1.5)
        assert error.status_code == 422
        assert stored_unit(game_id, "solo")["models"][0]["z"] == 0

        # Only setting z to the floor's height puts the model on the second floor.
        act(game_id, "move-model", unit_id="solo", model_id=model_id, x=13, y=10, z=3)
        model = stored_unit(game_id, "solo")["models"][0]
        piece, floor = floor_under_model(ruins, model["x"], model["y"], model["z"])
        assert piece.id == "ruin"
        assert floor["z_height"] == 3

    def test_a_model_cannot_hover_above_open_ground(self):
        game_id = new_game(
            [make_unit("solo", 1, x=10, movement=6, max_models=1, model_count=1)],
            [make_unit("enemy", 2, x=60)],
            phase="Movement",
        )
        model_id = stored_unit(game_id, "solo")["models"][0]["model_id"]

        error = rejected(game_id, "move-model", unit_id="solo", model_id=model_id, x=10, y=10, z=3)

        assert error.status_code == 422
        assert error.detail == "Models must stand on the ground or on a terrain floor at that height."
        assert stored_unit(game_id, "solo")["models"][0]["z"] == 0

    def test_moving_a_model_more_than_five_inches_above_its_squad_breaks_coherency(self):
        squad = make_unit(
            "squad", 1, x=13, movement=10, max_models=2, model_count=2, current_wounds=2, max_wounds=2,
            keywords=["INFANTRY"],
            models=[
                {"model_id": "squad:model-1", "x": 13, "y": 10, "z": 0, "wounds": 1},
                {"model_id": "squad:model-2", "x": 14, "y": 10, "z": 0, "wounds": 1},
            ],
        )
        game_id = new_game([squad], [make_unit("enemy", 2, x=60)], phase="Movement")
        stored(game_id)["terrain"] = [RUIN]

        # Third floor: 6" above the model left on the ground.
        error = rejected(game_id, "move-model", unit_id="squad", model_id="squad:model-2", x=14, y=10, z=6)
        assert error.status_code == 400
        assert error.detail == "Invalid move: Model would break Unit Coherency."
        assert stored_unit(game_id, "squad")["models"][1]["z"] == 0

        # Second floor: 3" above, within the 5" vertical limit.
        act(game_id, "move-model", unit_id="squad", model_id="squad:model-2", x=14, y=10, z=3)
        assert stored_unit(game_id, "squad")["models"][1]["z"] == 3

    def test_individual_model_footprint_cannot_squeeze_through_a_narrow_gap(self):
        land_raider = make_unit(
            "land-raider",
            1,
            x=5,
            y=11.5,
            max_models=1,
            model_count=1,
            current_wounds=16,
            max_wounds=16,
            base_size=5.0,
            keywords=["VEHICLE"],
        )
        game_id = new_game(
            [land_raider],
            [make_unit("enemy", 2, x=60)],
            phase="Movement",
        )
        state = stored(game_id)
        state["terrain"] = [
            {
                "id": "upper-building",
                "x": 10,
                "y": 4,
                "width": 1,
                "depth": 10,
                "blocks_los": True,
                "type": "building",
                "height": 3,
                "breachable": False,
            },
            {
                "id": "lower-building",
                "x": 10,
                "y": 17,
                "width": 1,
                "depth": 10,
                "blocks_los": True,
                "type": "building",
                "height": 3,
                "breachable": False,
            },
        ]
        model_id = stored_unit(game_id, "land-raider")["models"][0]["model_id"]

        error = rejected(
            game_id,
            "move-model",
            unit_id="land-raider",
            model_id=model_id,
            x=9,
            y=11.5,
        )

        assert error.status_code == 422
        assert error.detail == "Cannot move through solid terrain."
        assert stored_unit(game_id, "land-raider")["models"][0]["x"] == 5

    def test_remain_stationary_is_stored(self):
        game_id = self.movement_game()

        act(game_id, "remain-stationary", unit_id="squad")

        assert stored_unit(game_id, "squad")["remained_stationary"] is True
        assert rejected(game_id, "move-unit", unit_id="squad", x=11, y=10).status_code == 409


class TestCharges:
    def test_a_unit_gets_one_charge_roll_per_turn(self):
        game_id = new_game(
            [make_unit("charger", 1, x=10)],
            [make_unit("target", 2, x=19)],
            phase="Charge",
            player_2_cp=0,
        )
        act(game_id, "declare-charge", attacker_id="charger")
        act(game_id, "charge", attacker_id="charger", target_id="target")

        assert rejected(game_id, "charge", attacker_id="charger", target_id="target").status_code == 409

    def test_charge_requires_a_server_roll_before_target_selection(self):
        game_id = new_game(
            [make_unit("charger", 1, x=10)],
            [make_unit("target", 2, x=19)],
            phase="Charge",
            player_2_cp=0,
        )

        assert rejected(game_id, "charge", attacker_id="charger", target_id="target").status_code == 409
        with patch("roster_creator.api.random.randint", side_effect=[2, 4]):
            result = act(game_id, "declare-charge", attacker_id="charger")
        assert result["charge_rolls"] == [2, 4]
        assert result["charge_total"] == 6
        assert act(game_id, "charge", attacker_id="charger", target_id="target")["charge_result"]["rolls"] == [2, 4]

    def test_client_cannot_claim_a_shorter_distance(self):
        game_id = new_game([make_unit("charger", 1, x=10)], [make_unit("target", 2, x=19)], phase="Charge")

        assert rejected(
            game_id, "charge", attacker_id="charger", target_id="target", distance=0,
        ).status_code == 422


class TestRollOff:
    def deployment_game(self) -> str:
        return new_game(
            [make_unit("a", 1, x=10, is_deployed=False)],
            [make_unit("b", 2, x=60, is_deployed=False)],
            phase="Deployment",
            turn=1,
        )

    def test_roll_off_is_rolled_by_the_server(self):
        game_id = self.deployment_game()
        with patch("roster_creator.api.random.randint", side_effect=[2, 5]):
            roll = act(game_id, "roll-off")["roll_off"]

        assert roll == {"p1": 2, "p2": 5, "winner": 2}

    def test_winner_chooses_deployment_order_once(self):
        game_id = self.deployment_game()
        with patch("roster_creator.api.random.randint", side_effect=[2, 5]):
            act(game_id, "roll-off")

        act(game_id, "choose-deployment-order", winner_role="defender")

        assert stored(game_id)["attacker_id"] == 1
        assert stored(game_id)["active_player"] == 1
        assert rejected(game_id, "choose-deployment-order", winner_role="attacker").status_code == 409

    def test_cannot_choose_without_a_winner(self):
        game_id = self.deployment_game()
        with patch("roster_creator.api.random.randint", side_effect=[3, 3]):
            act(game_id, "roll-off")

        assert rejected(game_id, "choose-deployment-order", winner_role="attacker").status_code == 409


class TestTransports:
    def transport_game(self) -> str:
        return new_game(
            [
                make_unit("rhino", 1, x=10, capacity=12, keywords=["Vehicle", "Transport"]),
                make_unit("squad", 1, x=12, keywords=["Infantry"]),
            ],
            [make_unit("enemy", 2, x=60)],
            phase="Movement",
        )

    def test_embark_and_disembark_on_the_server(self):
        game_id = self.transport_game()

        act(game_id, "embark", transport_id="rhino", passenger_id="squad")
        assert stored_unit(game_id, "squad")["is_embarked"] is True
        act(game_id, "disembark", transport_id="rhino", passenger_id="squad", x=12, y=10)

        squad = stored_unit(game_id, "squad")
        assert squad["is_embarked"] is False and squad["x"] == 12
        assert stored_unit(game_id, "rhino")["embarked_units"] == []

    def test_disembark_must_stay_near_the_transport(self):
        game_id = self.transport_game()
        act(game_id, "embark", transport_id="rhino", passenger_id="squad")

        assert rejected(
            game_id, "disembark", transport_id="rhino", passenger_id="squad", x=30, y=10,
        ).status_code == 422
