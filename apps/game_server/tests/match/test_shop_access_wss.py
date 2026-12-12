from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.app import create_app
from mobachess_server.room import runtime as runtime_module
from support.settings import settings
from support.ws import command, join, until


@pytest.mark.parametrize("side", (Side.WHITE, Side.BLACK))
def test_ordinary_buyer_is_rejected_over_wss_and_king_can_still_purchase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, side: Side
) -> None:
    def factory(*_: object) -> Game:
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(3, side, Body.ROOK, Position(2, 2)),
            ),
            active=side,
            clock=lambda: 0,
            castling_rights=frozenset(),
            mechanics=MechanicStates().with_state(
                GOLD, GoldState(white_halves=100, black_halves=100)
            ),
        )

    monkeypatch.setattr(runtime_module, "create_game", factory)
    with (
        TestClient(create_app(settings(tmp_path), clock=lambda: 0)) as client,
        client.websocket_connect("/ws") as white,
        client.websocket_connect("/ws") as black,
    ):
        match_id, version = join(white, black)
        actor, other = (white, black) if side is Side.WHITE else (black, white)
        denied = command(
            "BuyItem",
            {"piece_id": 3, "item_id": "WITHERED_BRANCH"},
            match_id=match_id,
            expected_version=version,
        )
        actor.send_json(denied)
        receipt = until(actor, "CommandResult", denied["request_id"])
        assert not receipt["payload"]["accepted"]
        assert receipt["payload"]["code"] == "SHOP_REQUIRES_HERO_OR_KING"
        unchanged = until(actor, "Snapshot")
        assert unchanged["state_version"] == version
        assert unchanged["payload"]["items"]["hero_shop_only"]
        assert not unchanged["payload"]["items"]["purchase_used"]
        assert unchanged["payload"]["economy"]["white_halves"] == 100
        assert unchanged["payload"]["economy"]["black_halves"] == 100
        king = 1 if side is Side.WHITE else 2
        purchase = command(
            "BuyItem",
            {"piece_id": king, "item_id": "WITHERED_BRANCH"},
            match_id=match_id,
            expected_version=version,
        )
        actor.send_json(purchase)
        assert until(actor, "CommandResult", purchase["request_id"])["payload"]["accepted"]
        own = until(actor, "Snapshot")
        enemy = until(other, "Snapshot")
        while enemy["state_version"] < own["state_version"]:
            enemy = until(other, "Snapshot")
        assert own["state_version"] == enemy["state_version"] == version + 1
        assert own["payload"]["items"]["purchase_used"]
        assert own["payload"]["items"]["branch_stock"] == 2
        balance = "white_halves" if side is Side.WHITE else "black_halves"
        assert own["payload"]["economy"][balance] == 96
