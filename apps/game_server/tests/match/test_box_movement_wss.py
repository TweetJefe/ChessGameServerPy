from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.replay.engine import replay
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.app import create_app
from mobachess_server.room import runtime as runtime_module
from support.settings import settings
from support.ws import command, join, until


def test_box_can_be_selected_moved_and_replayed_over_wss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def setup():
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(3, Side.WHITE, Body.KNIGHT, Position(2, 2), "CLOWNGANGER"),
                Piece(4, Side.WHITE, Body.PAWN, Position(2, 3)),
            ),
            clock=lambda: 0,
            castling_rights=frozenset(),
        )

    monkeypatch.setattr(runtime_module, "create_game", lambda *_: setup())
    app = create_app(settings(tmp_path), clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as white,
        client.websocket_connect("/ws") as black,
    ):
        match, version = join(white, black)
        cast = command(
            "CastAbility",
            {"piece_id": 3, "ability_id": "BOX", "target": {"row": 2, "column": 3}},
            match_id=match,
            expected_version=version,
        )
        white.send_json(cast)
        receipt = until(white, "CommandResult", cast["request_id"])
        assert receipt["payload"]["accepted"], receipt
        own = until(white, "Snapshot")
        until(black, "Snapshot")
        pawn = next(p for p in own["payload"]["pieces"] if p["id"] == 4)
        assert pawn["boxed"] and pawn["move_available"]
        query = command("GetTargets", {"piece_id": 4}, match_id=match)
        white.send_json(query)
        targets = until(white, "Targets", query["request_id"])
        assert {"row": 2, "column": 4} in targets["payload"]["targets"]
        until(white, "Snapshot")
        until(black, "Snapshot")
        move = command(
            "MovePiece",
            {"piece_id": 4, "destination": {"row": 2, "column": 4}},
            match_id=match,
            expected_version=own["state_version"],
        )
        white.send_json(move)
        receipt = until(white, "CommandResult", move["request_id"])
        assert receipt["payload"]["accepted"], receipt
        own = until(white, "Snapshot")
        enemy = until(black, "Snapshot")
        for snapshot in (own, enemy):
            pawn = next(p for p in snapshot["payload"]["pieces"] if p["id"] == 4)
            assert pawn["position"] == {"row": 2, "column": 4}
            assert pawn["boxed"] and pawn["boxed_through_turn"] == 3
        room = app.state.runtime.rooms[match]
        assert replay(room.replay.export_state()).export_state() == room.game.export_state()
