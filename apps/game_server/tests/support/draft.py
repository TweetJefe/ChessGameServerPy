from typing import Any

from starlette.testclient import WebSocketTestSession

from support.ws import authenticate, command, until


def draft_join(
    a: WebSocketTestSession, b: WebSocketTestSession
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    authenticate(a, "alice-local")
    authenticate(b, "bob-local")
    a.send_json(command("QueueJoin"))
    assert until(a, "CommandResult")["payload"]["accepted"]
    b.send_json(command("QueueJoin"))
    found = until(a, "MatchFound")
    assert found["payload"]["phase"] == "SELECTION"
    assert until(b, "MatchFound")["match_id"] == found["match_id"]
    return found["match_id"], until(a, "DraftSnapshot"), until(b, "DraftSnapshot")


def latest(socket: WebSocketTestSession, version: int) -> dict[str, Any]:
    while True:
        event = until(socket, "DraftSnapshot")
        if event["state_version"] >= version:
            return event


def act(
    socket: WebSocketTestSession, match: str, version: int, kind: str, payload: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    request = command(kind, payload, match_id=match, expected_version=version)
    socket.send_json(request)
    return request, until(socket, "CommandResult", request["request_id"])


def select_all(
    a: WebSocketTestSession,
    b: WebSocketTestSession,
    match: str,
    av: dict[str, Any],
    bv: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    last_request: dict[str, Any] = {}
    last_receipt: dict[str, Any] = {}
    while av["payload"]["phase"] == "SELECTION":
        expected = av["payload"]["expected"]
        socket, view = (a, av) if expected["side"] == "WHITE" else (b, bv)
        last_request, last_receipt = act(
            socket,
            match,
            view["state_version"],
            "DraftBan" if expected["kind"] == "BAN" else "DraftPick",
            {"hero_id": view["payload"]["available_heroes"][0]},
        )
        assert last_receipt["payload"]["accepted"], last_receipt
        version = last_receipt["state_version"]
        av, bv = latest(a, version), latest(b, version)
    return av, bv, last_request, last_receipt
