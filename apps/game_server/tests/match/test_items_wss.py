from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldState
from mobachess_core.hero.faun.mechanic import FAUN, FaunState, Invisibility
from mobachess_core.hero.moleminer.mines import MINES, MineCell, MineState
from mobachess_core.items.state import ITEMS, BoardItem, EquippedItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.replay.engine import replay
from mobachess_core.state.models import (
    Body,
    ClockSnapshot,
    GameSnapshot,
    Outcome,
    Piece,
    Position,
    Side,
)
from mobachess_server.app import create_app
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext
from mobachess_server.room import runtime as runtime_module
from support.settings import settings
from support.ws import authenticate, command, join, until


def item_game() -> Game:
    return Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, Side.WHITE, Body.ROOK, Position(2, 2), "PUDGE"),
            Piece(4, Side.BLACK, Body.ROOK, Position(5, 5), "PUDGE"),
        ),
        mechanics=MechanicStates().with_state(GOLD, GoldState(white_halves=100, black_halves=100)),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )


def inventories(snapshot: dict[str, Any]) -> dict[int, list[str | None]]:
    return {
        entry["piece_id"]: entry["slots"] for entry in snapshot["payload"]["items"]["inventories"]
    }


def test_buy_query_use_dedup_private_inventory_recovery_and_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runtime_module, "create_game", lambda *_: item_game())
    config = settings(tmp_path)
    first = create_app(config, clock=lambda: 0)
    with (
        TestClient(first) as client,
        client.websocket_connect("/ws") as a,
        client.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        buy = command(
            "BuyItem",
            {"piece_id": 3, "item_id": "WITHERED_BRANCH"},
            match_id=match,
            expected_version=version,
        )
        a.send_json(buy)
        buy_receipt = until(a, "CommandResult", buy["request_id"])
        assert buy_receipt["payload"]["accepted"], buy_receipt
        own, other = until(a, "Snapshot"), until(b, "Snapshot")
        assert inventories(own)[3] == ["WITHERED_BRANCH", None, None]
        assert inventories(other)[3] == ["WITHERED_BRANCH", None, None]
        debit = own["payload"]["economy"]["history"][-1]
        assert (debit["kind"], debit["total_halves"]) == ("PURCHASE", -4)
        assert other["payload"]["economy"]["history"] == []
        assert {entry["item_id"] for entry in own["payload"]["items"]["catalog"]} == {
            "WITHERED_BRANCH",
            "GINSENGS_ROOT",
            "PIRATES_SIGHT",
            "LOST_TELESCOPE",
            "KINGS_IMMUNITY",
            "POCKET_WARRIOR",
        }
        for response in (own, other):
            prices = {i["item_id"]: i["price"] for i in response["payload"]["items"]["catalog"]}
            assert prices == {
                "WITHERED_BRANCH": 2,
                "GINSENGS_ROOT": 7,
                "PIRATES_SIGHT": 3,
                "LOST_TELESCOPE": 5,
                "KINGS_IMMUNITY": 9,
                "POCKET_WARRIOR": 5,
            }
        a.send_json(buy)
        assert until(a, "CommandResult", buy["request_id"]) == buy_receipt
        assert until(a, "Snapshot")["state_version"] == own["state_version"]
        until(b, "Snapshot")
        query = command("GetItemTargets", {"piece_id": 3, "slot": 0}, match_id=match)
        a.send_json(query)
        targets = until(a, "ItemTargets", query["request_id"])
        assert targets["payload"]["targets"]
        assert targets["payload"]["piece_id"] == 3 and targets["payload"]["slot"] == 0
        assert targets["state_version"] == own["state_version"]
        until(a, "Snapshot")
        until(b, "Snapshot")
        use = command(
            "UseItem",
            {"piece_id": 3, "slot": 0, "target": targets["payload"]["targets"][0]},
            match_id=match,
            expected_version=own["state_version"],
        )
        a.send_json(use)
        use_receipt = until(a, "CommandResult", use["request_id"])
        assert use_receipt["payload"]["accepted"], use_receipt
        final = until(a, "Snapshot")
        until(b, "Snapshot")
        assert inventories(final)[3] == [None, None, None]
        assert len(final["payload"]["items"]["branches"]) == 1
        room = first.state.runtime.rooms[match]
        doc = room.replay.export_state()
        assert sum(entry["command"]["kind"] == "BUY_ITEM" for entry in doc["entries"]) == 1
        assert sum(entry["command"]["kind"] == "USE_ITEM" for entry in doc["entries"]) == 1
        assert replay(doc).export_state() == room.game.export_state()
    second = create_app(config, clock=lambda: 0)
    with TestClient(second) as client, client.websocket_connect("/ws") as a:
        authenticate(a, "alice-local")
        a.send_json(command("ResumeMatch", match_id=match))
        assert until(a, "Snapshot") == final
        a.send_json(use)
        assert until(a, "CommandResult", use["request_id"]) == use_receipt
        assert until(a, "Snapshot") == final
        room = second.state.runtime.rooms[match]
        assert (
            sum(
                entry["command"]["kind"] == "USE_ITEM"
                for entry in room.replay.export_state()["entries"]
            )
            == 1
        )
        assert replay(room.replay.export_state()).export_state() == room.game.export_state()


@pytest.mark.parametrize(
    "kind,payload",
    [
        ("BuyItem", {"piece_id": True, "item_id": "WITHERED_BRANCH"}),
        ("BuyItem", {"piece_id": 3, "item_id": []}),
        ("UseItem", {"piece_id": 3, "slot": True}),
        ("UseItem", {"piece_id": 3, "slot": 3}),
        ("GetItemTargets", {"piece_id": 3, "slot": -1}),
        ("DestroySight", {"piece_id": 3, "target": {"row": 8, "column": 0}}),
    ],
)
def test_invalid_item_commands_leave_board_and_storage_healthy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, payload: dict[str, Any]
) -> None:
    monkeypatch.setattr(runtime_module, "create_game", lambda *_: item_game())
    app = create_app(settings(tmp_path), clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as a,
        client.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        before = app.state.runtime.rooms[match].game.export_state()
        request = command(kind, payload, match_id=match, expected_version=version)
        a.send_json(request)
        assert (
            until(a, "CommandResult", request["request_id"])["payload"]["code"] == "INVALID_PAYLOAD"
        )
        assert app.state.runtime.rooms[match].game.export_state() == before
        assert client.get("/health/ready").status_code == 200


def test_item_mutations_require_current_version_owner_and_replay_denials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runtime_module, "create_game", lambda *_: item_game())
    app = create_app(settings(tmp_path), clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as a,
        client.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        before = app.state.runtime.rooms[match].game.export_state()
        for kind, payload, expected in [
            ("BuyItem", {"piece_id": 3, "item_id": "WITHERED_BRANCH"}, version - 1),
            ("BuyItem", {"piece_id": 4, "item_id": "WITHERED_BRANCH"}, version),
            ("UseItem", {"piece_id": 3, "slot": 0}, version),
            ("DestroySight", {"piece_id": 3, "target": {"row": 2, "column": 3}}, version),
        ]:
            request = command(kind, payload, match_id=match, expected_version=expected)
            a.send_json(request)
            result = until(a, "CommandResult", request["request_id"])
            assert not result["payload"]["accepted"]
            until(a, "Snapshot")
            until(b, "Snapshot")
            assert app.state.runtime.rooms[match].game.export_state() == before
        room = app.state.runtime.rooms[match]
        kinds = {entry["command"]["kind"] for entry in room.replay.export_state()["entries"]}
        assert {"BUY_ITEM", "USE_ITEM", "DESTROY_SIGHT"} <= kinds
        assert replay(room.replay.export_state()).export_state() == before


def test_destroy_revealed_sight_is_stationary_deduplicated_and_replayed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def game_with_sights(*_: Any) -> Game:
        game = item_game()
        state = game.export_state()
        from dataclasses import replace

        mechanics = state.snapshot.mechanics.with_state(
            ITEMS,
            ItemState(
                sights=(
                    BoardItem(Side.WHITE, Position(1, 2), 7),
                    BoardItem(Side.BLACK, Position(2, 3), 7),
                )
            ),
        )
        return Game.restore_state(
            replace(state, snapshot=replace(state.snapshot, mechanics=mechanics)), clock=lambda: 0
        )

    monkeypatch.setattr(runtime_module, "create_game", game_with_sights)
    app = create_app(settings(tmp_path), clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as a,
        client.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        query = command(
            "GetSightTargets", {"piece_id": 3}, match_id=match, expected_version=version
        )
        a.send_json(query)
        targets = until(a, "SightTargets", query["request_id"])
        assert targets["state_version"] == version
        assert targets["payload"] == {"piece_id": 3, "targets": [{"row": 2, "column": 3}]}
        before = until(a, "Snapshot")
        assert not before["payload"]["move_used"]
        until(b, "Snapshot")
        strike = command(
            "DestroySight",
            {"piece_id": 3, "target": {"row": 2, "column": 3}},
            match_id=match,
            expected_version=version,
        )
        a.send_json(strike)
        receipt = until(a, "CommandResult", strike["request_id"])
        assert receipt["payload"]["accepted"], receipt
        final = until(a, "Snapshot")
        until(b, "Snapshot")
        assert final["payload"]["move_used"]
        assert next(p for p in final["payload"]["pieces"] if p["id"] == 3)["position"] == {
            "row": 2,
            "column": 2,
        }
        assert len(final["payload"]["items"]["sights"]) == 1
        a.send_json(strike)
        assert until(a, "CommandResult", strike["request_id"]) == receipt
        assert until(a, "Snapshot") == final
        room = app.state.runtime.rooms[match]
        doc = room.replay.export_state()
        assert sum(entry["command"]["kind"] == "DESTROY_SIGHT" for entry in doc["entries"]) == 1
        assert replay(doc).export_state() == room.game.export_state()


@pytest.mark.parametrize("revealed", [False, True])
def test_sight_visibility_applies_to_board_mines_and_public_events(revealed: bool) -> None:
    pieces = (
        Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
        Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
        Piece(3, Side.BLACK, Body.KNIGHT, Position(5, 5), "FAUN"),
        Piece(4, Side.BLACK, Body.PAWN, Position(6, 6), "MOLEMINER"),
    )
    mechanics = MechanicStates().with_state(FAUN, FaunState(invisible=((3, Invisibility(1, 5)),)))
    mechanics = mechanics.with_state(MINES, MineState(cells=((Position(4, 5), MineCell(4, 1)),)))
    if revealed:
        mechanics = mechanics.with_state(
            ITEMS, ItemState(sights=(BoardItem(Side.WHITE, Position(4, 4), 7),))
        )
    snapshot = GameSnapshot(
        1,
        pieces,
        Side.WHITE,
        1,
        False,
        ClockSnapshot(1, 1, Side.WHITE),
        Outcome(),
        mechanics=mechanics,
    )
    payload = PlayerViewBuilder().build(snapshot, ViewerContext("alice", Side.WHITE))
    assert (3 in {piece["id"] for piece in payload["pieces"]}) is revealed
    assert bool(payload["terrain"]["mines"]) is revealed


def test_root_adds_one_charge_and_network_retry_does_not_add_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def charged_game() -> Game:
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(3, Side.WHITE, Body.BISHOP, Position(3, 3), "KIKIMORA"),
            ),
            mechanics=MechanicStates().with_state(
                ITEMS, ItemState(inventory=(EquippedItem(3, 0, "GINSENGS_ROOT"),))
            ),
            clock=lambda: 0,
            castling_rights=frozenset(),
        )

    monkeypatch.setattr(runtime_module, "create_game", lambda *_: charged_game())
    app = create_app(settings(tmp_path), clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as white,
        client.websocket_connect("/ws") as black,
    ):
        match, version = join(white, black)
        use = command(
            "UseItem", {"piece_id": 3, "slot": 0}, match_id=match, expected_version=version
        )
        white.send_json(use)
        receipt = until(white, "CommandResult", use["request_id"])
        assert receipt["payload"]["accepted"], receipt
        own = until(white, "Snapshot")
        enemy = until(black, "Snapshot")
        assert next(p for p in own["payload"]["pieces"] if p["id"] == 3)["ultimate_charge"] == 1
        assert next(p for p in enemy["payload"]["pieces"] if p["id"] == 3)["ultimate_charge"] == 0
        assert inventories(own)[3] == [None, None, None]
        assert (
            len(
                [
                    e
                    for e in own["payload"]["events"]
                    if e["effect_type"] == "items.ginseng_root_used" and e["actor_id"] == 3
                ]
            )
            == 1
        )
        white.send_json(use)
        assert until(white, "CommandResult", use["request_id"]) == receipt
        assert until(white, "Snapshot") == own
        room = app.state.runtime.rooms[match]
        assert (
            room.game.ability_availability(Side.WHITE, 3, "CLAY_POT").code == "ULTIMATE_NOT_READY"
        )
        assert replay(room.replay.export_state()).export_state() == room.game.export_state()


