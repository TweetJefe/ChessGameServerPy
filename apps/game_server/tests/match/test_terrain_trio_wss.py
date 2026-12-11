from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_server.app import create_app
from mobachess_server.match.scenarios import create_game
from mobachess_server.settings import Settings
from support.legacy_heroes import legacy_ebisu_registry
from support.ws import authenticate, command, join, until


@pytest.fixture
def terrain_clients(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    def legacy_game(settings: Settings, clock: Any) -> Game:
        current = create_game(settings, clock)
        return Game.from_pieces(
            current.snapshot().pieces,
            clock=clock,
            seconds=settings.seconds,
            registry=legacy_ebisu_registry(),
        )

    monkeypatch.setattr("mobachess_server.room.runtime.create_game", legacy_game)
    settings = Settings(
        local_mode=True, game_setup="terrain_trio_demo", tick_seconds=1, result_directory=tmp_path
    )
    with TestClient(create_app(settings, clock=lambda: 0)) as client:
        yield client


@pytest.mark.parametrize("resume_ticket", ["alice-local", "bob-local"])
def test_terrain_actions_recipient_privacy_and_resume(
    terrain_clients: TestClient, resume_ticket: str
) -> None:
    with (
        terrain_clients.websocket_connect("/ws") as white,
        terrain_clients.websocket_connect("/ws") as black,
    ):
        match_id, version = join(white, black)
        views: dict[str, dict[str, Any]] = {}

        def verify(first: dict[str, Any], other: Any) -> None:
            second = until(other, "Snapshot")
            while second["state_version"] < first["state_version"]:
                second = until(other, "Snapshot")
            assert first["state_version"] == second["state_version"]
            views[first["payload"]["viewer_side"]] = first
            views[second["payload"]["viewer_side"]] = second
            for key in (
                "active_side",
                "turn_number",
                "move_used",
                "economy",
                "clock",
                "outcome",
            ):
                assert first["payload"][key] == second["payload"][key]
            for key in ("clouds", "mud", "blasts"):
                assert first["payload"]["terrain"][key] == second["payload"]["terrain"][key]

        def act(
            player: Any, other: Any, kind: str, payload: dict[str, Any] | None = None
        ) -> dict[str, Any]:
            nonlocal version
            request = command(kind, payload, match_id=match_id, expected_version=version)
            player.send_json(request)
            receipt = until(player, "CommandResult", request["request_id"])
            assert receipt["payload"]["accepted"], receipt
            state = until(player, "Snapshot")
            assert state["state_version"] == version + 1
            version = state["state_version"]
            verify(state, other)
            if kind == "CastAbility":
                player.send_json(request)
                assert until(player, "CommandResult", request["request_id"]) == receipt
                repeated = until(player, "Snapshot")
                assert repeated == state
                verify(repeated, other)
            return state

        def cast(
            player: Any,
            other: Any,
            actor: int,
            ability: str,
            row: int | None = None,
            column: int | None = None,
        ) -> dict[str, Any]:
            payload: dict[str, Any] = {"piece_id": actor, "ability_id": ability}
            if row is not None:
                payload["target"] = {"row": row, "column": column}
                query = command(
                    "GetAbilityTargets",
                    {"piece_id": actor, "ability_id": ability},
                    match_id=match_id,
                )
                player.send_json(query)
                response = until(player, "AbilityTargets", query["request_id"])
                assert payload["target"] in response["payload"]["targets"], response
                assert response["state_version"] == version
                verify(until(player, "Snapshot"), other)
            return act(player, other, "CastAbility", payload)

        def move(player: Any, other: Any, actor: int, row: int, column: int) -> dict[str, Any]:
            return act(
                player,
                other,
                "MovePiece",
                {"piece_id": actor, "destination": {"row": row, "column": column}},
            )

        cast(white, black, 3, "CLOUD", 3, 5)
        assert len(views["WHITE"]["payload"]["terrain"]["clouds"][0]["cells"]) == 9
        move(white, black, 1, 1, 7)
        act(white, black, "EndTurn")
        cast(black, white, 5, "PLANT_MINE")
        assert views["WHITE"]["payload"]["terrain"]["mines"] == []
        assert len(views["BLACK"]["payload"]["terrain"]["mines"]) == 1
        hidden_resources = next(p for p in views["WHITE"]["payload"]["pieces"] if p["id"] == 5)
        assert not hidden_resources["resources_visible"]
        assert hidden_resources["cooldown"] == hidden_resources["ultimate_charge"] == 0
        assert all(
            not a["available"] and a["code"] in {"WRONG_FIGURE_COLOR", "WRONG_PLAYER"}
            for a in hidden_resources["abilities"]
        )
        assert not views["WHITE"]["payload"]["ability_used"]
        assert views["BLACK"]["payload"]["ability_used"]
        assert all(e["ability_id"] != "PLANT_MINE" for e in views["WHITE"]["payload"]["events"])
        move(black, white, 5, 5, 5)
        act(black, white, "EndTurn")
        cast(white, black, 3, "INVISIBILITY")
        assert 3 not in {p["id"] for p in views["BLACK"]["payload"]["pieces"]}
        assert next(p for p in views["WHITE"]["payload"]["pieces"] if p["id"] == 3)["invisible"]
        move(white, black, 3, 4, 1)
        assert all(
            e["actor_id"] != 3 or e["kind"] != "MOVE" for e in views["BLACK"]["payload"]["events"]
        )
        act(white, black, "EndTurn")
        blast = cast(black, white, 5, "DETONATE", 5, 6)
        assert {5, 6}.isdisjoint(p["id"] for p in blast["payload"]["pieces"])
        assert blast["payload"]["terrain"]["blasts"][-1]["cells"] == [{"row": 5, "column": 6}]
        move(black, white, 2, 7, 6)
        act(black, white, "EndTurn")
        cast(white, black, 4, "MUD", 3, 0)
        mine = move(white, black, 7, 6, 5)
        assert 7 not in {p["id"] for p in mine["payload"]["pieces"]}
        assert mine["payload"]["terrain"]["mines"] == []
        assert any(e["effect_type"] == "legacy.mine_trigger" for e in mine["payload"]["events"])
        act(white, black, "EndTurn")
        bog = move(black, white, 8, 3, 0)
        assert 8 not in {p["id"] for p in bog["payload"]["pieces"]}
        assert next(p for p in bog["payload"]["pieces"] if p["id"] == 4)["position"] == {
            "row": 3,
            "column": 0,
        }
        act(black, white, "EndTurn")
        ambush = cast(white, black, 4, "AMBUSH")
        assert 4 not in {p["id"] for p in ambush["payload"]["pieces"]}
        assert len(ambush["payload"]["terrain"]["mud"]) == 2
        move(white, black, 3, 6, 2)
        assert 3 not in {p["id"] for p in views["BLACK"]["payload"]["pieces"]}
        act(white, black, "EndTurn")
        assert 3 in {p["id"] for p in views["BLACK"]["payload"]["pieces"]}
        move(black, white, 9, 3, 1)
        final = act(black, white, "EndTurn")
        assert version == 23 and final["payload"]["turn_number"] == 9
        assert {p["id"] for p in final["payload"]["pieces"]} == {1, 2, 3, 4}
        assert final["payload"]["economy"]["white_halves"] == 12
        assert final["payload"]["economy"]["black_halves"] == 10
        assert final["payload"]["terrain"]["clouds"] == []
        assert final["payload"]["terrain"]["mud"] == []
        assert all(
            e["actor_id"] != 3 or e["kind"] != "MOVE" for e in views["BLACK"]["payload"]["events"]
        )
        assert all(e["ability_id"] != "PLANT_MINE" for e in views["WHITE"]["payload"]["events"])
        expected = views["WHITE" if resume_ticket == "alice-local" else "BLACK"]
        with terrain_clients.websocket_connect("/ws") as replacement:
            authenticate(replacement, resume_ticket)
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            until(replacement, "CommandResult")
            assert until(replacement, "Snapshot") == expected
