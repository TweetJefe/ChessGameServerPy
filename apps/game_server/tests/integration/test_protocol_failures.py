"""Ошибочные сетевые кадры и ID не оставляют ghost queue и не ломают readiness."""

import asyncio
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mobachess_server.app import create_app
from mobachess_server.connection import router
from mobachess_server.connection.protocol import Envelope
from mobachess_server.connection.session import Connection
from mobachess_server.match.commands import AbilityQuery, CastAbility, MovePiece, PieceQuery
from mobachess_server.result_delivery.domain import FinalMatchResult
from mobachess_server.settings import Settings
from starlette.testclient import WebSocketTestSession

from apps.game_server.tests.support.ws import accepted, authenticate, command, join, until


class MemoryRooms:
    def save(self, state: dict[str, Any]) -> None:
        self.state = state

    def load(self) -> None:
        return None


class MemoryResults:
    def save(self, result: FinalMatchResult) -> None:
        pass


def application() -> FastAPI:
    app = create_app(
        Settings(local_mode=True, game_setup="ordinary", tick_seconds=1),
        store=MemoryResults(),
        clock=lambda: 0,
    )
    app.state.runtime.room_store = MemoryRooms()
    return app


def closed(socket: WebSocketTestSession) -> int:
    for _ in range(10):
        event = socket.receive()
        if event["type"] == "websocket.close":
            return int(event["code"])
    raise AssertionError("Expected protocol close")


@pytest.mark.parametrize("queued", [False, True], ids=["admission", "queued"])
def test_binary_frame_is_rejected_and_disconnected_player_cannot_match(queued: bool) -> None:
    app = application()
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as alice:
            if queued:
                authenticate(alice, "alice-local")
                alice.send_json(command("QueueJoin", {"mode": "MOBA"}))
                assert until(alice, "CommandResult")["payload"]["accepted"]
            alice.send_bytes(b"not a text frame")
            assert closed(alice) == (4400 if queued else 4401)
        assert "alice" not in app.state.runtime.connections
        assert "alice" not in app.state.runtime.queue
        with client.websocket_connect("/ws") as bob:
            authenticate(bob, "bob-local")
            bob.send_json(command("QueueJoin", {"mode": "MOBA"}))
            assert until(bob, "CommandResult")["payload"]["accepted"]
            assert not app.state.runtime.rooms
            assert list(app.state.runtime.queue) == ["bob"]


class WorkerFailure(Exception):
    pass


@pytest.mark.parametrize("failed_worker", ["reader", "writer"])
def test_unexpected_worker_failure_drains_tasks_and_detaches_without_hiding_error(
    failed_worker: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = application()
    runtime = app.state.runtime
    original_handle, original_writer, original_guard = (
        runtime.handle,
        router.writer,
        router.overflow_guard,
    )
    tasks: dict[str, asyncio.Task[Any]] = {}
    finished: set[str] = set()

    def track(name: str) -> None:
        task = asyncio.current_task()
        assert task is not None
        tasks[name] = task

    async def observed_handle(connection: Connection, envelope: Envelope) -> None:
        track("reader")
        if failed_worker == "reader" and envelope.type == "QueueLeave":
            raise WorkerFailure("reader failed")
        await original_handle(connection, envelope)

    async def observed_writer(connection: Connection) -> None:
        track("writer")
        try:
            if failed_worker == "writer":
                authenticated = await connection.outgoing.get()
                await connection.websocket.send_json(authenticated)
                await connection.outgoing.get()  # QueueJoin was persisted before this receipt.
                raise WorkerFailure("writer failed")
            await original_writer(connection)
        finally:
            finished.add("writer")

    async def observed_guard(connection: Connection) -> None:
        track("guard")
        try:
            await original_guard(connection)
        finally:
            finished.add("guard")

    monkeypatch.setattr(runtime, "handle", observed_handle)
    monkeypatch.setattr(router, "writer", observed_writer)
    monkeypatch.setattr(router, "overflow_guard", observed_guard)
    with TestClient(app) as client:
        with pytest.raises(WorkerFailure, match=f"{failed_worker} failed"):
            with client.websocket_connect("/ws") as alice:
                authenticate(alice, "alice-local")
                alice.send_json(command("QueueJoin", {"mode": "MOBA"}))
                if failed_worker == "reader":
                    assert until(alice, "CommandResult")["payload"]["accepted"]
                    alice.send_json(command("QueueLeave"))
                alice.receive()
        assert "alice" not in runtime.connections
        assert "alice" not in runtime.queue
        assert tasks.keys() == {"reader", "writer", "guard"}
        assert all(task.done() for task in tasks.values())
        assert finished == {"writer", "guard"}


@pytest.mark.parametrize(
    ("kind", "payload"),
    [
        ("GetTargets", {"piece_id": 2**63}),
        ("GetAbilityTargets", {"piece_id": 2**63, "ability_id": "HOOK"}),
        ("CastAbility", {"piece_id": 2**63, "ability_id": "HOOK"}),
        ("MovePiece", {"piece_id": 2**63, "destination": {"row": 2, "column": 0}}),
    ],
)
def test_out_of_range_piece_id_is_invalid_payload_and_both_clients_continue(
    kind: str, payload: dict[str, Any]
) -> None:
    app = application()
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as alice,
        client.websocket_connect("/ws") as bob,
    ):
        match, version = join(alice, bob)
        request = command(kind, payload, match_id=match, expected_version=version)
        alice.send_json(request)
        receipt = alice.receive_json()
        assert receipt["type"] == "CommandResult", receipt
        assert receipt["request_id"] == request["request_id"]
        assert receipt["payload"]["code"] == "INVALID_PAYLOAD"
        assert not receipt["payload"]["accepted"]
        assert client.get("/health/ready").status_code == 200
        assert not app.state.runtime.recovery_pending
        assert app.state.runtime.rooms[match].game.snapshot().version == version
        moved = accepted(
            alice,
            "MovePiece",
            match,
            version,
            {"piece_id": 9, "destination": {"row": 2, "column": 0}},
        )
        ended = accepted(alice, "EndTurn", match, moved["state_version"])
        assert ended["payload"]["active_side"] == "BLACK"
        moved = accepted(
            bob,
            "MovePiece",
            match,
            ended["state_version"],
            {"piece_id": 17, "destination": {"row": 5, "column": 0}},
        )
        ended = accepted(bob, "EndTurn", match, moved["state_version"])
        assert ended["payload"]["active_side"] == "WHITE"
        assert client.get("/health/ready").status_code == 200


def test_maximum_signed_63bit_id_is_still_valid_for_every_payload_model() -> None:
    for model, extra in (
        (PieceQuery, {}),
        (AbilityQuery, {"ability_id": "HOOK"}),
        (CastAbility, {"ability_id": "HOOK"}),
        (MovePiece, {"destination": {"row": 2, "column": 0}}),
    ):
        assert model.model_validate({"piece_id": 2**63 - 1, **extra}).piece_id == 2**63 - 1
