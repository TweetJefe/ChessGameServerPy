import asyncio
import threading
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mobachess_server.app import create_app
from mobachess_server.connection.admission import Principal
from mobachess_server.draft.domain import DraftTranscript
from mobachess_server.result_delivery.domain import FinalMatchResult
from mobachess_server.settings import Settings
from support.ws import authenticate, command, until


class MemoryRooms:
    def save(self, data: dict[str, Any]) -> None:
        self.state = data

    def load(self) -> None:
        return None


class MemoryResults:
    def save(self, result: FinalMatchResult) -> None:
        pass


class MemoryDrafts:
    def save(self, transcript: DraftTranscript) -> None:
        pass

    def load(self, match_id: str) -> None:
        return None


@pytest.mark.parametrize("setup", ["ordinary", "draft"])
def test_replacement_greeting_precedes_tick_snapshot_while_old_close_is_pending(
    setup: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Settings(local_mode=True, game_setup=setup, tick_seconds=1)
    app = create_app(config, store=MemoryResults(), clock=lambda: 0)
    runtime = app.state.runtime
    runtime.room_store, runtime.draft_store = MemoryRooms(), MemoryDrafts()
    entered, release = threading.Event(), threading.Event()
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as a,
        client.websocket_connect("/ws") as b,
    ):
        authenticate(a, "alice-local")
        authenticate(b, "bob-local")
        a.send_json(command("QueueJoin", {"mode": "MOBA"}))
        until(a, "CommandResult")
        b.send_json(command("QueueJoin", {"mode": "MOBA"}))
        match = until(a, "MatchFound")["match_id"]
        until(b, "MatchFound")
        snapshot_type = "Snapshot" if setup == "ordinary" else "DraftSnapshot"
        until(a, snapshot_type)
        until(b, snapshot_type)
        old = runtime.connections["alice"]
        original_close = old.websocket.close

        async def delayed_close(code: int = 1000, reason: str | None = None) -> None:
            entered.set()
            assert await asyncio.to_thread(release.wait, 5)
            await original_close(code=code, reason=reason)

        monkeypatch.setattr(old.websocket, "close", delayed_close)
        with client.websocket_connect("/ws") as replacement:
            request = command("Authenticate", {"ticket": "alice-local"})
            replacement.send_json(request)
            try:
                assert entered.wait(3)
                assert runtime.connections["alice"] is not old
                assert client.portal is not None
                client.portal.call(runtime.tick)
            finally:
                release.set()
            first = replacement.receive_json()
            assert first["type"] == "Authenticated", first
            assert first["request_id"] == request["request_id"]
            assert first["payload"]["active_match_id"] == match
            assert until(replacement, snapshot_type)["match_id"] == match
            replacement.send_json(command("ResumeMatch", match_id=match))
            assert until(replacement, "CommandResult")["payload"]["code"] == "RESUMED"


@pytest.mark.parametrize("length", [484, 8192])
def test_opaque_signed_ticket_reaches_injected_verifier_unchanged(length: int) -> None:
    # Current platform Ed25519 JWT is 484 chars. Its verifier caps opaque input
    # at 8192; transport validation must not reject it before that port runs.
    ticket = "x" * length
    seen: list[str] = []

    class Verifier:
        def verify(self, value: str) -> Principal | None:
            seen.append(value)
            return Principal("verified-player") if value == ticket else None

    app = create_app(
        Settings(local_mode=False), verifier=Verifier(), store=MemoryResults(), clock=lambda: 0
    )
    app.state.runtime.room_store = MemoryRooms()
    with TestClient(app) as client, client.websocket_connect("/ws") as socket:
        socket.send_json(command("Authenticate", {"ticket": ticket}))
        assert until(socket, "Authenticated")["payload"]["player_id"] == "verified-player"
        assert seen == [ticket]


def test_oversized_ticket_is_rejected_before_verifier_or_attach() -> None:
    class Verifier:
        def verify(self, value: str) -> Principal | None:
            raise AssertionError("Oversized ticket reached verifier")

    app = create_app(
        Settings(local_mode=False), verifier=Verifier(), store=MemoryResults(), clock=lambda: 0
    )
    app.state.runtime.room_store = MemoryRooms()
    with TestClient(app) as client, client.websocket_connect("/ws") as socket:
        socket.send_json(command("Authenticate", {"ticket": "x" * 8193}))
        event = socket.receive()
        assert event["type"] == "websocket.close" and event["code"] == 4401
        assert not app.state.runtime.connections