def test_pocket_warrior_last_purchase_and_summon_are_idempotent_over_wss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def last_warrior_game() -> Game:
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(3, Side.WHITE, Body.ROOK, Position(3, 3), "PUDGE"),
            ),
            clock=lambda: 0,
            castling_rights=frozenset(),
            mechanics=MechanicStates()
            .with_state(GOLD, GoldState(white_halves=100))
            .with_state(ITEMS, ItemState(white_warriors_bought=2)),
        )

    monkeypatch.setattr(runtime_module, "create_game", lambda *_: last_warrior_game())
    app = create_app(settings(tmp_path), clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as white,
        client.websocket_connect("/ws") as black,
    ):
        match, version = join(white, black)
        buy = command(
            "BuyItem",
            {"piece_id": 3, "item_id": "POCKET_WARRIOR"},
            match_id=match,
            expected_version=version,
        )
        white.send_json(buy)
        receipt = until(white, "CommandResult", buy["request_id"])
        assert receipt["payload"]["accepted"], receipt
        own = until(white, "Snapshot")
        enemy = until(black, "Snapshot")
        assert own["payload"]["items"]["pocket_warrior_stock"] == 0
        assert enemy["payload"]["items"]["pocket_warrior_stock"] == 3
        white.send_json(buy)
        assert until(white, "CommandResult", buy["request_id"]) == receipt
        assert until(white, "Snapshot") == own
        use = command(
            "UseItem",
            {"piece_id": 3, "slot": 0, "target": {"row": 3, "column": 4}},
            match_id=match,
            expected_version=own["state_version"],
        )
        white.send_json(use)
        receipt = until(white, "CommandResult", use["request_id"])
        assert receipt["payload"]["accepted"], receipt
        own = until(white, "Snapshot")
        until(black, "Snapshot")
        pawn = next(p for p in own["payload"]["pieces"] if p["body"] == "PAWN")
        assert not pawn["move_available"]
        white.send_json(use)
        assert until(white, "CommandResult", use["request_id"]) == receipt
        assert until(white, "Snapshot") == own
        move = command(
            "MovePiece",
            {"piece_id": pawn["id"], "destination": {"row": 4, "column": 4}},
            match_id=match,
            expected_version=own["state_version"],
        )
        white.send_json(move)
        refused = until(white, "CommandResult", move["request_id"])
        assert not refused["payload"]["accepted"]
        assert refused["payload"]["code"] == "ROOTED"
        room = app.state.runtime.rooms[match]
        assert replay(room.replay.export_state()).export_state() == room.game.export_state()


