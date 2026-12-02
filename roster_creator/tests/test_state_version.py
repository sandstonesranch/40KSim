"""state_version: every broadcast carries a higher version, and an action made against an
old view of the game is refused with 409 and the current state."""
import time

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from roster_creator import api
from roster_creator.api import ACTIVE_GAMES, EngineActionRequest, EnginePlayerNameRequest, app
from roster_creator.game_sessions import GameStore

from test_game_sessions import ENDPOINTS, act, make_unit, new_game, stored


@pytest.fixture(autouse=True)
def clear_games():
    persistence_path = ACTIVE_GAMES.persistence_path
    ACTIVE_GAMES.persistence_path = None
    ACTIVE_GAMES.clear()
    yield
    ACTIVE_GAMES.clear()
    ACTIVE_GAMES.persistence_path = persistence_path


def act_seen(game_id: str, action: str, player_id: int, seen: int | None, **action_data) -> dict:
    """Act as a client that was looking at state_version `seen`."""
    session = ACTIVE_GAMES.get(game_id)
    request = EngineActionRequest(
        game_id=game_id, player_id=player_id, action_data=action_data, client_view_version=seen,
    )
    authorized = api.authenticated_engine_action(request, f"Bearer {session.player_tokens[player_id]}")
    return ENDPOINTS[f"/api/engine/{action}"](authorized)


def rename(game_id: str, player_id: int, name: str) -> dict:
    session = ACTIVE_GAMES.get(game_id)
    return api.update_engine_player_name(
        game_id,
        EnginePlayerNameRequest(player_id=player_id, display_name=name),
        f"Bearer {session.player_tokens[player_id]}",
    )


def shooting_game() -> str:
    return new_game(
        [make_unit("shooter", 1, x=10, model_count=1, max_models=1)],
        [make_unit("target", 2, x=20)],
    )


class TestStaleActions:
    def test_an_action_against_an_old_view_is_refused_with_the_current_state(self):
        game_id = shooting_game()
        session = ACTIVE_GAMES.get(game_id)
        seen_by_player_1 = session.state_version

        # Player 2 changes the game a moment before Player 1's action arrives.
        renamed = rename(game_id, 2, "Warboss")
        assert renamed["state_version"] == seen_by_player_1 + 1

        with pytest.raises(HTTPException) as refused:
            act_seen(game_id, "start-charge", 1, seen_by_player_1)

        error = refused.value
        assert error.status_code == 409
        assert error.detail["detail"] == "stale"
        assert error.detail["client_view_version"] == seen_by_player_1
        # The current state comes with the refusal, so the client resyncs in one round trip.
        assert error.detail["state_version"] == seen_by_player_1 + 1
        current_state = error.detail["game_state"]
        assert current_state["phase"] == "Shooting"
        assert current_state["display_names"]["2"] == "Warboss"
        assert error.detail["player_names"][2] == "Warboss"  # "2" once encoded as JSON
        # It is the acting player's view, filtered like any reply (no hidden deck).
        assert current_state["secondary_deck"] == []
        # Nothing happened: the phase did not move and no new version was issued.
        assert stored(game_id)["phase"] == "Shooting"
        assert session.state_version == seen_by_player_1 + 1

        # After resyncing, the same action goes through.
        accepted = act_seen(game_id, "start-charge", 1, error.detail["state_version"])
        assert accepted["game_state"]["phase"] == "Charge"
        assert accepted["state_version"] == seen_by_player_1 + 2

    def test_two_actions_sent_from_the_same_view_only_the_first_counts(self):
        game_id = shooting_game()
        seen = ACTIVE_GAMES.get(game_id).state_version

        act_seen(game_id, "start-charge", 1, seen)
        with pytest.raises(HTTPException) as refused:
            # A double click: the second request was sent before the first one's reply.
            act_seen(game_id, "start-charge", 1, seen)

        assert refused.value.status_code == 409
        assert refused.value.detail["detail"] == "stale"
        assert stored(game_id)["phase"] == "Charge"

    def test_a_version_the_server_never_issued_is_refused_too(self):
        # e.g. the server restarted from an older save; the client must resync, not act.
        game_id = shooting_game()
        ahead = ACTIVE_GAMES.get(game_id).state_version + 5

        with pytest.raises(HTTPException) as refused:
            act_seen(game_id, "start-charge", 1, ahead)

        assert refused.value.status_code == 409
        assert stored(game_id)["phase"] == "Shooting"

    def test_the_current_view_is_accepted(self):
        game_id = shooting_game()
        seen = ACTIVE_GAMES.get(game_id).state_version

        result = act_seen(game_id, "start-charge", 1, seen)

        assert result["game_state"]["phase"] == "Charge"

    def test_actions_without_a_version_are_not_checked(self):
        game_id = shooting_game()
        rename(game_id, 2, "Warboss")

        assert act_seen(game_id, "start-charge", 1, None)["game_state"]["phase"] == "Charge"

    def test_a_negative_version_is_invalid(self):
        with pytest.raises(ValueError):
            EngineActionRequest(game_id="g", player_id=1, client_view_version=-1)

    def test_the_stale_check_runs_before_the_game_over_check(self):
        # The client is told to resync rather than given an error about an old state.
        game_id = new_game(winner="Player 1")
        session = ACTIVE_GAMES.get(game_id)
        session.next_state_version()

        with pytest.raises(HTTPException) as refused:
            act_seen(game_id, "end-turn", 1, 0)

        assert refused.value.detail["detail"] == "stale"


