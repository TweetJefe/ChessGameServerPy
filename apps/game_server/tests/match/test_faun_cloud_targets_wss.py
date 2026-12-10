"""The online and sandbox board receive a filled diamond, not sparse rays."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.hero.faun.mechanic import FAUN
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.app import create_app
from mobachess_server.settings import Settings
from support.ws import command, join, until


def test_cloud_target_query_and_cast_share_the_same_diamond(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, Side.WHITE, Body.KNIGHT, Position(3, 3), "FAUN"),
        ),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    monkeypatch.setattr("mobachess_server.room.runtime.create_game", lambda settings, clock: game)
    settings = Settings(local_mode=True, game_setup="terrain_trio_demo", result_directory=tmp_path)
    before = game.export_state()
    with TestClient(create_app(settings, clock=lambda: 0)) as client:
        with client.websocket_connect("/ws") as white, client.websocket_connect("/ws") as black:
            match_id, version = join(white, black)
            query = command(
                "GetAbilityTargets", {"piece_id": 3, "ability_id": "CLOUD"}, match_id=match_id
            )
            white.send_json(query)
            hints = until(white, "AbilityTargets", query["request_id"])
            expected = {(r, c) for r in range(8) for c in range(8) if abs(r - 3) + abs(c - 3) <= 2}
            assert {(p["row"], p["column"]) for p in hints["payload"]["targets"]} == expected
            assert len(expected) == 13
            until(white, "Snapshot")
            assert game.export_state() == before
            invalid = command(
                "CastAbility",
                {"piece_id": 3, "ability_id": "CLOUD", "target": {"row": 5, "column": 5}},
                match_id=match_id,
                expected_version=version,
            )
            white.send_json(invalid)
            receipt = until(white, "CommandResult", invalid["request_id"])
            assert not receipt["payload"]["accepted"]
            assert receipt["payload"]["code"] == "ABILITY_OUT_OF_RANGE"
            until(white, "Snapshot")
            assert game.export_state() == before
            valid = command(
                "CastAbility",
                {"piece_id": 3, "ability_id": "CLOUD", "target": {"row": 3, "column": 5}},
                match_id=match_id,
                expected_version=version,
            )
            white.send_json(valid)
            assert until(white, "CommandResult", valid["request_id"])["payload"]["accepted"]
            assert until(white, "Snapshot")["state_version"] == version + 1
            assert game.snapshot().mechanics.get(FAUN).clouds[0].center == Position(3, 5)
