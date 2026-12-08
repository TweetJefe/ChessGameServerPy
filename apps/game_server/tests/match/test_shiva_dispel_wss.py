from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, BountyMark, GoldState
from mobachess_core.hero.zeus.lightning import LIGHTNING, LightningCharge, LightningState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonState
from mobachess_core.replay.engine import replay
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.app import create_app
from mobachess_server.room import runtime as runtime_module
from support.settings import settings
from support.ws import authenticate, command, join, until


def test_dispel_targets_confirmed_statuses_retry_reconnect_and_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def setup():
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(3, Side.WHITE, Body.ROOK, Position(3, 2), "SHIVA"),
                Piece(
                    4, Side.WHITE, Body.PAWN, Position(3, 4), blind_turns=2, stunned_through_turn=5
                ),
                Piece(5, Side.BLACK, Body.ROOK, Position(5, 7), "ZEUS"),
                Piece(6, Side.BLACK, Body.PAWN, Position(6, 6), "BOUNTY_CROW"),
            ),
            clock=lambda: 0,
            castling_rights=frozenset(),
            mechanics=MechanicStates()
            .with_state(SUMMONS, SummonState(True))
            .with_state(LIGHTNING, LightningState((LightningCharge(5, 4, 2, 9),)))
            .with_state(GOLD, GoldState(marks=(BountyMark(6, 4, 9),))),
        )

    monkeypatch.setattr(runtime_module, "create_game", lambda *_: setup())
    app = create_app(settings(tmp_path), clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as white,
        client.websocket_connect("/ws") as black,
    ):
        match, version = join(white, black)
        query = command(
            "GetAbilityTargets", {"piece_id": 3, "ability_id": "shiva.lotus"}, match_id=match
        )
        white.send_json(query)
        targets = until(white, "AbilityTargets", query["request_id"])
        assert {"row": 3, "column": 4} in targets["payload"]["targets"]
        until(white, "Snapshot")
        until(black, "Snapshot")
        cast = command(
            "CastAbility",
            {"piece_id": 3, "ability_id": "shiva.lotus", "target": {"row": 3, "column": 4}},
            match_id=match,
            expected_version=version,
        )
        white.send_json(cast)
        receipt = until(white, "CommandResult", cast["request_id"])
        assert receipt["payload"]["accepted"], receipt
        own = until(white, "Snapshot")
        enemy = until(black, "Snapshot")
        for snapshot in (own, enemy):
            target = next(p for p in snapshot["payload"]["pieces"] if p["id"] == 4)
            assert not target["stunned"] and target["blind_turns"] == 0
            assert snapshot["payload"]["lightning"]["charges"] == []
            assert snapshot["payload"]["economy"]["marks"] == []
            assert snapshot["payload"]["final"]["lotuses"] == []
            assert all(p["body"] != "WARD" for p in snapshot["payload"]["pieces"])
            assert any(e["effect_type"] == "shiva.dispelled" for e in snapshot["payload"]["events"])
        white.send_json(cast)
        assert until(white, "CommandResult", cast["request_id"]) == receipt
        assert until(white, "Snapshot") == own
        room = app.state.runtime.rooms[match]
        assert replay(room.replay.export_state()).export_state() == room.game.export_state()
        with client.websocket_connect("/ws") as replacement:
            authenticate(replacement, "alice-local")
            replacement.send_json(command("ResumeMatch", match_id=match))
            until(replacement, "CommandResult")
            assert until(replacement, "Snapshot") == own