def test_pirates_sight_last_stock_duration_and_retry_over_wss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def last_sight_game():
        base = item_game().snapshot()
        return Game.from_pieces(
            base.pieces,
            clock=lambda: 0,
            castling_rights=frozenset(),
            mechanics=base.mechanics.with_state(ITEMS, ItemState(white_sights_bought=2)),
        )

    monkeypatch.setattr(runtime_module, "create_game", lambda *_: last_sight_game())
    app = create_app(settings(tmp_path), clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as white,
        client.websocket_connect("/ws") as black,
    ):
        match, version = join(white, black)
        buy = command(
            "BuyItem",
            {"piece_id": 3, "item_id": "PIRATES_SIGHT"},
            match_id=match,
            expected_version=version,
        )
        white.send_json(buy)
        receipt = until(white, "CommandResult", buy["request_id"])
        assert receipt["payload"]["accepted"], receipt
        own = until(white, "Snapshot")
        enemy = until(black, "Snapshot")
        assert own["payload"]["items"]["pirates_sight_stock"] == 0
        assert enemy["payload"]["items"]["pirates_sight_stock"] == 3
        white.send_json(buy)
        assert until(white, "CommandResult", buy["request_id"]) == receipt
        assert until(white, "Snapshot") == own
        use = command(
            "UseItem",
            {"piece_id": 3, "slot": 0, "target": {"row": 2, "column": 2}},
            match_id=match,
            expected_version=own["state_version"],
        )
        white.send_json(use)
        assert until(white, "CommandResult", use["request_id"])["payload"]["accepted"]
        own = until(white, "Snapshot")
        enemy = until(black, "Snapshot")
        assert own["payload"]["items"]["sights"][0]["expires_on_turn"] == 9
        assert enemy["payload"]["items"]["sights"] == []
        assert own["payload"]["items"]["pirates_sight_stock"] == 0
        room = app.state.runtime.rooms[match]
        assert replay(room.replay.export_state()).export_state() == room.game.export_state()


