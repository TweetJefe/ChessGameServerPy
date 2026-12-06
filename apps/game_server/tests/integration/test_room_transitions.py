from pathlib import Path
from typing import Any, cast

from fastapi import WebSocket
from mobachess_server.connection.admission import Principal
from mobachess_server.connection.protocol import Envelope
from mobachess_server.connection.session import Connection
from mobachess_server.recovery.store import LocalRoomStateStore
from mobachess_server.result_delivery.domain import FinalMatchResult
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.room.runtime import Runtime
from support.settings import settings
from support.ws import command


def messages(connection: Connection) -> list[dict[str, Any]]:
    events = []
    while not connection.outgoing.empty():
        events.append(connection.outgoing.get_nowait())
    return events


async def send(runtime: Runtime, peer: Connection, kind: str, **fields: Any) -> None:
    await runtime.handle(peer, Envelope.model_validate(command(kind, **fields)))


async def players(runtime: Runtime) -> tuple[Connection, Connection]:
    alice, _ = await runtime.attach(Principal("alice"), cast(WebSocket, None))
    bob, _ = await runtime.attach(Principal("bob"), cast(WebSocket, None))
    await send(runtime, alice, "QueueJoin")
    await send(runtime, bob, "QueueJoin")
    messages(alice)
    messages(bob)
    return alice, bob


async def test_finished_room_stays_quiet_during_rematch(tmp_path: Path) -> None:
    config = settings(tmp_path)
    runtime = Runtime(config, LocalResultStore(config.result_directory), clock=lambda: 0)
    alice, bob = await players(runtime)
    old = runtime.player_rooms["alice"]
    await send(runtime, alice, "Resign", match_id=old, expected_version=1)
    assert any(
        e["type"] == "Snapshot" and e["payload"]["outcome"]["finished"] for e in messages(alice)
    )
    messages(bob)
    await runtime.tick()
    assert not messages(alice)
    await send(runtime, alice, "QueueJoin")
    messages(alice)
    await send(runtime, bob, "ResumeMatch", match_id=old)
    assert any(e["type"] == "Snapshot" and e["match_id"] == old for e in messages(bob))
    assert not messages(alice)
    await send(runtime, bob, "QueueJoin")
    new = runtime.player_rooms["alice"]
    assert new != old
    await runtime.tick()
    for peer in (alice, bob):
        assert {e["match_id"] for e in messages(peer) if e["type"] == "Snapshot"} == {new}


async def test_draft_start_is_delivered_after_checkpoint_retry(tmp_path: Path) -> None:
    class FailingCheckpoint(LocalRoomStateStore):
        broken = False

        def save(self, state: dict[str, Any]) -> None:
            if self.broken:
                raise OSError("Temporary checkpoint failure")
            super().save(state)

    config = settings(tmp_path, "draft")
    store = FailingCheckpoint(config.room_directory)
    now = [0]
    runtime = Runtime(
        config, LocalResultStore(config.result_directory), lambda: now[0], room_store=store
    )
    alice, bob = await players(runtime)
    now[0] = 500_000_000_000
    store.broken = True
    await runtime.tick()
    for peer in (alice, bob):
        assert [e["type"] for e in messages(peer)] == ["StorageStatus"]
    await runtime.tick()  # A second failed write must retain the pending transition.
    store.broken = False
    await runtime.tick()
    for peer in (alice, bob):
        events = messages(peer)
        phases = [e["type"] for e in events if e["type"] != "StorageStatus"]
        assert phases == ["DraftSnapshot", "MatchStarted", "Snapshot"]
        assert events[-1]["state_version"] == 1


async def test_reconnect_discovers_result_awaiting_local_save(tmp_path: Path) -> None:
    config = settings(tmp_path)

    class FailingResults(LocalResultStore):
        def save(self, result: FinalMatchResult) -> None:
            raise OSError("Temporary result failure")

    runtime = Runtime(config, FailingResults(config.result_directory), clock=lambda: 0)
    alice, _ = await players(runtime)
    match = runtime.player_rooms["alice"]
    await send(runtime, alice, "Resign", match_id=match, expected_version=1)
    assert not runtime.rooms[match].locally_saved
    assert runtime.active_match_id("alice") == match
    runtime.store = LocalResultStore(config.result_directory)
    await runtime.tick()
    assert runtime.active_match_id("alice") is None


async def test_retry_queue_join_after_transient_storage_failure(tmp_path: Path) -> None:
    config = settings(tmp_path)
    runtime = Runtime(config, LocalResultStore(config.result_directory), clock=lambda: 0)
    alice, _ = await runtime.attach(Principal("alice"), cast(WebSocket, None))
    request = Envelope.model_validate(command("QueueJoin"))
    runtime.storage_healthy = False
    await runtime.handle(alice, request)
    assert messages(alice)[0]["payload"]["code"] == "LOCAL_STORAGE_UNAVAILABLE"
    assert runtime.storage_healthy
    await runtime.handle(alice, request)
    assert messages(alice)[0]["payload"]["code"] == "QUEUED"
    assert list(runtime.queue) == ["alice"]
