"""Player tokens: how they are made, rotated, checked on WebSockets and logged."""
import logging
import re

import pytest
from fastapi import HTTPException, WebSocketDisconnect
from fastapi.testclient import TestClient

from roster_creator import api
from roster_creator.api import ACTIVE_GAMES, EngineEndTurnRequest, app

TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")


@pytest.fixture(autouse=True)
def clear_games():
    persistence_path = ACTIVE_GAMES.persistence_path
    ACTIVE_GAMES.persistence_path = None
    ACTIVE_GAMES.clear()
    yield
    ACTIVE_GAMES.clear()
    ACTIVE_GAMES.persistence_path = persistence_path


def new_game():
    state = EngineEndTurnRequest(
        turn=1, phase="Command", active_player=1, player_1_units=[], player_2_units=[],
    ).model_dump()
    session = ACTIVE_GAMES.create(state, {1: "astra-militarum", 2: "orks"})
    session.issue_player_token(2)
    session.player_2_joined = True
    return session


def rotate(session, token: str) -> dict:
    return api.rotate_player_token(session.game_id, f"Bearer {token}")


def fetch_game(session, token: str, player_id: int = 1) -> dict:
    return api.get_engine_game(session.game_id, player_id, f"Bearer {token}")


def socket_url(session, player_id: int, token: str | None) -> str:
    url = f"/ws/game/{session.game_id}/{player_id}"
    return url if token is None else f"{url}?token={token}"


def close_code(client: TestClient, url: str) -> int:
    """Connect and return the code the server closes the socket with."""
    with client.websocket_connect(url) as socket:
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    return closed.value.code


class TestTokenGeneration:
    def test_tokens_are_43_character_url_safe_strings_from_secrets(self):
        session = new_game()

        assert all(TOKEN_PATTERN.match(token) for token in session.player_tokens.values())
        assert session.player_tokens[1] != session.player_tokens[2]


class TestRotation:
    def test_rotation_returns_a_fresh_token_for_the_same_player(self):
        session = new_game()
        old_token = session.player_tokens[1]

        body = rotate(session, old_token)

        assert body["player_id"] == 1
        assert TOKEN_PATTERN.match(body["player_token"])
        assert body["player_token"] != old_token
        assert session.player_tokens[1] == body["player_token"]

    def test_the_old_token_is_rejected_after_rotation(self):
        session = new_game()
        old_token = session.player_tokens[1]
        new_token = rotate(session, old_token)["player_token"]

        with pytest.raises(HTTPException) as error:
            fetch_game(session, old_token)
        assert error.value.status_code == 401
        # The old token cannot be used to rotate again either.
        with pytest.raises(HTTPException):
            rotate(session, old_token)
        # The new one works.
        assert fetch_game(session, new_token)["player_id"] == 1

    def test_the_old_token_cannot_open_a_websocket_after_rotation(self):
        session = new_game()
        old_token = session.player_tokens[1]
        new_token = rotate(session, old_token)["player_token"]

        with TestClient(app) as client:
            assert close_code(client, socket_url(session, 1, old_token)) == 4001
            with client.websocket_connect(socket_url(session, 1, new_token)) as socket:
                assert socket.receive_json()["type"] == "snapshot"

    def test_rotating_one_player_leaves_the_other_alone(self):
        session = new_game()
        player_2_token = session.player_tokens[2]

        rotate(session, session.player_tokens[1])

        assert session.player_tokens[2] == player_2_token
        assert fetch_game(session, player_2_token, player_id=2)["player_id"] == 2

    def test_a_socket_opened_with_the_old_token_is_closed(self):
        session = new_game()
        old_token = session.player_tokens[1]

        with TestClient(app) as client:
            with client.websocket_connect(socket_url(session, 1, old_token)) as socket:
                assert socket.receive_json()["type"] == "snapshot"
                rotate(session, old_token)
                with pytest.raises(WebSocketDisconnect) as closed:
                    socket.receive_json()

        assert closed.value.code == 4002

    def test_rotation_needs_a_valid_token(self):
        session = new_game()

        with pytest.raises(HTTPException) as missing:
            api.rotate_player_token(session.game_id, None)
        with pytest.raises(HTTPException) as invalid:
            rotate(session, "not-a-real-token")

        assert missing.value.status_code == 401
        assert invalid.value.status_code == 401


