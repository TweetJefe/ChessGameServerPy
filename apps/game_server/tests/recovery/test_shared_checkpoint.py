"""Shared serialization remains identical to old full checkpoints and restores actual play."""

from uuid import uuid4

import pytest
from mobachess_core.core.game import Game
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Position, Side
from mobachess_server.match.visibility import RecipientEventHistory
from mobachess_server.recovery.checkpoint import export_room
from mobachess_server.recovery.store import LocalRoomStateStore, SharedCheckpoint
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.room.models import Room
from mobachess_server.room.runtime import Runtime
from support.settings import settings


@pytest.mark.asyncio
async def test_shared_checkpoint_matches_legacy_and_restores_clock_receipts_and_replay(tmp_path):
    now = [0]
    config = settings(tmp_path)
    runtime = Runtime(config, LocalResultStore(config.result_directory), clock=lambda: now[0])
    game = Game(seconds=600, clock=lambda: now[0])
    room = Room(str(uuid4()), "white", "black", game, replay=ReplayRecorder.begin(game))
    runtime.rooms[room.id] = room
    runtime.player_rooms = {"white": room.id, "black": room.id}
    assert runtime._record_game(room, ReplayCommand("MOVE", Side.WHITE, 9, Position(2, 0))).accepted
    room.receipts[("white", str(uuid4()))] = (
        "fingerprint",
        {"match_id": room.id, "payload": {"accepted": True, "code": "SUCCESS"}},
    )
    for tick in range(3):
        now[0] = tick * 1_000_000_000
        runtime._record_game(room, ReplayCommand("TICK"))
        shared = runtime._export_checkpoint()
        assert isinstance(shared, SharedCheckpoint)
        assert shared["rooms"][0] == export_room(room, runtime._rules_scope(room), now[0])
        assert await runtime._persist()
    before = game.snapshot()
    store = LocalRoomStateStore(config.room_directory)
    saved = store.load()
    assert saved == runtime._export_checkpoint()
    assert store.wal_path.stat().st_size > 0
    saved["rooms"].clear()
    assert store.load()["rooms"]
    now[0] = 0
    restored = Runtime(config, LocalResultStore(config.result_directory), clock=lambda: now[0])
    await restored.restore()
    recovered = restored.rooms[room.id]
    assert recovered.game.snapshot() == before
    assert recovered.receipts == room.receipts
    assert replay(recovered.replay.export_state()).snapshot() == before
    assert restored._record_game(recovered, ReplayCommand("END_TURN", Side.WHITE)).accepted
    assert await restored._persist()
    assert recovered.game.snapshot().active is Side.BLACK


def test_recipient_history_reads_only_new_ids_and_keeps_same_privacy_projection():
    game = Game(clock=lambda: 0)
    history = RecipientEventHistory()
    state = game.snapshot()
    history.observe(state)
    assert game.move(Side.WHITE, 9, Position(2, 0)).accepted
    assert game.end_turn(Side.WHITE).accepted
    state = game.snapshot()
    history.observe(state)
    before = (history.high_water, history.white, history.black)
    history.observe(state)
    assert (history.high_water, history.white, history.black) == before
    assert game.move(Side.BLACK, 17, Position(5, 0)).accepted
    history.observe(game.snapshot())
    assert history.high_water == game.snapshot().events[-1].id
    assert history.white[: len(before[1])] == before[1]


@pytest.mark.parametrize("side", list(Side))
def test_batched_availability_matches_single_recipient_checks(side):
    game = Game(
        hero_assignments={Position(0, 0): "PUDGE", Position(7, 7): "SHIVA"}, clock=lambda: 0
    )
    queries = (
        (1, "HOOK", False),
        (1, "EBISU_LUCK", False),
        (32, "shiva.lotus", False),
        (1, "HOOK", True),
    )
    before = game.export_state()
    expected = tuple(game.visible_ability_availability(side, *query) for query in queries)
    assert game.visible_ability_availability_batch(side, queries) == expected
    assert game.visible_ability_availability_batch(side, ()) == ()
    assert game.export_state() == before