class TestVersions:
    def test_a_refused_action_does_not_change_the_version(self):
        game_id = shooting_game()
        session = ACTIVE_GAMES.get(game_id)
        before = session.state_version

        with pytest.raises(HTTPException):
            act(game_id, "start-fight")  # Not the Charge phase yet.

        assert session.state_version == before

    def test_the_version_survives_a_restart(self, tmp_path):
        game_id = shooting_game()
        session = ACTIVE_GAMES.get(game_id)
        for _ in range(3):
            session.next_state_version()

        restored = GameStore._deserialize_session(
            GameStore._serialize_session(session), time.time(), time.monotonic(),
        )

        assert restored.state_version == 3

    def test_old_saves_without_a_version_start_at_zero(self):
        session = ACTIVE_GAMES.get(shooting_game())
        serialized = GameStore._serialize_session(session)
        del serialized["state_version"]

        restored = GameStore._deserialize_session(serialized, time.time(), time.monotonic())

        assert restored.state_version == 0

    def test_every_broadcast_carries_a_higher_version(self):
        game_id = shooting_game()
        session = ACTIVE_GAMES.get(game_id)
        session.player_2_joined = False

        with TestClient(app) as client:
            with client.websocket_connect(f"/ws/game/{game_id}/1?token={session.player_tokens[1]}") as player_1:
                snapshot = player_1.receive_json()
                assert snapshot["type"] == "snapshot"
                versions = [snapshot["state_version"]]

                joined_reply = api.join_engine_game(session.join_code)
                joined = player_1.receive_json()
                assert joined["type"] == "player_joined"
                # The joiner's reply and the broadcast describe the same version.
                assert joined_reply["state_version"] == joined["state_version"]
                versions.append(joined["state_version"])

                token_2 = ACTIVE_GAMES.get(game_id).player_tokens[2]
                with client.websocket_connect(f"/ws/game/{game_id}/2?token={token_2}") as player_2:
                    assert player_2.receive_json()["state_version"] == versions[-1]

                    reply = act_seen(game_id, "start-charge", 1, versions[-1])
                    update_1, update_2 = player_1.receive_json(), player_2.receive_json()
                    assert update_1["type"] == update_2["type"] == "state_update"
                    # Both players get the same version, and so does the actor's reply.
                    assert update_1["state_version"] == update_2["state_version"] == reply["state_version"]
                    versions.append(update_1["state_version"])

                    rename(game_id, 2, "Warboss")
                    versions.append(player_1.receive_json()["state_version"])
                    assert player_2.receive_json()["state_version"] == versions[-1]

                left = player_1.receive_json()
                assert left["type"] == "player_disconnected"
                versions.append(left["state_version"])

        assert versions == sorted(set(versions)), versions
        assert versions == list(range(versions[0], versions[0] + len(versions)))

    def test_reading_the_game_reports_the_version_without_raising_it(self):
        game_id = shooting_game()
        session = ACTIVE_GAMES.get(game_id)
        act(game_id, "start-charge")

        body = api.get_engine_game(game_id, 1, f"Bearer {session.player_tokens[1]}")

        assert body["state_version"] == session.state_version == 1
