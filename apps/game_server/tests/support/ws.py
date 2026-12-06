from typing import Any
from uuid import uuid4

from starlette.testclient import WebSocketTestSession


def command(kind: str, payload: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "protocol_version": 1,
        "type": kind,
        "request_id": str(uuid4()),
        "payload": payload or {},
        **extra,
    }


def until(socket: WebSocketTestSession, kind: str, request_id: str | None = None) -> dict[str, Any]:
    for _ in range(100):
        event: dict[str, Any] = socket.receive_json()
        if event["type"] == kind and (request_id is None or event.get("request_id") == request_id):
            return event
    raise AssertionError(f"Missing {kind}")


def authenticate(socket: WebSocketTestSession, ticket: str) -> None:
    socket.send_json(command("Authenticate", {"ticket": ticket}))
    assert until(socket, "Authenticated")["payload"]["player_id"] in {"alice", "bob"}


def join(alice: WebSocketTestSession, bob: WebSocketTestSession) -> tuple[str, int]:
    authenticate(alice, "alice-local")
    authenticate(bob, "bob-local")
    alice.send_json(command("QueueJoin", {"mode": "MOBA"}))
    assert until(alice, "CommandResult")["payload"]["accepted"]
    bob.send_json(command("QueueJoin", {"mode": "MOBA"}))
    a = until(alice, "MatchFound")
    b = until(bob, "MatchFound")
    assert a["match_id"] == b["match_id"]
    av = until(alice, "Snapshot")
    bv = until(bob, "Snapshot")
    assert [
        {
            key: value
            for key, value in piece.items()
            if key
            not in {
                "abilities",
                "resources_visible",
                "cooldown",
                "ultimate_charge",
                "move_available",
            }
        }
        for piece in av["payload"]["pieces"]
    ] == [
        {
            key: value
            for key, value in piece.items()
            if key
            not in {
                "abilities",
                "resources_visible",
                "cooldown",
                "ultimate_charge",
                "move_available",
            }
        }
        for piece in bv["payload"]["pieces"]
    ]
    assert av["payload"]["viewer_side"] == "WHITE"
    assert bv["payload"]["viewer_side"] == "BLACK"
    return a["match_id"], av["state_version"]


def public_board(event: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            key: value
            for key, value in piece.items()
            if key
            not in {
                "abilities",
                "move_available",
                "resources_visible",
                "cooldown",
                "ultimate_charge",
            }
        }
        for piece in event["payload"]["pieces"]
    ]


def accepted(
    socket: WebSocketTestSession,
    kind: str,
    match_id: str,
    version: int,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    request = command(kind, payload, match_id=match_id, expected_version=version)
    socket.send_json(request)
    result = until(socket, "CommandResult", request["request_id"])
    assert result["payload"]["accepted"], result
    return until(socket, "Snapshot")
