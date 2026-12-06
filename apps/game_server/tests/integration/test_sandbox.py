"""Separate sandbox endpoint reuses auth, protocol, idempotency and actual core."""

import asyncio
import json
import socket
import threading
import time

import pytest
import uvicorn
import websockets
from fastapi.testclient import TestClient
from mobachess_server.app import create_app
from mobachess_server.connection.admission import LocalTicketVerifier
from mobachess_server.settings import Settings
from starlette.websockets import WebSocketDisconnect
from support.settings import settings
from support.ws import authenticate, command, until


def enter(ws):
    authenticate(ws, "alice-local")
    ws.send_json(command("SandboxJoin"))
    found = until(ws, "MatchFound")
    assert found["payload"]["phase"] == "MATCH"
    return found["match_id"], until(ws, "Snapshot")


def test_private_editor_duplicates_stale_side_shop_reconnect_isolation(tmp_path):
    app = create_app(settings(tmp_path))
    with TestClient(app) as client, client.websocket_connect("/ws/sandbox") as ws:
        match, snap = enter(ws)
        assert snap["payload"]["sandbox"]["enabled"] is True
        assert snap["payload"]["sandbox"]["unlimited"] is True
        assert snap["payload"]["clock"]["running_side"] is None
        assert len(snap["payload"]["pieces"]) == 2
        assert any(e["hero_id"] == "PUDGE" for e in snap["payload"]["sandbox"]["catalog"])
        place = command(
            "SandboxPlace",
            {
                "body": "ROOK",
                "hero_id": "PUDGE",
                "side": "WHITE",
                "position": {"row": 3, "column": 3},
            },
            match_id=match,
            expected_version=snap["state_version"],
        )
        ws.send_json(place)
        receipt = until(ws, "CommandResult")
        assert receipt["payload"]["accepted"], receipt
        snap = until(ws, "Snapshot")
        actor = next(p for p in snap["payload"]["pieces"] if p["hero_id"] == "PUDGE")
        assert next(a for a in actor["abilities"] if a["id"] == "EBISU_LUCK")["available"]
        ws.send_json(place)
        assert until(ws, "CommandResult") == receipt
        assert until(ws, "Snapshot")["state_version"] == snap["state_version"]
        place["payload"]["position"]["row"] = 4
        ws.send_json(place)
        assert until(ws, "CommandResult")["payload"]["code"] == "REQUEST_ID_CONFLICT"
        until(ws, "Snapshot")
        ws.send_json(command("SandboxClear", match_id=match, expected_version=1))
        assert until(ws, "CommandResult")["payload"]["code"] == "STALE_VERSION"
        until(ws, "Snapshot")
        for kind, payload in [
            ("CastAbility", {"piece_id": actor["id"], "ability_id": "EBISU_LUCK"}),
            ("CastAbility", {"piece_id": actor["id"], "ability_id": "EBISU_LUCK"}),
            ("BuyItem", {"piece_id": 1, "item_id": "WITHERED_BRANCH"}),
            ("UseItem", {"piece_id": 1, "slot": 0, "target": {"row": 1, "column": 1}}),
            ("EndTurn", {}),
        ]:
            ws.send_json(
                command(kind, payload, match_id=match, expected_version=snap["state_version"])
            )
            result = until(ws, "CommandResult")
            assert result["payload"]["accepted"], result
            snap = until(ws, "Snapshot")
        assert snap["payload"]["viewer_side"] == snap["payload"]["active_side"] == "BLACK"
        assert not app.state.runtime.rooms and not app.state.runtime.player_rooms
        assert not app.state.runtime.queue
        with client.websocket_connect("/ws") as normal:
            authenticate(normal, "alice-local")
            normal.send_json(
                command("EndTurn", match_id=match, expected_version=snap["state_version"])
            )
            assert until(normal, "CommandResult")["payload"]["code"] == "NOT_A_PARTICIPANT"
        with client.websocket_connect("/ws/sandbox") as other:
            authenticate(other, "bob-local")
            other.send_json(command("SandboxJoin"))
            assert until(other, "MatchFound")["match_id"] != match
            assert len(until(other, "Snapshot")["payload"]["pieces"]) == 2
            other.send_json(
                command("SandboxClear", match_id=match, expected_version=snap["state_version"])
            )
            assert until(other, "CommandResult")["payload"]["code"] == "NOT_A_PARTICIPANT"
    with TestClient(app) as client, client.websocket_connect("/ws/sandbox") as ws:
        resumed, restored = enter(ws)
        assert resumed == match
        assert restored["state_version"] == snap["state_version"]
        assert restored["payload"]["pieces"] == snap["payload"]["pieces"]
        assert not list((tmp_path / "results").glob("**/*.json"))


def test_sandbox_disabled_outside_local_mode_and_bad_admission(tmp_path):
    config = Settings(local_mode=False, result_directory=tmp_path / "results")
    with TestClient(create_app(config, verifier=LocalTicketVerifier())) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/sandbox"):
                pass
    with TestClient(create_app(settings(tmp_path))) as client:
        with client.websocket_connect("/ws/sandbox") as ws:
            ws.send_json(command("Authenticate", {"ticket": "bogus"}))
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()


@pytest.mark.asyncio
async def test_real_tcp_websocket_training_flow(tmp_path):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_app(settings(tmp_path)), log_level="error"))
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline
            await asyncio.sleep(0.02)
        async with websockets.connect(f"ws://127.0.0.1:{port}/ws/sandbox") as ws:
            await ws.send(json.dumps(command("Authenticate", {"ticket": "alice-local"})))
            assert json.loads(await asyncio.wait_for(ws.recv(), 5))["type"] == "Authenticated"
            await ws.send(json.dumps(command("SandboxJoin")))
            events = [json.loads(await asyncio.wait_for(ws.recv(), 5)) for _ in range(3)]
            snap = next(e for e in events if e["type"] == "Snapshot")
            await ws.send(
                json.dumps(
                    command(
                        "EndTurn", match_id=snap["match_id"], expected_version=snap["state_version"]
                    )
                )
            )
            result = json.loads(await asyncio.wait_for(ws.recv(), 5))
            assert result["payload"]["accepted"]
            after = json.loads(await asyncio.wait_for(ws.recv(), 5))
            assert after["payload"]["viewer_side"] == "BLACK"
    finally:
        server.should_exit = True
        await asyncio.to_thread(thread.join, 5)
        listener.close()
    assert not thread.is_alive()
