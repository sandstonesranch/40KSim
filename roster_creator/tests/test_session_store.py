"""SessionStore backends: the Redis store against fakeredis, and the backend switch."""
import asyncio
import json

import fakeredis
import pytest
from fastapi.testclient import TestClient

from roster_creator import api
from roster_creator.game_sessions import (
    PERSIST_DEBOUNCE_MS,
    GameStore,
    JsonSessionStore,
    PendingCombat,
    RedisSessionStore,
    SessionStore,
    create_session_store,
    redis_game_key,
    redis_player_key,
)

STATE = {"phase": "Deployment", "player_1_units": [], "player_2_units": []}
FACTIONS = {1: "astra-militarum", 2: "orks"}


@pytest.fixture
def server():
    return fakeredis.FakeServer()


def client_for(server):
    return fakeredis.FakeAsyncRedis(server=server, decode_responses=True)


def store_for(server, **options) -> RedisSessionStore:
    return RedisSessionStore(client=client_for(server), **options)


async def saved(server, key):
    return await client_for(server).get(key)


async def settle():
    """Let the debounced background save run."""
    await asyncio.sleep(PERSIST_DEBOUNCE_MS / 1000 * 3)


class TestRedisKeys:
    def test_a_new_game_and_its_token_are_written_under_the_vox_namespace(self, server):
        async def scenario():
            store = store_for(server)
            await store.start_persistence()
            session = store.create(STATE, FACTIONS, {1: "Blayde"})
            await settle()

            client = client_for(server)
            raw = await client.get(f"vox:game:{session.game_id}")
            token_1 = session.player_tokens[1]
            assert await client.get(f"vox:player:{token_1}") == session.game_id
            assert 0 < await client.ttl(f"vox:game:{session.game_id}") <= store.idle_timeout
            assert 0 < await client.ttl(f"vox:player:{token_1}") <= store.idle_timeout
            # Nothing else is written.
            assert sorted(await client.keys("*")) == sorted(
                [f"vox:game:{session.game_id}", f"vox:player:{token_1}"]
            )
            await store.stop_persistence()
            return session, json.loads(raw)

        session, payload = asyncio.run(scenario())
        assert payload["game_id"] == session.game_id
        assert payload["player_names"] == {"1": "Blayde", "2": "Player 2"}

    def test_the_saved_game_uses_the_json_file_schema(self, server):
        async def scenario():
            store = store_for(server)
            await store.start_persistence()
            session = store.create(STATE, FACTIONS)
            await store.stop_persistence()
            return session, json.loads(await saved(server, redis_game_key(session.game_id)))

        session, payload = asyncio.run(scenario())
        # Exactly what one entry of active_games.json holds, after a JSON round trip.
        expected = json.loads(json.dumps(GameStore._serialize_session(session)))
        expected.pop("last_used_at")
        assert {key: value for key, value in payload.items() if key != "last_used_at"} == expected

    def test_the_key_prefix_is_configurable(self, server):
        async def scenario():
            store = store_for(server, key_prefix="test")
            await store.start_persistence()
            session = store.create(STATE, FACTIONS)
            await store.stop_persistence()
            return session, await client_for(server).keys("*")

        session, keys = asyncio.run(scenario())
        assert f"test:game:{session.game_id}" in keys


class TestRedisRestart:
    def test_a_restarted_server_gets_every_game_back(self, server):
        async def first_run():
            store = store_for(server)
            await store.start_persistence()
            session = store.create(STATE, FACTIONS, {1: "Blayde", 2: "Ork Player"})
            session.issue_player_token(2)
            session.player_2_joined = True
            session.state_version = 7
            session.pending_combat = PendingCombat(
                attacker_id="guard", target_id="ork", attacker_team=1, target_team=2,
                is_melee=False, result={"hit_rolls": [6]}, revealed_stage="wound",
                rerolled_stages={"hit"},
            )
            session.model_move_origins = {"guard": {"model-1": (10.0, 10.0, 0.0)}}
            store.persist(session.game_id)
            await store.stop_persistence()
            return session

        async def second_run():
            store = store_for(server)
            await store.start_persistence()
            await store.stop_persistence()
            return store

        session = asyncio.run(first_run())
        restored = asyncio.run(second_run())

        loaded = restored.get(session.game_id)
        assert loaded.state == session.state
        assert loaded.player_tokens == session.player_tokens
        assert loaded.player_names == {1: "Blayde", 2: "Ork Player"}
        assert loaded.player_2_joined is True
        assert loaded.state_version == 7
        assert loaded.pending_combat.rerolled_stages == {"hit"}
        assert loaded.model_move_origins["guard"]["model-1"] == (10.0, 10.0, 0.0)
        assert restored.get_by_join_code(session.join_code) is loaded
        for token in session.player_tokens.values():
            assert restored.game_id_for_token(token) == session.game_id

    def test_unreadable_and_credential_less_games_are_skipped_without_blocking_startup(self, server, caplog):
        async def scenario():
            good = store_for(server)
            await good.start_persistence()
            session = good.create(STATE, FACTIONS)
            await good.stop_persistence()

            client = client_for(server)
            await client.set(redis_game_key("broken"), '{"sessions":[')
            legacy = json.loads(await client.get(redis_game_key(session.game_id)))
            legacy.update(game_id="legacy", join_code="LEGACY", player_tokens={})
            await client.set(redis_game_key("legacy"), json.dumps(legacy))

            restored = store_for(server)
            await restored.start_persistence()
            await restored.stop_persistence()
            return session, restored, await client.exists(redis_game_key("legacy"))

        caplog.set_level("WARNING", logger="roster_creator.game_sessions")
        session, restored, legacy_left = asyncio.run(scenario())
        assert len(restored) == 1
        assert session.game_id in restored
        assert "Skipping an unreadable saved game" in caplog.text
        # The legacy game is dropped from Redis, as the JSON store drops it from the file.
        assert legacy_left == 0

    def test_changes_made_before_startup_are_written_once_it_starts(self, server):
        async def scenario():
            store = store_for(server)
            session = store.create(STATE, FACTIONS)  # before the event loop task exists
            assert await saved(server, redis_game_key(session.game_id)) is None
            await store.start_persistence()
            await store.stop_persistence()
            return await saved(server, redis_game_key(session.game_id))

        assert asyncio.run(scenario()) is not None


