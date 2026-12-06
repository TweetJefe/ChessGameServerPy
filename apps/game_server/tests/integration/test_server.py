import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.state.models import Side
from mobachess_server.app import create_app
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext
from mobachess_server.result_delivery.domain import FinalMatchResult
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.settings import Settings
from starlette.websockets import WebSocketDisconnect
from support.ws import accepted, authenticate, command, join, public_board, until


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    settings = Settings(
        local_mode=True, game_setup="ordinary", tick_seconds=1, result_directory=tmp_path
    )
    with TestClient(create_app(settings, clock=lambda: 0)) as result:
        yield result


def test_two_clients_confirmed_move_dedup_and_reconnect(client: TestClient) -> None:
    with client.websocket_connect("/ws") as alice, client.websocket_connect("/ws") as bob:
        match_id, version = join(alice, bob)
        move = command(
            "MovePiece",
            {"piece_id": 9, "destination": {"row": 2, "column": 0}},
            match_id=match_id,
            expected_version=version,
        )
        alice.send_json(move)
        receipt = until(alice, "CommandResult", move["request_id"])
        assert receipt["payload"]["accepted"]
        av = until(alice, "Snapshot")
        bv = until(bob, "Snapshot")
        assert public_board(av) == public_board(bv)
        assert av["state_version"] > version
        assert next(p for p in av["payload"]["pieces"] if p["id"] == 9)["position"] == {
            "row": 2,
            "column": 0,
        }
        alice.send_json(move)
        assert until(alice, "CommandResult", move["request_id"]) == receipt
        assert until(alice, "Snapshot")["state_version"] == av["state_version"]
        move["payload"]["destination"]["row"] = 3
        alice.send_json(move)
        assert until(alice, "CommandResult")["payload"]["code"] == "REQUEST_ID_CONFLICT"
        until(alice, "Snapshot")
        end = command("EndTurn", match_id=match_id, expected_version=av["state_version"])
        alice.send_json(end)
        assert until(alice, "CommandResult")["payload"]["accepted"]
        av = until(alice, "Snapshot")
        assert av["payload"]["active_side"] == "BLACK"
        with client.websocket_connect("/ws") as replacement:
            authenticate(replacement, "alice-local")
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            assert until(replacement, "CommandResult")["payload"]["code"] == "RESUMED"
            restored = until(replacement, "Snapshot")
            assert restored["state_version"] == av["state_version"]
            assert restored["payload"]["pieces"] == av["payload"]["pieces"]
            assert len(client.app.state.runtime.rooms) == 1


def test_stale_version_and_opponent_command_do_not_move_board(client: TestClient) -> None:
    with client.websocket_connect("/ws") as alice, client.websocket_connect("/ws") as bob:
        match_id, version = join(alice, bob)
        bob.send_json(
            command(
                "MovePiece",
                {
                    "piece_id": 17,
                    "destination": {"row": 5, "column": 0},
                },
                match_id=match_id,
                expected_version=version,
            )
        )
        assert until(bob, "CommandResult")["payload"]["code"] == "WRONG_PLAYER"
        assert until(bob, "Snapshot")["state_version"] == version
        alice.send_json(command("EndTurn", match_id=match_id, expected_version=version - 1))
        assert until(alice, "CommandResult")["payload"]["code"] == "STALE_VERSION"
        assert until(alice, "Snapshot")["state_version"] == version


def test_payload_cannot_choose_sender_and_unknown_room_is_rejected(client: TestClient) -> None:
    with client.websocket_connect("/ws") as socket:
        authenticate(socket, "alice-local")
        socket.send_json(command("QueueJoin", {"mode": "MOBA", "player_id": "bob"}))
        assert until(socket, "CommandResult")["payload"]["code"] == "INVALID_PAYLOAD"
        socket.send_json(command("EndTurn", match_id=str(uuid4()), expected_version=1))
        assert until(socket, "CommandResult")["payload"]["code"] == "NOT_A_PARTICIPANT"


def test_duplicate_queue_join_and_cancellation(client: TestClient) -> None:
    with client.websocket_connect("/ws") as socket:
        authenticate(socket, "alice-local")
        event = command("QueueJoin", {"mode": "MOBA"})
        socket.send_json(event)
        receipt = until(socket, "CommandResult")
        socket.send_json(event)
        assert until(socket, "CommandResult") == receipt
        assert list(client.app.state.runtime.queue) == ["alice"]
        socket.send_json(command("QueueLeave"))
        assert until(socket, "CommandResult")["payload"]["code"] == "QUEUE_LEFT"
        assert not client.app.state.runtime.queue


