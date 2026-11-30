"""Server-authoritative games: the client sends a game_id and an action, never state."""
from dataclasses import asdict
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
    ACTIVE_GAMES.clear()
    yield
    ACTIVE_GAMES.clear()


def act(game_id: str, action: str, **action_data) -> dict:
    """Call a route exactly as FastAPI would after parsing the JSON body."""
    request = EngineActionRequest(game_id=game_id, action_data=action_data)
    return ENDPOINTS[f"/api/engine/{action}"](request)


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
    return ACTIVE_GAMES.create(state, {1: "astra-militarum", 2: "orks"}).game_id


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
        assert stored(body["game_id"])["phase"] == body["game_state"]["phase"] == "Deployment"

    def test_each_game_gets_its_own_id(self):
        assert self.start()["game_id"] != self.start()["game_id"]

    def test_join_code_assigns_player_two_and_returns_the_current_state(self):
        created = self.start()

        joined = api.join_engine_game(created["join_code"].lower())

        assert joined["game_id"] == created["game_id"]
        assert joined["game_state"]["phase"] == created["game_state"]["phase"]
        assert joined["game_state"]["player_1_units"] == created["game_state"]["player_1_units"]
        assert joined["player_id"] == 2
        assert joined["player_2_joined"] is True
        assert ACTIVE_GAMES.get(created["game_id"]).player_2_joined is True

    def test_unknown_join_code_is_rejected(self):
        with pytest.raises(HTTPException) as error:
            api.join_engine_game("XXXXXX")

        assert error.value.status_code == 404

    def test_second_player_cannot_claim_an_occupied_seat(self):
        created = self.start()

        with TestClient(app) as client:
            api.join_engine_game(created["join_code"])
            with client.websocket_connect(f"/ws/game/{created['game_id']}/2") as player_2:
                assert player_2.receive_json()["type"] == "snapshot"
                with pytest.raises(HTTPException) as error:
                    api.join_engine_game(created["join_code"])

        assert error.value.status_code == 409

    def test_configuring_game_keeps_the_existing_room_and_updates_its_state(self):
        created = self.start()
        request = api.EngineGameSetupRequest(
            deployment_map="Hammer and Anvil",
            mission_mode="Matched Play",
        )

        configured = api.configure_engine_game(created["game_id"], request)

        assert configured["game_id"] == created["game_id"]
        assert configured["join_code"] == created["join_code"]
        assert configured["game_state"]["deployment_map"] == "Hammer and Anvil"
        assert stored(created["game_id"])["deployment_map"] == "Hammer and Anvil"

    def test_websocket_room_broadcasts_join_and_successful_action_updates(self):
        game_id = shooting_game()
        session = ACTIVE_GAMES.get(game_id)

        with TestClient(app) as client:
            with client.websocket_connect(f"/ws/game/{game_id}/1") as player_1:
                initial = player_1.receive_json()
                assert initial["type"] == "snapshot"
                assert initial["game_id"] == game_id

                api.join_engine_game(session.join_code)
                joined = player_1.receive_json()
                assert joined["type"] == "player_joined"
                assert joined["player_2_joined"] is True

                with client.websocket_connect(f"/ws/game/{game_id}/2") as player_2:
                    assert player_2.receive_json()["type"] == "snapshot"
                    act(game_id, "start-charge")

                    first_update = player_1.receive_json()
                    second_update = player_2.receive_json()
                    assert first_update["type"] == second_update["type"] == "state_update"
                    assert first_update["game_state"]["phase"] == "Charge"
                    assert second_update["game_state"]["phase"] == "Charge"
                left = player_1.receive_json()
                assert left["type"] == "player_left"
                assert left["player_2_joined"] is False

    def test_editing_the_returned_state_does_not_change_the_server(self):
        body = self.start()
        body["game_state"]["player_1_cp"] = 6
        body["game_state"]["player_1_vp"] = 100
        body["game_state"]["player_2_units"].clear()

        server = api.get_engine_game(body["game_id"])["game_state"]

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


class TestTheClientCannotSendState:
    def test_request_body_only_accepts_a_game_id_and_action_data(self):
        with pytest.raises(ValidationError):
            EngineActionRequest(game_id="x", action_data={}, game_state={"player_1_cp": 6})

    def test_state_fields_in_action_data_are_rejected(self):
        game_id = shooting_game(phase="Deployment")

        error = rejected(game_id, "deploy-unit", unit_id="shooter", x=10, y=5, player_1_cp=6)

        assert error.status_code == 422
        assert "player_1_cp" in error.detail
        assert stored(game_id)["player_1_cp"] == 0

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

    def test_a_unit_that_remained_stationary_does_not_trigger_overwatch(self):
        stationary = make_unit(
            "stationary",
            1,
            x=20,
            has_moved=True,
            remained_stationary=True,
        )
        shooter = make_unit("shooter", 2, x=12)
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
        assert next_player["secondary_hand"] == []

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
        assert body["game_state"]["secondary_discard_pile"] == [card]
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
        assert returned == stored(game_id)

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
            EngineActionRequest(game_id=game_id, action_data={}, game_state=doctored)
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
