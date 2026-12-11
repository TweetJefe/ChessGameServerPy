from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.items.state import ITEMS, EquippedItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.app import create_app
from mobachess_server.room import runtime as runtime_module
from support.settings import settings
from support.ws import authenticate, command, join, until


@pytest.mark.parametrize("side", (Side.WHITE, Side.BLACK))
def test_readiness_is_public_after_root_spending_and_reconnect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, side: Side
) -> None:
    def factory(*_: object) -> Game:
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(3, side, Body.ROOK, Position(2, 2), "PUDGE", cooldown=2),
                Piece(5, side.opponent, Body.KNIGHT, Position(5, 4), "BOLOTNIK", ultimate_charge=3),
            ),
            active=side,
            mechanics=MechanicStates().with_state(
                ITEMS, ItemState(inventory=(EquippedItem(3, 0, "GINSENGS_ROOT"),))
            ),
            clock=lambda: 0,
            castling_rights=frozenset(),
        )

    monkeypatch.setattr(runtime_module, "create_game", factory)
    app = create_app(settings(tmp_path), clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as white,
        client.websocket_connect("/ws") as black,
    ):
        match_id, version = join(white, black)
        actor, enemy = (white, black) if side is Side.WHITE else (black, white)
        for kind, payload, ready in (
            ("ResumeMatch", {}, False),
            ("UseItem", {"piece_id": 3, "slot": 0}, True),
            ("CastAbility", {"piece_id": 3, "ability_id": "EBISU_LUCK"}, False),
        ):
            request = command(kind, payload, match_id=match_id, expected_version=version)
            actor.send_json(request)
            receipt = until(actor, "CommandResult", request["request_id"])
            assert receipt["payload"]["accepted"], receipt
            own = until(actor, "Snapshot")
            other = until(enemy, "Snapshot")
            assert own["state_version"] == other["state_version"]
            version = own["state_version"]
            for view in (own, other):
                pieces = {p["id"]: p for p in view["payload"]["pieces"]}
                assert pieces[3]["ultimate_ready"] is ready
                assert pieces[5]["ultimate_ready"]
                for piece in pieces.values():
                    if piece["side"] != view["payload"]["viewer_side"]:
                        assert not piece["resources_visible"]
                        assert piece["ultimate_charge"] == piece["cooldown"] == 0

        with client.websocket_connect("/ws") as replacement:
            authenticate(replacement, "alice-local" if side is Side.WHITE else "bob-local")
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            assert until(replacement, "CommandResult")["payload"]["accepted"]
            assert until(replacement, "Snapshot") == own