def test_local_result_saved_before_final_snapshot(client: TestClient, tmp_path: Path) -> None:
    with client.websocket_connect("/ws") as alice, client.websocket_connect("/ws") as bob:
        match_id, version = join(alice, bob)
        alice.send_json(command("Resign", match_id=match_id, expected_version=version))
        assert until(alice, "CommandResult")["payload"]["accepted"]
        snapshot = until(alice, "Snapshot")
        assert snapshot["payload"]["outcome"]["finished"]
        assert snapshot["payload"]["result_storage"] == "LOCAL_ONLY"
        document = json.loads((tmp_path / f"{match_id}.json").read_text())
        assert document["backend_confirmed"] is False
        assert document["winner"] == "BLACK"
        assert document["draft_transcript"] is None


@pytest.mark.parametrize("ticket", ["", "bad", "alice"])
def test_invalid_admission(client: TestClient, ticket: str) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws") as socket:
        socket.send_json(command("Authenticate", {"ticket": ticket}))
        socket.receive_json()


def test_authentication_required(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws") as socket:
        socket.send_json(command("QueueJoin", {"mode": "MOBA"}))
        socket.receive_json()


def test_explicit_local_mode_required() -> None:
    with pytest.raises(ValueError, match="TicketVerifier"):
        create_app(Settings(local_mode=False))


def test_two_views_are_pure_and_receiver_specific() -> None:
    game = Game(clock=lambda: 0)
    state = game.snapshot()
    builder = PlayerViewBuilder()
    white = builder.build(state, ViewerContext("alice", Side.WHITE))
    black = builder.build(state, ViewerContext("bob", Side.BLACK))
    assert white["viewer_side"] != black["viewer_side"]
    assert white["active_side"] == black["active_side"] == "WHITE"
    assert game.snapshot() == state


def test_local_result_retry_and_conflict(tmp_path: Path) -> None:
    store = LocalResultStore(tmp_path)
    result = FinalMatchResult(str(uuid4()), "alice", "bob", "BLACK", "RESIGNATION", "fixed")
    store.save(result)
    store.save(result)
    from dataclasses import replace

    with pytest.raises(ValueError, match="Conflicting"):
        store.save(replace(result, winner="WHITE"))


def test_storage_failure_is_not_reported_as_saved(tmp_path: Path) -> None:
    class BrokenStore:
        def save(self, result: FinalMatchResult) -> None:
            raise OSError("disk unavailable")

    app = create_app(
        Settings(game_setup="heroes", local_mode=True, tick_seconds=1),
        store=BrokenStore(),
        clock=lambda: 0,
    )
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match_id, version = join(a, b)
        a.send_json(command("Resign", match_id=match_id, expected_version=version))
        until(a, "CommandResult")
        assert until(a, "StorageStatus")["payload"]["storage"] == "UNAVAILABLE"
        assert not app.state.runtime.rooms[match_id].locally_saved
        assert test.get("/health/ready").status_code == 503


def test_finished_players_can_start_another_match(client: TestClient) -> None:
    with client.websocket_connect("/ws") as alice, client.websocket_connect("/ws") as bob:
        old_id, version = join(alice, bob)
        alice.send_json(command("Resign", match_id=old_id, expected_version=version))
        until(alice, "CommandResult")
        until(alice, "Snapshot")
        until(bob, "Snapshot")
        alice.send_json(command("QueueJoin", {"mode": "MOBA"}))
        assert until(alice, "CommandResult")["payload"]["accepted"]
        bob.send_json(command("QueueJoin", {"mode": "MOBA"}))
        assert until(bob, "CommandResult")["payload"]["accepted"]
        next_room = until(alice, "MatchFound")
        assert next_room["match_id"] != old_id
        assert until(bob, "MatchFound")["match_id"] == next_room["match_id"]


def test_tick_expires_match_without_incoming_commands(tmp_path: Path) -> None:
    now = [0]
    app = create_app(
        Settings(
            game_setup="heroes",
            local_mode=True,
            seconds=1,
            tick_seconds=0.1,
            result_directory=tmp_path,
        ),
        clock=lambda: now[0],
    )
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match_id, _ = join(a, b)
        now[0] = 1_000_000_000
        for _ in range(100):
            final = until(a, "Snapshot")
            if final["payload"]["outcome"]["finished"]:
                break
        assert final["payload"]["outcome"]["finished"]
        assert final["payload"]["outcome"]["winner"] == "BLACK"
        assert (tmp_path / f"{match_id}.json").exists()


def test_ebisu_abilities_server_confirmation_repeat_and_resume(tmp_path: Path) -> None:
    app = create_app(
        Settings(
            local_mode=True, game_setup="ebisu_demo", tick_seconds=1, result_directory=tmp_path
        ),
        clock=lambda: 0,
    )
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match_id, version = join(a, b)
        query = command(
            "GetAbilityTargets", {"piece_id": 2, "ability_id": "HOOK"}, match_id=match_id
        )
        a.send_json(query)
        targets = until(a, "AbilityTargets", query["request_id"])
        assert {"row": 3, "column": 5} in targets["payload"]["targets"]
        until(a, "Snapshot")
        until(b, "Snapshot")
        cast = command(
            "CastAbility",
            {"piece_id": 2, "ability_id": "HOOK", "target": {"row": 3, "column": 5}},
            match_id=match_id,
            expected_version=version,
        )
        a.send_json(cast)
        receipt = until(a, "CommandResult", cast["request_id"])
        assert receipt["payload"]["accepted"]
        first = until(a, "Snapshot")
        assert public_board(first) == public_board(until(b, "Snapshot"))
        pieces = {p["id"]: p for p in first["payload"]["pieces"]}
        assert pieces[2]["hero_name"] == "Ebisu"
        assert pieces[2]["cooldown"] == 2
        assert pieces[4]["position"] == {"row": 3, "column": 4}
        assert first["payload"]["ability_used"]
        a.send_json(cast)
        assert until(a, "CommandResult", cast["request_id"]) == receipt
        duplicate = until(a, "Snapshot")
        assert duplicate["state_version"] == first["state_version"]
        assert duplicate["payload"]["events"] == first["payload"]["events"]
        until(b, "Snapshot")
        second_cast = command(
            "CastAbility",
            {"piece_id": 2, "ability_id": "EBISU_LUCK"},
            match_id=match_id,
            expected_version=first["state_version"],
        )
        a.send_json(second_cast)
        assert until(a, "CommandResult")["payload"]["code"] == "ABILITY_ALREADY_USED"
        assert until(a, "Snapshot")["state_version"] == first["state_version"]
        until(b, "Snapshot")
        moved = accepted(
            a,
            "MovePiece",
            match_id,
            first["state_version"],
            {"piece_id": 2, "destination": {"row": 4, "column": 3}},
        )
        until(b, "Snapshot")
        ended = accepted(a, "EndTurn", match_id, moved["state_version"])
        until(b, "Snapshot")
        with test.websocket_connect("/ws") as replacement:
            authenticate(replacement, "alice-local")
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            until(replacement, "CommandResult")
            resumed = until(replacement, "Snapshot")
            until(b, "Snapshot")
            assert public_board(resumed) == public_board(ended)
            assert resumed["payload"]["events"] == ended["payload"]["events"]
            black_moved = accepted(
                b,
                "MovePiece",
                match_id,
                ended["state_version"],
                {"piece_id": 5, "destination": {"row": 6, "column": 7}},
            )
            until(replacement, "Snapshot")
            black_ended = accepted(b, "EndTurn", match_id, black_moved["state_version"])
            until(replacement, "Snapshot")
            swallowed = accepted(
                replacement,
                "CastAbility",
                match_id,
                black_ended["state_version"],
                {"piece_id": 2, "ability_id": "EBISU_LUCK"},
            )
            assert public_board(swallowed) == public_board(until(b, "Snapshot"))
            pieces = {p["id"]: p for p in swallowed["payload"]["pieces"]}
            assert 3 in pieces
            assert pieces[2]["stored_piece_id"] is None
            effect = next(
                e for e in swallowed["payload"]["events"] if e.get("effect_type") == "ebisu.luck"
            )
            attrs = effect["effect_attributes"]
            reels = [attrs[f"reel_{i}"] for i in range(3)]
            assert len(set(reels)) == (1 if attrs["item"] else 3)
            assert pieces[2]["ultimate_charge"] == 0
            assert pieces[2]["cooldown"] == 1
            assert swallowed["payload"]["economy"]["white_halves"] == 0
            assert swallowed["payload"]["economy"]["black_halves"] == 0


def test_ebisu_retaliation_is_one_confirmed_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mobachess_core.state.models import Body, Piece, PieceStatus, Position

    def factory(settings: Settings, clock: Any) -> Game:
        return Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.WHITE, Body.ROOK, Position(3, 3), hero_id="PUDGE", stored_piece_id=3),
                Piece(3, Side.WHITE, Body.BISHOP, None, status=PieceStatus.SWALLOWED),
                Piece(4, Side.BLACK, Body.ROOK, Position(7, 3)),
                Piece(5, Side.BLACK, Body.KING, Position(6, 7)),
            ),
            active=Side.BLACK,
            clock=clock,
        )

    monkeypatch.setattr("mobachess_server.room.runtime.create_game", factory)
    app = create_app(
        Settings(game_setup="heroes", local_mode=True, tick_seconds=1, result_directory=tmp_path),
        clock=lambda: 0,
    )
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match_id, version = join(a, b)
        final = accepted(
            b,
            "MovePiece",
            match_id,
            version,
            {"piece_id": 4, "destination": {"row": 3, "column": 3}},
        )
        assert public_board(final) == public_board(until(a, "Snapshot"))
        pieces = {p["id"]: p for p in final["payload"]["pieces"]}
        assert set(pieces) == {1, 3, 5}
        assert pieces[3]["position"] == {"row": 3, "column": 3}
        assert final["payload"]["economy"]["white_halves"] == 10
        assert final["payload"]["economy"]["black_halves"] == 10
        assert final["state_version"] == version + 1