class TestWebSocketAuth:
    @pytest.mark.parametrize("token", [None, "", "not-a-real-token"])
    def test_missing_or_invalid_tokens_are_closed_with_4001(self, token):
        session = new_game()

        with TestClient(app) as client:
            assert close_code(client, socket_url(session, 1, token)) == 4001

    def test_the_other_players_token_is_closed_with_4001(self):
        session = new_game()

        with TestClient(app) as client:
            assert close_code(client, socket_url(session, 1, session.player_tokens[2])) == 4001

    def test_a_second_connection_replaces_the_first_with_4003(self):
        session = new_game()
        url = socket_url(session, 1, session.player_tokens[1])

        with TestClient(app) as client:
            with client.websocket_connect(url) as first:
                first.receive_json()
                with client.websocket_connect(url) as second:
                    assert second.receive_json()["type"] == "snapshot"
                    with pytest.raises(WebSocketDisconnect) as closed:
                        first.receive_json()

        assert closed.value.code == 4003


class TestLogging:
    def test_only_a_token_prefix_is_logged(self, caplog):
        caplog.set_level(logging.INFO)
        session = new_game()
        old_token = session.player_tokens[1]
        new_token = rotate(session, old_token)["player_token"]
        with pytest.raises(HTTPException):
            fetch_game(session, old_token)

        logged = "\n".join(record.getMessage() for record in caplog.records)
        for token in (old_token, new_token, session.player_tokens[2]):
            assert token not in logged
            assert token[:6] in logged
        assert all(record.levelno == logging.INFO for record in caplog.records if "token" in record.getMessage())

    def test_uvicorn_handshake_lines_are_redacted(self):
        token = new_game().player_tokens[1]
        record = logging.LogRecord(
            "uvicorn.error", logging.INFO, __file__, 1,
            '%s - "WebSocket %s" [accepted]',
            ("127.0.0.1:5000", f"/ws/game/abc/1?token={token}"),
            None,
        )

        api.RedactPlayerTokens().filter(record)

        assert token not in record.getMessage()
        assert f"token={token[:6]}…" in record.getMessage()


class TestWhoAmI:
    """GET /api/engine/games/{game_id}/me: how a client checks a saved session on load."""

    def me(self, client: TestClient, game_id: str, token: str | None):
        headers = {} if token is None else {"Authorization": f"Bearer {token}"}
        return client.get(f"/api/engine/games/{game_id}/me", headers=headers)

    def test_a_valid_token_returns_its_player(self):
        session = new_game()
        session.player_names[2] = "Warboss"

        with TestClient(app) as client:
            response = self.me(client, session.game_id, session.player_tokens[2])

        assert response.status_code == 200
        assert response.json() == {
            "game_id": session.game_id,
            "player_id": 2,
            "display_name": "Warboss",
            "join_code": session.join_code,
            "player_2_joined": True,
            "game_configured": False,
        }

    @pytest.mark.parametrize("token", [None, "not-a-real-token"])
    def test_a_missing_or_unknown_token_is_401(self, token):
        session = new_game()

        with TestClient(app) as client:
            assert self.me(client, session.game_id, token).status_code == 401

    def test_a_rotated_token_is_401(self):
        session = new_game()
        old_token = session.player_tokens[1]
        rotate(session, old_token)

        with TestClient(app) as client:
            assert self.me(client, session.game_id, old_token).status_code == 401

    def test_a_game_that_no_longer_exists_is_404(self):
        session = new_game()
        token = session.player_tokens[1]
        ACTIVE_GAMES.clear()

        with TestClient(app) as client:
            assert self.me(client, session.game_id, token).status_code == 404
