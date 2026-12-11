"""Recipient projections and WSS acceptance/deduplication of the current volley."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.hero.bolotnik.definition import definition as bolotnik
from mobachess_core.hero.bolotnik.rules import BolotnikRules
from mobachess_core.hero.bolotnik.volley import BOLOTNIK_VOLLEY, BolotnikState
from mobachess_core.hero.defaults import default_registry as current_registry
from mobachess_core.hero.faun.mechanic import FAUN, FaunState, Invisibility
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.items.state import ITEMS, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.app import create_app
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext
from mobachess_server.settings import Settings
from support.ws import command, join, until


def default_registry() -> HeroRegistry:
    # Упорядоченные старые сценарии залпа явно сохраняют прежний радиус.
    return HeroRegistry(
        tuple(
            bolotnik(BolotnikRules(ultimate_radius=3)) if d.id == "BOLOTNIK" else d
            for d in current_registry().definitions
        )
    )


W, B = Side.WHITE, Side.BLACK


def volley_game(clock: Callable[[], int], *, hidden: bool = False) -> Game:
    mechanics = MechanicStates().with_state(BOLOTNIK_VOLLEY, BolotnikState(0))
    if hidden:
        mechanics = mechanics.with_state(FAUN, FaunState(invisible=((4, Invisibility(1, 5)),)))
        mechanics = mechanics.with_state(ITEMS, ItemState(immunities=((4, 5),)))
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, W, Body.KNIGHT, Position(3, 3), "BOLOTNIK", ultimate_charge=3),
            Piece(4, B, Body.KNIGHT, Position(6, 3), "FAUN" if hidden else None),
            Piece(5, B, Body.PAWN, Position(6, 2)),
            Piece(6, W, Body.PAWN, Position(2, 6)),
        ),
        mechanics=mechanics,
        clock=clock,
        castling_rights=frozenset(),
        registry=default_registry(),
    )


def test_manifest_contains_public_cells_but_no_hidden_ids_or_random_state() -> None:
    game = volley_game(lambda: 0, hidden=True)
    before = game.export_state()
    assert game.cast(W, 3, "AMBUSH").accepted
    after = game.export_state()
    builder = PlayerViewBuilder()
    white = builder.build(game.snapshot(), ViewerContext("alice", W))
    black = builder.build(game.snapshot(), ViewerContext("bob", B))
    assert 4 not in {p["id"] for p in white["pieces"]}
    assert 4 in {p["id"] for p in black["pieces"]}
    assert all(e["target_id"] != 4 for e in white["events"])
    for view in (white, black):
        marker = next(e for e in view["events"] if e["effect_type"] == "bolotnik.volley")
        assert marker["effect_attributes"] == {
            "origin": "3,3",
            "destinations": "6,3;6,2;2,6",
            "volley_sequence": "1",
        }
        serialized = json.dumps(view)
        assert "random_state" not in serialized and "mud_survivors" not in serialized
    assert game.export_state() == after and before != after


def test_wss_cast_keeps_ordered_manifest_and_duplicate_does_not_draw_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    game = volley_game(lambda: 0)
    monkeypatch.setattr("mobachess_server.room.runtime.create_game", lambda settings, clock: game)
    settings = Settings(
        local_mode=True, game_setup="terrain_trio_demo", tick_seconds=1, result_directory=tmp_path
    )
    with TestClient(create_app(settings, clock=lambda: 0)) as client:
        with client.websocket_connect("/ws") as white, client.websocket_connect("/ws") as black:
            match_id, version = join(white, black)
            request = command(
                "CastAbility",
                {"piece_id": 3, "ability_id": "AMBUSH"},
                match_id=match_id,
                expected_version=version,
            )
            white.send_json(request)
            receipt = until(white, "CommandResult", request["request_id"])
            assert receipt["payload"]["accepted"], receipt
            first = until(white, "Snapshot")
            other = until(black, "Snapshot")
            assert first["state_version"] == other["state_version"] == version + 1
            for response in (first, other):
                events = response["payload"]["events"]
                marker = next(e for e in events if e["effect_type"] == "bolotnik.volley")
                assert marker["effect_attributes"]["destinations"] == "6,3;6,2;2,6"
                captures = [e for e in events if e["effect_type"] == "legacy.bog_capture"]
                assert [e["target_id"] for e in captures] == [4, 5]
                assert [e["effect_attributes"]["launch_index"] for e in captures] == ["0", "1"]
                assert all(e["effect_attributes"]["volley_sequence"] == "1" for e in captures)
            original = game.export_state()
            white.send_json(request)
            assert until(white, "CommandResult", request["request_id"]) == receipt
            assert until(white, "Snapshot") == first
            assert until(black, "Snapshot") == other
            assert game.export_state() == original


@pytest.mark.parametrize("landing", [Position(4, 4), Position(2, 3), Position(2, 4)])
def test_check_clears_for_both_clients_when_ares_kills_checking_bolotnik(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, landing: Position
) -> None:
    game = Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 7)),
            Piece(2, B, Body.KING, Position(4, 5)),
            Piece(3, W, Body.KNIGHT, Position(2, 1), "BOLOTNIK", ultimate_charge=3),
            Piece(4, B, Body.BISHOP, landing, "ARES", ultimate_charge=1),
        ),
        mechanics=MechanicStates().with_state(BOLOTNIK_VOLLEY, BolotnikState(0)),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    monkeypatch.setattr("mobachess_server.room.runtime.create_game", lambda settings, clock: game)
    settings = Settings(
        local_mode=True,
        game_setup="terrain_trio_demo",
        tick_seconds=1,
        result_directory=tmp_path / "results",
        draft_directory=tmp_path / "drafts",
        room_directory=tmp_path / "rooms",
    )
    with TestClient(create_app(settings, clock=lambda: 0)) as client:
        with client.websocket_connect("/ws") as white, client.websocket_connect("/ws") as black:
            match_id, version = join(white, black)

            def perform(socket, kind, payload):
                request = command(kind, payload, match_id=match_id, expected_version=version)
                socket.send_json(request)
                receipt = until(socket, "CommandResult", request["request_id"])
                assert receipt["payload"]["accepted"], receipt
                return until(white, "Snapshot"), until(black, "Snapshot")

            checked = perform(
                white, "MovePiece", {"piece_id": 3, "destination": {"row": 3, "column": 3}}
            )
            for response in checked:
                assert response["payload"]["checked_sides"] == ["BLACK"]
            version = checked[0]["state_version"]
            cleared = perform(white, "CastAbility", {"piece_id": 3, "ability_id": "AMBUSH"})
            for response in cleared:
                assert response["payload"]["checked_sides"] == []
                assert not any(p["id"] in (3, 4) for p in response["payload"]["pieces"])
            pieces = {p.id: p for p in game.snapshot().pieces}
            assert pieces[3].position is pieces[4].position is None
            version = cleared[0]["state_version"]
            ended = perform(white, "EndTurn", {})
            assert all(response["payload"]["checked_sides"] == [] for response in ended)
            version = ended[0]["state_version"]
            moved = perform(
                black, "MovePiece", {"piece_id": 2, "destination": {"row": 5, "column": 5}}
            )
            assert all(response["payload"]["checked_sides"] == [] for response in moved)