def test_hidden_root_consumption_does_not_reveal_actor_or_animation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def hidden_root_game():
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(3, Side.WHITE, Body.KNIGHT, Position(3, 3), "FAUN"),
            ),
            clock=lambda: 0,
            castling_rights=frozenset(),
            mechanics=MechanicStates()
            .with_state(FAUN, FaunState(invisible=((3, Invisibility(1, 9)),)))
            .with_state(ITEMS, ItemState(inventory=(EquippedItem(3, 0, "GINSENGS_ROOT"),))),
        )

    monkeypatch.setattr(runtime_module, "create_game", lambda *_: hidden_root_game())
    app = create_app(settings(tmp_path), clock=lambda: 0)
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as white,
        client.websocket_connect("/ws") as black,
    ):
        # Hidden pieces intentionally give the two clients different initial boards.
        authenticate(white, "alice-local")
        authenticate(black, "bob-local")
        white.send_json(command("QueueJoin", {"mode": "MOBA"}))
        assert until(white, "CommandResult")["payload"]["accepted"]
        black.send_json(command("QueueJoin", {"mode": "MOBA"}))
        match = until(white, "MatchFound")["match_id"]
        assert until(black, "MatchFound")["match_id"] == match
        version = until(white, "Snapshot")["state_version"]
        until(black, "Snapshot")
        use = command(
            "UseItem", {"piece_id": 3, "slot": 0}, match_id=match, expected_version=version
        )
        white.send_json(use)
        receipt = until(white, "CommandResult", use["request_id"])
        assert receipt["payload"]["accepted"], receipt
        own = until(white, "Snapshot")
        enemy = until(black, "Snapshot")
        assert any(e["effect_type"] == "items.ginseng_root_used" for e in own["payload"]["events"])
        assert all(p["id"] != 3 for p in enemy["payload"]["pieces"])
        assert all(
            e["effect_type"] != "items.ginseng_root_used" for e in enemy["payload"]["events"]
        )
