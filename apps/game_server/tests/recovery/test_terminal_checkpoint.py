"""Archived rooms stay durable without consuming serialization work on every tick."""

from uuid import uuid4

import pytest
from mobachess_core.core.game import Game
from mobachess_core.draft.session import MatchDraft
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Side
from mobachess_server.connection.admission import Principal
from mobachess_server.connection.protocol import Envelope
from mobachess_server.draft.service import DraftService
from mobachess_server.recovery.store import LocalRoomStateStore
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.room import runtime as runtime_module
from mobachess_server.room.models import Room
from mobachess_server.room.runtime import Runtime
from support.settings import settings


async def setup_rooms(tmp_path, now, store=None):
    config = settings(tmp_path)
    runtime = Runtime(
        config,
        LocalResultStore(config.result_directory),
        clock=lambda: now[0],
        room_store=store,
    )
    games = []
    for _ in range(2):
        game = Game(seconds=600, clock=lambda: now[0])
        room = Room(
            str(uuid4()), str(uuid4()), str(uuid4()), game, replay=ReplayRecorder.begin(game)
        )
        runtime.rooms[room.id] = room
        runtime.player_rooms.update({room.white: room.id, room.black: room.id})
        games.append(room)
    terminal, active = games
    assert runtime._record_game(terminal, ReplayCommand("RESIGN", Side.WHITE)).accepted
    cancelled = Room(str(uuid4()), str(uuid4()), str(uuid4()), None)
    cancelled.draft = DraftService(
        cancelled.id, MatchDraft(clock=lambda: now[0]), runtime.draft_store
    )
    runtime.rooms[cancelled.id] = cancelled
    runtime.player_rooms.update({cancelled.white: cancelled.id, cancelled.black: cancelled.id})
    runtime._cancel_draft(cancelled, "DRAFT_RESIGNED", Side.BLACK)
    await runtime.tick()
    assert terminal.locally_saved
    # The first export after publication prepares the reusable terminal JSON.
    assert await runtime._persist()
    return runtime, terminal, active, cancelled


@pytest.mark.asyncio
async def test_old_rooms_are_not_reencoded_while_active_clock_stays_durable(tmp_path, monkeypatch):
    now = [0]
    runtime, terminal, active, cancelled = await setup_rooms(tmp_path, now)
    before = LocalRoomStateStore(runtime.settings.room_directory).load()
    original = runtime_module.export_room

    def export_only_active(room, *args, **kwargs):
        assert room.id not in {terminal.id, cancelled.id}, "Unchanged archived room was reencoded"
        return original(room, *args, **kwargs)

    monkeypatch.setattr(runtime_module, "export_room", export_only_active)
    for second in (1, 2):
        now[0] = second * 1_000_000_000
        await runtime.tick()
        assert not runtime.recovery_pending
    after = LocalRoomStateStore(runtime.settings.room_directory).load()
    for room_id in (terminal.id, cancelled.id):
        assert next(r for r in before["rooms"] if r["id"] == room_id) == next(
            r for r in after["rooms"] if r["id"] == room_id
        )
    assert active.game.snapshot().clock.white_ns == 598_000_000_000
    restored = Runtime(runtime.settings, runtime.store, clock=lambda: 0)
    await restored.restore()
    assert restored.rooms[active.id].game.snapshot() == active.game.snapshot()
    assert restored.rooms[terminal.id].game.snapshot() == terminal.game.snapshot()
    assert restored.rooms[cancelled.id].cancellation == cancelled.cancellation
    assert (
        replay(restored.rooms[terminal.id].replay.export_state()).snapshot()
        == terminal.game.snapshot()
    )


class FailingStore(LocalRoomStateStore):
    fail = False

    def save(self, state):
        if self.fail:
            self.fail = False
            raise OSError("Injected terminal receipt commit failure")
        return super().save(state)


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_commit", [False, True])
async def test_command_after_finish_replaces_cached_receipts_and_recovers(tmp_path, fail_commit):
    now = [0]
    config = settings(tmp_path)
    store = FailingStore(config.room_directory)
    runtime, terminal, _, _ = await setup_rooms(tmp_path, now, store)
    connection, _ = await runtime.attach(Principal(terminal.white), None)
    command = Envelope(
        protocol_version=1,
        type="Resign",
        request_id=str(uuid4()),
        match_id=terminal.id,
        expected_version=terminal.version,
        payload={},
    )
    store.fail = fail_commit
    await runtime.handle(connection, command)
    assert runtime.recovery_pending is fail_commit
    if fail_commit:
        # Retry commits the new JSON; the previous cached terminal snapshot is not reused.
        await runtime.tick()
        assert not runtime.recovery_pending
    receipt = terminal.receipts[(terminal.white, command.request_id)]
    assert not receipt[1]["payload"]["accepted"]
    restored = Runtime(runtime.settings, runtime.store, clock=lambda: 0)
    await restored.restore()
    assert restored.rooms[terminal.id].receipts[(terminal.white, command.request_id)] == receipt
    assert (
        replay(restored.rooms[terminal.id].replay.export_state()).snapshot()
        == terminal.game.snapshot()
    )