class TestRedisTokenIndex:
    def test_a_rotated_token_replaces_the_old_key(self, server):
        async def scenario():
            store = store_for(server)
            await store.start_persistence()
            session = store.create(STATE, FACTIONS)
            await settle()
            old_token = session.player_tokens[1]

            new_token = session.rotate_player_token(1)
            # The in-memory index follows at once, before any save.
            assert store.game_id_for_token(new_token) == session.game_id
            assert store.game_id_for_token(old_token) is None

            store.persist(session.game_id)
            await store.stop_persistence()
            client = client_for(server)
            return (
                await client.get(redis_player_key(old_token)),
                await client.get(redis_player_key(new_token)),
                session.game_id,
            )

        old_value, new_value, game_id = asyncio.run(scenario())
        assert old_value is None
        assert new_value == game_id

    def test_player_two_joining_is_indexed(self, server):
        async def scenario():
            store = store_for(server)
            await store.start_persistence()
            session = store.create(STATE, FACTIONS)
            token_2 = session.issue_player_token(2)
            store.persist(session.game_id)
            await store.stop_persistence()
            return session.game_id, token_2, store, await saved(server, redis_player_key(token_2))

        game_id, token_2, store, indexed = asyncio.run(scenario())
        assert store.game_id_for_token(token_2) == game_id
        assert indexed == game_id

    def test_unknown_tokens_are_not_found(self, server):
        store = store_for(server)
        assert store.game_id_for_token("nope") is None


