import asyncio
import threading
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import httpx
import pytest
from fastapi import WebSocket
from mobachess_core.core.game import Game
from mobachess_core.draft.session import MatchDraft
from mobachess_core.persistence.codec import decode_value
from mobachess_core.state.models import Side
from mobachess_server.app import create_app
from mobachess_server.connection.admission import Principal
from mobachess_server.connection.protocol import Envelope
from mobachess_server.connection.session import Connection
from mobachess_server.draft.domain import DraftTranscript
from mobachess_server.draft.service import DraftService
from mobachess_server.recovery.store import LocalRoomStateStore
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.room.models import Room
from mobachess_server.room.runtime import Runtime
from mobachess_server.settings import Settings


class WriteGate:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.done = threading.Event()

    def wait(self) -> None:
        self.started.set()
        if not self.release.wait(5):
            raise OSError("Timed out waiting for test release")


class GatedRoomStore(LocalRoomStateStore):
    def __init__(self, path: Path, gate: WriteGate) -> None:
        super().__init__(path)
        self.gate = gate
        self.calls = 0

    def save(self, state: dict[str, Any]) -> None:
        self.calls += 1
        if self.calls != 1:
            super().save(state)
            return
        try:
            self.gate.wait()
            super().save(state)
        finally:
            self.gate.done.set()


def config(path: Path) -> Settings:
    return Settings(
        local_mode=True,
        game_setup="ordinary",
        seconds=1,
        tick_seconds=0.01,
        room_directory=path / "rooms",
        result_directory=path / "results",
        draft_directory=path / "drafts",
    )


async def cancel_and_check(task: asyncio.Task[Any], gate: WriteGate, count: int = 1) -> None:
    assert await asyncio.to_thread(gate.started.wait, 2)
    for _ in range(count):
        task.cancel()
        # Give cancellation and shield callbacks their event-loop turns.
        for _ in range(5):
            await asyncio.sleep(0)
        assert not task.done(), "Cancellation completed while the storage writer was active"
    gate.release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert gate.done.is_set()


async def release_writer(task: asyncio.Task[Any], gate: WriteGate) -> None:
    gate.release.set()
    await asyncio.gather(task, return_exceptions=True)
    assert await asyncio.to_thread(gate.done.wait, 2)


@pytest.mark.parametrize("cancellations", [1, 3])
async def test_cancelled_tick_finishes_checkpoint_before_next_tick(
    tmp_path: Path, cancellations: int
) -> None:
    settings = config(tmp_path)
    gate = WriteGate()
    store = GatedRoomStore(settings.room_directory, gate)
    now = [0]
    runtime = Runtime(
        settings,
        LocalResultStore(settings.result_directory),
        clock=lambda: now[0],
        room_store=store,
    )
    room = Room(str(uuid4()), "alice", "bob", Game(seconds=1, clock=lambda: now[0]))
    runtime.rooms[room.id] = room
    runtime.player_rooms = {"alice": room.id, "bob": room.id}
    task = asyncio.create_task(runtime.tick())
    try:
        await cancel_and_check(task, gate, cancellations)
    finally:
        await release_writer(task, gate)
    now[0] = 2_000_000_000
    await runtime.tick()
    saved = store.load()
    assert saved is not None
    assert decode_value(saved["rooms"][0]["game"]).snapshot.outcome.finished
    assert room.final_result is not None and room.locally_saved


async def test_cancelled_command_publishes_receipt_after_commit(tmp_path: Path) -> None:
    settings = config(tmp_path)
    gate = WriteGate()
    store = GatedRoomStore(settings.room_directory, gate)
    runtime = Runtime(settings, LocalResultStore(settings.result_directory), room_store=store)
    connection = Connection(Principal("alice"), cast(WebSocket, object()), asyncio.Queue(64))
    runtime.connections["alice"] = connection
    command = Envelope(protocol_version=1, type="QueueJoin", request_id=str(uuid4()), payload={})
    task = asyncio.create_task(runtime.handle(connection, command))
    try:
        await cancel_and_check(task, gate)
    finally:
        await release_writer(task, gate)
    assert connection.staged is None
    receipt = connection.outgoing.get_nowait()
    assert receipt["request_id"] == command.request_id
    assert receipt["payload"] == {"accepted": True, "code": "QUEUED"}
    saved = store.load()
    assert saved is not None
    assert ("alice", command.request_id) in decode_value(saved["lobby_receipts"])


async def test_cancelled_draft_adopts_the_saved_transition() -> None:
    gate = WriteGate()
    saved: list[DraftTranscript] = []

    class Store:
        def save(self, transcript: DraftTranscript) -> None:
            try:
                gate.wait()
                saved.append(transcript)
            finally:
                gate.done.set()

    service = DraftService(str(uuid4()), MatchDraft(clock=lambda: 0), Store())
    task = asyncio.create_task(service.ban(Side.WHITE, "PUDGE"))
    try:
        await cancel_and_check(task, gate)
    finally:
        await release_writer(task, gate)
    assert service.version == 2
    assert service.snapshot().step == 1
    assert service.snapshot().bans == ("PUDGE",)
    assert service.transcript == saved[-1]


async def test_cancelled_restore_preserves_storage_exception(tmp_path: Path) -> None:
    settings = config(tmp_path)
    gate = WriteGate()

    class Store:
        def save(self, state: dict[str, Any]) -> None:
            raise AssertionError("Read-only restore")

        def load(self) -> dict[str, Any] | None:
            try:
                gate.wait()
                raise OSError("checkpoint read failed")
            finally:
                gate.done.set()

    runtime = Runtime(settings, LocalResultStore(settings.result_directory), room_store=Store())
    task = asyncio.create_task(runtime.restore())
    assert await asyncio.to_thread(gate.started.wait, 2)
    task.cancel()
    try:
        for _ in range(5):
            await asyncio.sleep(0)
        gate.release.set()
        with pytest.raises(OSError, match="checkpoint read failed"):
            await task
    finally:
        await release_writer(task, gate)


async def test_failed_ticker_is_not_ready_and_releases_directory_lock(tmp_path: Path) -> None:
    settings = config(tmp_path)
    app = create_app(settings)
    failed = asyncio.Event()

    async def broken_tick() -> None:
        failed.set()
        raise RuntimeError("unexpected ticker failure")

    app.state.runtime.tick = broken_tick
    lifespan = app.router.lifespan_context(app)
    await lifespan.__aenter__()
    try:
        assert await asyncio.wait_for(failed.wait(), 2)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            status = (await client.get("/health/ready")).status_code
        with pytest.raises(RuntimeError, match="unexpected ticker failure"):
            await lifespan.__aexit__(None, None, None)
        assert status == 503
        probe = LocalRoomStateStore(settings.room_directory)
        probe.acquire()
        probe.close()
    finally:
        app.state.runtime.room_store.close()
