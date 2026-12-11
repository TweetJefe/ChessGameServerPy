from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.state.models import Side
from mobachess_server.app import create_app
from mobachess_server.match.scenarios import create_game
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext
from mobachess_server.settings import Settings
from support.legacy_heroes import legacy_ebisu_registry
from support.ws import authenticate, command, join, public_board, until


@pytest.fixture
def next_clients(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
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
        local_mode=True,
        game_setup="next_three_heroes_demo",
        tick_seconds=1,
        result_directory=tmp_path,
    )
    with TestClient(create_app(settings, clock=lambda: 0)) as client:
        yield client


@pytest.mark.parametrize("resume_ticket", ["alice-local", "bob-local"])
def test_six_abilities_two_views_dedup_and_reconnect(
    next_clients: TestClient, resume_ticket: str
) -> None:
    with (
        next_clients.websocket_connect("/ws") as white,
        next_clients.websocket_connect("/ws") as black,
    ):
        match_id, version = join(white, black)

        def verify(first: dict[str, Any], other: Any) -> None:
            second = until(other, "Snapshot")
            while second["state_version"] < first["state_version"]:
                second = until(other, "Snapshot")
            assert second["state_version"] == first["state_version"]
            assert public_board(first) == public_board(second)
            for key in ("events", "economy", "lightning"):
                assert first["payload"][key] == second["payload"][key]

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
            piece: int,
            ability: str,
            row: int | None = None,
            column: int | None = None,
        ) -> dict[str, Any]:
            payload: dict[str, Any] = {"piece_id": piece, "ability_id": ability}
            if row is not None:
                payload["target"] = {"row": row, "column": column}
                query = command(
                    "GetAbilityTargets",
                    {"piece_id": piece, "ability_id": ability},
                    match_id=match_id,
                )
                player.send_json(query)
                targets = until(player, "AbilityTargets", query["request_id"])
                assert payload["target"] in targets["payload"]["targets"], targets
                assert targets["state_version"] == version
                verify(until(player, "Snapshot"), other)
            return act(player, other, "CastAbility", payload)

        def move(player: Any, other: Any, piece: int, row: int, column: int) -> dict[str, Any]:
            return act(
                player,
                other,
                "MovePiece",
                {"piece_id": piece, "destination": {"row": row, "column": column}},
            )

        chain = cast(white, black, 3, "CHAIN_LIGHTNING", 6, 1)
        assert chain["payload"]["lightning"]["charges"] == [
            {"caster_id": 3, "target_id": 7, "count": 1, "expires_after_turn": 5}
        ]
        move(white, black, 1, 1, 0)
        act(white, black, "EndTurn")
        yarn = cast(black, white, 5, "YARN", 1, 3)
        for piece_id in (8, 9):
            assert (
                next(p for p in yarn["payload"]["pieces"] if p["id"] == piece_id)[
                    "stunned_through_turn"
                ]
                == 5
            )
        move(black, white, 2, 6, 7)
        act(black, white, "EndTurn")
        storm = cast(white, black, 3, "THUNDERSTORM")
        assert 7 not in {p["id"] for p in storm["payload"]["pieces"]}
        assert storm["payload"]["lightning"]["charges"] == []
        assert storm["payload"]["economy"]["white_halves"] == 1
        move(white, black, 1, 2, 0)
        act(white, black, "EndTurn")
        pot = cast(black, white, 5, "CLAY_POT", 2, 4)
        potted = next(p for p in pot["payload"]["pieces"] if p["id"] == 10)
        assert potted["potted"] and potted["position"] == {"row": 2, "column": 4}
        move(black, white, 2, 7, 7)
        act(black, white, "EndTurn")
        request = command(
            "MovePiece",
            {"piece_id": 10, "destination": {"row": 3, "column": 4}},
            match_id=match_id,
            expected_version=version,
        )
        white.send_json(request)
        refusal = until(white, "CommandResult", request["request_id"])
        assert not refusal["payload"]["accepted"] and refusal["payload"]["code"] == "POTTED"
        unchanged = until(white, "Snapshot")
        assert unchanged["state_version"] == version
        assert next(p for p in public_board(unchanged) if p["id"] == 10) == next(
            p for p in public_board(pot) if p["id"] == 10
        )
        verify(unchanged, black)
        grapple = cast(white, black, 4, "GRAPPLE", 4, 1)
        assert next(p for p in grapple["payload"]["pieces"] if p["id"] == 4)["position"] == {
            "row": 3,
            "column": 1,
        }
        move(white, black, 1, 1, 0)
        act(white, black, "EndTurn")
        move(black, white, 2, 6, 7)
        act(black, white, "EndTurn")
        evolved = cast(white, black, 4, "EVOLVE")
        chrono = next(p for p in evolved["payload"]["pieces"] if p["id"] == 4)
        assert chrono["body"] == "BISHOP" and chrono["hero_id"] == "CHRONOMLIN"
        assert chrono["ultimate_charge"] == 0
        move(white, black, 1, 0, 0)
        final = act(white, black, "EndTurn")
        assert version == 21 and final["payload"]["turn_number"] == 8
        abilities = [
            e["ability_id"] for e in final["payload"]["events"] if e["kind"] == "ABILITY_USED"
        ]
        assert abilities == [
            "CHAIN_LIGHTNING",
            "YARN",
            "THUNDERSTORM",
            "CLAY_POT",
            "GRAPPLE",
            "EVOLVE",
        ]
        assert all(not p["stunned"] for p in final["payload"]["pieces"])
        socket = white if resume_ticket == "alice-local" else black
        socket.send_json(command("ResumeMatch", match_id=match_id))
        until(socket, "CommandResult")
        expected = until(socket, "Snapshot")
        until(black if socket is white else white, "Snapshot")
        with next_clients.websocket_connect("/ws") as replacement:
            authenticate(replacement, resume_ticket)
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            until(replacement, "CommandResult")
            assert until(replacement, "Snapshot") == expected


def test_next_demo_requires_explicit_local_mode() -> None:
    with pytest.raises(ValueError, match="local mode"):
        create_game(Settings(game_setup="next_three_heroes_demo"), clock=lambda: 0)


def test_eighteen_hero_default_and_recipient_projection_are_pure() -> None:
    game = create_game(Settings(local_mode=True, game_setup="heroes"), clock=lambda: 0)
    state = game.snapshot()
    heroes = {piece.hero_id for piece in state.pieces if piece.hero_id}
    assert heroes == {
        "PUDGE",
        "LUMESHARD",
        "BOUNTY_CROW",
        "ARES",
        "ZEUS",
        "CHRONOMLIN",
        "KIKIMORA",
        "FAUN",
        "BOLOTNIK",
        "MOLEMINER",
        "IZBA",
        "LESHY",
        "PHOENIX",
        "GINSENG",
        "STRIX",
        "SHIVA",
        "CLOWNGANGER",
        "SUN_WUKONG",
    }
    builder = PlayerViewBuilder()
    white = builder.build(state, ViewerContext("alice", Side.WHITE))
    black = builder.build(state, ViewerContext("bob", Side.BLACK))
    assert [
        {
            k: v
            for k, v in p.items()
            if k not in {"resources_visible", "move_available", "cooldown", "ultimate_charge"}
        }
        for p in white["pieces"]
    ] == [
        {
            k: v
            for k, v in p.items()
            if k not in {"resources_visible", "move_available", "cooldown", "ultimate_charge"}
        }
        for p in black["pieces"]
    ]
    assert white["lightning"] == black["lightning"] == {"charges": [], "pulses": []}
    assert game.snapshot() == state
