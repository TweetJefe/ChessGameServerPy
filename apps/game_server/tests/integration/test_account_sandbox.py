"""Explicit sandbox admission stays separate from ordinary account match admission."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mobachess_server.app import create_app
from mobachess_server.connection.admission import Principal
from mobachess_server.recovery.store import LocalRoomStateStore
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect
from support.settings import settings
from support.ws import command, until

ALICE = "84e21289-ad41-4bfc-a6e9-ad9c69548bf9"
BOB = "77b945dd-ccab-487d-bb7e-7dc5f2e1421b"


class AccountTickets:
    def __init__(self, mode: str) -> None:
        self.mode = mode

    def verify(self, ticket: str) -> Principal | None:
        for player in (ALICE, BOB):
            if ticket == f"{self.mode}:{player}":
                return Principal(player)
        return None


def authenticate_account(ws: WebSocketTestSession, mode: str, player: str = ALICE) -> None:
    ws.send_json(command("Authenticate", {"ticket": f"{mode}:{player}"}))
    assert until(ws, "Authenticated")["payload"]["player_id"] == player


def test_production_factory_does_not_expose_sandbox_by_default(tmp_path: Path) -> None:
    config = settings(tmp_path).model_copy(update={"local_mode": False})
    app = create_app(config, verifier=AccountTickets("MATCH"))
    assert not hasattr(app.state, "sandbox_runtime")
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/sandbox"):
                pass
        with client.websocket_connect("/ws") as normal:
            authenticate_account(normal, "MATCH")


@pytest.mark.parametrize("local_mode", [False, True])
@pytest.mark.parametrize(
    ("path", "ticket"),
    [
        ("/ws/sandbox", f"MATCH:{ALICE}"),
        ("/ws", f"SANDBOX:{ALICE}"),
        ("/ws/sandbox", "alice-local"),
        ("/ws", "alice-local"),
        ("/ws/sandbox", "bogus"),
    ],
)
def test_separate_admission_rejects_wrong_mode_and_local_tokens(
    tmp_path: Path, local_mode: bool, path: str, ticket: str
) -> None:
    config = settings(tmp_path).model_copy(update={"local_mode": local_mode})
    app = create_app(
        config, verifier=AccountTickets("MATCH"), sandbox_verifier=AccountTickets("SANDBOX")
    )
    with TestClient(app) as client, client.websocket_connect(path) as ws:
        ws.send_json(command("Authenticate", {"ticket": ticket}))
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 4401
        assert not app.state.runtime.connections
        assert not app.state.sandbox_runtime.connections


def test_account_sandbox_isolated_from_queue_match_and_durable_state(tmp_path: Path) -> None:
    config = settings(tmp_path).model_copy(update={"local_mode": False})
    app = create_app(
        config,
        verifier=AccountTickets("MATCH"),
        sandbox_verifier=AccountTickets("SANDBOX"),
        clock=lambda: 0,
    )
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as normal,
        client.websocket_connect("/ws/sandbox") as training,
    ):
        authenticate_account(normal, "MATCH")
        connection = app.state.runtime.connections[ALICE]
        authenticate_account(training, "SANDBOX")
        assert app.state.runtime.connections[ALICE] is connection
        assert app.state.sandbox_runtime.connections[ALICE] is not connection
        normal.send_json(command("QueueJoin"))
        assert until(normal, "CommandResult")["payload"]["accepted"]
        checkpoint = (config.room_directory / "runtime.json").read_bytes()
        journal_path = config.room_directory / "runtime.wal"
        journal = journal_path.read_bytes() if journal_path.exists() else b""
        training.send_json(command("SandboxJoin"))
        sandbox_id = until(training, "MatchFound")["match_id"]
        snapshot = until(training, "Snapshot")
        assert snapshot["payload"]["sandbox"]["enabled"]
        training.send_json(
            command(
                "SandboxPlace",
                {
                    "body": "ROOK",
                    "hero_id": "PUDGE",
                    "side": "WHITE",
                    "position": {"row": 3, "column": 3},
                },
                match_id=sandbox_id,
                expected_version=snapshot["state_version"],
            )
        )
        assert until(training, "CommandResult")["payload"]["accepted"]
        until(training, "Snapshot")
        training.send_json(command("QueueJoin"))
        assert until(training, "CommandResult")["payload"]["code"] == "UNSUPPORTED_ACTION"
        assert set(app.state.runtime.queue) == {ALICE}
        assert not app.state.runtime.rooms
        assert (config.room_directory / "runtime.json").read_bytes() == checkpoint
        assert (journal_path.read_bytes() if journal_path.exists() else b"") == journal
        assert not list(config.result_directory.glob("**/*.json"))

        with client.websocket_connect("/ws") as opponent:
            authenticate_account(opponent, "MATCH", BOB)
            opponent.send_json(command("QueueJoin"))
            real_match = until(normal, "MatchFound")["match_id"]
            real_snapshot = until(normal, "Snapshot")
            assert real_match != sandbox_id
            assert app.state.runtime.connections[ALICE] is connection
            assert app.state.runtime.player_rooms[ALICE] == real_match
            assert app.state.sandbox_runtime.player_rooms[ALICE] == sandbox_id
            before = app.state.runtime.rooms[real_match].game.snapshot()
            training.send_json(command("SandboxJoin"))
            assert until(training, "MatchFound")["match_id"] == sandbox_id
            sandbox_snapshot = until(training, "Snapshot")
            training.send_json(
                command(
                    "SandboxClear",
                    match_id=sandbox_id,
                    expected_version=sandbox_snapshot["state_version"],
                )
            )
            assert until(training, "CommandResult")["payload"]["accepted"]
            until(training, "Snapshot")
            assert app.state.runtime.rooms[real_match].game.snapshot() == before
            normal.send_json(
                command(
                    "MovePiece",
                    {"piece_id": 9, "destination": {"row": 2, "column": 0}},
                    match_id=real_match,
                    expected_version=real_snapshot["state_version"],
                )
            )
            assert until(normal, "CommandResult")["payload"]["accepted"]
            until(normal, "Snapshot")
            checkpoint_state = LocalRoomStateStore(config.room_directory).load()
            assert checkpoint_state is not None
            assert {room["id"] for room in checkpoint_state["rooms"]} == {real_match}
            assert not list(config.result_directory.glob("**/*.json"))
