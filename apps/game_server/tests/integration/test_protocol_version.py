"""The version discriminator must be a JSON integer before Literal validation."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mobachess_server.app import create_app
from mobachess_server.settings import Settings
from support.ws import authenticate, command, join, until


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        local_mode=True,
        game_setup="ordinary",
        tick_seconds=1,
        result_directory=tmp_path / "results",
        draft_directory=tmp_path / "drafts",
        room_directory=tmp_path / "rooms",
    )
    with TestClient(create_app(settings, clock=lambda: 0)) as test:
        yield test


@pytest.mark.parametrize("version", (True, 1.0), ids=("boolean", "float"))
def test_non_integer_version_before_authentication_closes_with_4401(
    client: TestClient, version: object
) -> None:
    with client.websocket_connect("/ws") as socket:
        socket.send_json(
            command("Authenticate", {"ticket": "alice-local"}, protocol_version=version)
        )
        response = socket.receive()
        assert response["type"] == "websocket.close"
        assert response["code"] == 4401
    assert not client.app.state.runtime.connections
    assert not client.app.state.runtime.queue
    assert client.get("/health/ready").status_code == 200


@pytest.mark.parametrize("version", (True, 1.0), ids=("boolean", "float"))
def test_non_integer_version_after_authentication_closes_and_cleans_queue(
    client: TestClient, version: object
) -> None:
    with client.websocket_connect("/ws") as socket:
        authenticate(socket, "alice-local")
        socket.send_json(command("QueueJoin", {"mode": "MOBA"}))
        assert until(socket, "CommandResult")["payload"]["accepted"]
        assert list(client.app.state.runtime.queue) == ["alice"]
        socket.send_json(command("QueueLeave", protocol_version=version))
        response = socket.receive()
        if response["type"] == "websocket.send":
            assert json.loads(response["text"])["type"] == "ProtocolError"
            response = socket.receive()
        assert response["type"] == "websocket.close"
        assert response["code"] == 4400
    assert not client.app.state.runtime.connections
    assert not client.app.state.runtime.queue
    assert client.get("/health/ready").status_code == 200


def test_integer_version_one_still_allows_two_clients_to_play(client: TestClient) -> None:
    with client.websocket_connect("/ws") as alice, client.websocket_connect("/ws") as bob:
        match_id, version = join(alice, bob)
        alice.send_json(
            command(
                "MovePiece",
                {"piece_id": 9, "destination": {"row": 2, "column": 0}},
                match_id=match_id,
                expected_version=version,
            )
        )
        assert until(alice, "CommandResult")["payload"]["accepted"]
        white = until(alice, "Snapshot")
        until(bob, "Snapshot")
        alice.send_json(
            command("EndTurn", match_id=match_id, expected_version=white["state_version"])
        )
        assert until(alice, "CommandResult")["payload"]["accepted"]
        white = until(alice, "Snapshot")
        until(bob, "Snapshot")
        assert white["payload"]["active_side"] == "BLACK"
        bob.send_json(
            command(
                "MovePiece",
                {"piece_id": 17, "destination": {"row": 5, "column": 0}},
                match_id=match_id,
                expected_version=white["state_version"],
            )
        )
        assert until(bob, "CommandResult")["payload"]["accepted"]
        black = until(bob, "Snapshot")
        until(alice, "Snapshot")
        assert next(p for p in black["payload"]["pieces"] if p["id"] == 17)["position"] == {
            "row": 5,
            "column": 0,
        }
        assert client.get("/health/ready").status_code == 200
