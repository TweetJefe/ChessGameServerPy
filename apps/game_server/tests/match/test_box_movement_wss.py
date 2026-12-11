from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.replay.engine import replay
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.app import create_app
from mobachess_server.room import runtime as runtime_module
from support.settings import settings
from support.ws import accepted, authenticate, command, join, until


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

        def perform(player, opponent, kind, payload=None):
            nonlocal version
            snapshot = accepted(player, kind, match, version, payload)
            version = snapshot["state_version"]
            until(opponent, "Snapshot")
            return snapshot

        def pawn(snapshot):
            return next(p for p in snapshot["payload"]["pieces"] if p["id"] == 4)

        def step(identity, row, column):
            return {"piece_id": identity, "destination": {"row": row, "column": column}}

        def targets(player, opponent):
            query = command("GetTargets", {"piece_id": 4}, match_id=match)
            player.send_json(query)
            result = until(player, "Targets", query["request_id"])
            until(player, "Snapshot")
            until(opponent, "Snapshot")
            return result["payload"]["targets"]

        own = perform(
            white,
            black,
            "CastAbility",
            {
                "piece_id": 3,
                "ability_id": "BOX",
                "target": {"row": 2, "column": 3},
            },
        )
        assert pawn(own)["boxed"] and not pawn(own)["move_available"]
        assert targets(white, black) == []
        perform(white, black, "MovePiece", step(1, 0, 1))
        perform(white, black, "EndTurn")
        perform(black, white, "MovePiece", step(2, 7, 6))
        perform(black, white, "EndTurn")

        own = perform(white, black, "MovePiece", step(1, 0, 0))
        assert own["payload"]["move_used"] and pawn(own)["move_available"]
        assert {"row": 2, "column": 4} in targets(white, black)

        move = command("MovePiece", step(4, 2, 4), match_id=match, expected_version=version)
        white.send_json(move)
        receipt = until(white, "CommandResult", move["request_id"])
        assert receipt["payload"]["accepted"]
        own = until(white, "Snapshot")
        other = until(black, "Snapshot")
        for snapshot in (own, other):
            assert pawn(snapshot)["position"] == {"row": 2, "column": 4}
            assert pawn(snapshot)["boxed_through_turn"] == 3
            assert snapshot["state_version"] == version + 1
        assert not pawn(own)["move_available"]

        # A retry returns the saved receipt; a fresh click is a new, rejected action.
        with client.websocket_connect("/ws") as resumed:
            authenticate(resumed, "alice-local")
            restored = until(resumed, "Snapshot")
            assert restored["state_version"] == version + 1
            assert not pawn(restored)["move_available"]
            resumed.send_json(move)
            assert until(resumed, "CommandResult", move["request_id"]) == receipt
            retry = command(
                "MovePiece", step(4, 2, 3), match_id=match, expected_version=version + 1
            )
            resumed.send_json(retry)
            denied = until(resumed, "CommandResult", retry["request_id"])
            assert denied["payload"]["code"] == "MOVE_ALREADY_USED"
            room = app.state.runtime.rooms[match]
            assert room.game.snapshot().version == version + 1
            assert replay(room.replay.export_state()).export_state() == room.game.export_state()