class TestRedisWrites:
    def test_only_the_named_game_is_written(self, server):
        async def scenario():
            store = store_for(server)
            await store.start_persistence()
            first = store.create(STATE, FACTIONS)
            second = store.create(STATE, FACTIONS)
            await settle()

            first.state["phase"] = "Movement"
            second.state["phase"] = "Shooting"  # changed in memory but not announced
            store.persist(first.game_id)
            await store.stop_persistence()
            return (
                json.loads(await saved(server, redis_game_key(first.game_id)))["state"]["phase"],
                json.loads(await saved(server, redis_game_key(second.game_id)))["state"]["phase"],
            )

        assert asyncio.run(scenario()) == ("Movement", "Deployment")

    def test_persist_with_no_game_named_writes_every_game(self, server):
        async def scenario():
            store = store_for(server)
            await store.start_persistence()
            games = [store.create(STATE, FACTIONS) for _ in range(2)]
            await settle()
            for game in games:
                game.state["phase"] = "Fight"
            store.persist()
            await store.stop_persistence()
            return [json.loads(await saved(server, redis_game_key(g.game_id)))["state"]["phase"] for g in games]

        assert asyncio.run(scenario()) == ["Fight", "Fight"]

    def test_clearing_and_evicting_delete_the_game_and_its_tokens(self, server):
        async def scenario():
            store = store_for(server, max_games=1)
            await store.start_persistence()
            evicted = store.create(STATE, FACTIONS)
            await settle()
            kept = store.create(STATE, FACTIONS)  # over the cap: the oldest goes
            await settle()
            client = client_for(server)
            after_evict = sorted(await client.keys("*"))

            store.clear()
            await store.stop_persistence()
            return evicted, kept, after_evict, await client.keys("*")

        evicted, kept, after_evict, after_clear = asyncio.run(scenario())
        assert after_evict == sorted([redis_game_key(kept.game_id), redis_player_key(kept.player_tokens[1])])
        assert redis_game_key(evicted.game_id) not in after_evict
        assert after_clear == []

    def test_a_failed_write_is_retried(self, server, monkeypatch):
        async def scenario():
            store = store_for(server)
            await store.start_persistence()
            real_write = store._write
            calls = []

            async def flaky_write(payloads, removed):
                calls.append(len(payloads))
                if len(calls) == 1:
                    raise ConnectionError("redis went away")
                await real_write(payloads, removed)

            monkeypatch.setattr(store, "_write", flaky_write)
            session = store.create(STATE, FACTIONS)
            await asyncio.sleep(PERSIST_DEBOUNCE_MS / 1000 * 5)
            await store.stop_persistence()
            return calls, await saved(server, redis_game_key(session.game_id))

        calls, value = asyncio.run(scenario())
        assert calls[:2] == [1, 1]
        assert value is not None

    def test_a_game_saved_in_redis_loads_from_a_json_file_and_back(self, server, tmp_path):
        """Rollback: one schema, so games move between backends unchanged."""
        async def to_redis():
            store = store_for(server)
            await store.start_persistence()
            session = store.create(STATE, FACTIONS, {1: "Blayde"})
            await store.stop_persistence()
            return session, json.loads(await saved(server, redis_game_key(session.game_id)))

        session, payload = asyncio.run(to_redis())
        path = tmp_path / "active_games.json"
        path.write_text(json.dumps({"version": 1, "sessions": [payload]}), encoding="utf-8")

        from_json = JsonSessionStore(persistence_path=path)
        assert from_json.get(session.game_id).player_tokens == session.player_tokens
        assert from_json.get(session.game_id).player_names[1] == "Blayde"

        # And the JSON file's entry, put back into an empty Redis, loads there.
        file_entry = json.loads(path.read_text(encoding="utf-8"))["sessions"][0]
        other = fakeredis.FakeServer()

        async def back_to_redis():
            await client_for(other).set(redis_game_key(session.game_id), json.dumps(file_entry))
            store = store_for(other)
            await store.start_persistence()
            await store.stop_persistence()
            return store

        assert asyncio.run(back_to_redis()).get(session.game_id).join_code == session.join_code


class TestTheAppOnRedis:
    def test_games_started_over_http_are_saved_to_redis(self, server, monkeypatch):
        store = store_for(server)
        monkeypatch.setattr(api, "ACTIVE_GAMES", store)
        roster = {
            "faction_id": "astra-militarum",
            "detachment_id": "none",
            "points_limit": 2000,
            "entries": [{"instance_id": "squad", "datasheet_id": "cadian-shock-troops", "size": 10}],
        }

        with TestClient(api.app) as client:
            created = client.post("/api/engine/start-game", json={"roster_1": roster, "roster_2": roster}).json()
            joined = client.post(f"/api/engine/join-game/{created['join_code']}", json={}).json()
            me = client.get(
                f"/api/engine/games/{created['game_id']}/me",
                headers={"Authorization": f"Bearer {joined['player_token']}"},
            )
        # Leaving the client stops the app, which writes everything outstanding.

        async def read():
            client = client_for(server)
            return (
                json.loads(await client.get(redis_game_key(created["game_id"]))),
                await client.get(redis_player_key(created["player_token"])),
                await client.get(redis_player_key(joined["player_token"])),
            )

        game, player_1, player_2 = asyncio.run(read())
        assert me.status_code == 200 and me.json()["player_id"] == 2
        assert game["player_2_joined"] is True
        assert player_1 == player_2 == created["game_id"]


class TestBackendChoice:
    def test_json_is_the_default(self, tmp_path):
        store = create_session_store(tmp_path / "games.json", environ={})
        assert isinstance(store, JsonSessionStore)
        assert isinstance(store, SessionStore)

    @pytest.mark.parametrize("value", ["json", " JSON ", ""])
    def test_json_can_be_chosen(self, tmp_path, value):
        store = create_session_store(tmp_path / "games.json", environ={"SESSION_BACKEND": value})
        assert isinstance(store, JsonSessionStore)

    def test_redis_can_be_chosen_without_connecting_yet(self, tmp_path):
        store = create_session_store(
            tmp_path / "games.json",
            environ={"SESSION_BACKEND": "redis", "REDIS_URL": "redis://example.invalid:6379/3"},
        )
        assert isinstance(store, RedisSessionStore)
        assert isinstance(store, SessionStore)
        assert store.url == "redis://example.invalid:6379/3"
        assert not (tmp_path / "games.json").exists()

    def test_an_unknown_backend_is_refused(self, tmp_path):
        with pytest.raises(ValueError, match="SESSION_BACKEND"):
            create_session_store(tmp_path / "games.json", environ={"SESSION_BACKEND": "postgres"})

    def test_the_app_uses_the_interface(self):
        assert isinstance(api.ACTIVE_GAMES, SessionStore)
