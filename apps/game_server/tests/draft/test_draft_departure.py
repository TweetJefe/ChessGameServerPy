"""Draft departure uses server time, durable terminal state and no game result."""

from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import WebSocket
from mobachess_core.state.models import Side
from mobachess_server.connection.admission import Principal
from mobachess_server.connection.protocol import Envelope
from mobachess_server.connection.session import Connection
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.room.runtime import Runtime
from support.settings import settings
from support.ws import command

NS = 1_000_000_000


class MemoryRooms:
    state: dict[str, Any] | None = None
    broken = False

    def save(self, state: dict[str, Any]) -> None:
        if self.broken:
            raise OSError("temporary storage failure")
        self.state = deepcopy(state)

    def load(self) -> dict[str, Any] | None:
        return deepcopy(self.state)


class MemoryDrafts:
    def save(self, transcript: Any) -> None:
        pass


def drain(peer: Connection) -> list[dict[str, Any]]:
    result = []
    while not peer.outgoing.empty():
        result.append(peer.outgoing.get_nowait())
    return result


async def send(runtime: Runtime, peer: Connection, kind: str, **fields: Any) -> Envelope:
    request = Envelope.model_validate(command(kind, **fields))
    await runtime.handle(peer, request)
    return request


async def joined(
    tmp_path: Path, *, drafts: MemoryDrafts | None = None
) -> tuple[Runtime, list[int], Connection, Connection, MemoryRooms]:
    now = [0]
    config = settings(tmp_path, "draft")
    store = MemoryRooms()
    runtime = Runtime(
        config,
        LocalResultStore(config.result_directory),
        lambda: now[0],
        draft_store=drafts or MemoryDrafts(),
        room_store=store,
    )
    alice, _ = await runtime.attach(Principal("alice"), cast(WebSocket, None))
    bob, _ = await runtime.attach(Principal("bob"), cast(WebSocket, None))
    await send(runtime, alice, "QueueJoin")
    await send(runtime, bob, "QueueJoin")
    drain(alice)
    drain(bob)
    return runtime, now, alice, bob, store


@pytest.mark.asyncio
async def test_resign_cancels_without_game_or_result_and_retry_survives_rematch(
    tmp_path: Path,
) -> None:
    runtime, now, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    request = await send(runtime, alice, "Resign", match_id=match, expected_version=1)
    events = drain(alice)
    receipt = next(event for event in events if event["type"] == "CommandResult")
    assert receipt["payload"]["accepted"]
    cancellation = next(event for event in events if event["type"] == "MatchCancelled")
    assert cancellation["state_version"] == 2
    assert cancellation["payload"] == {"reason": "DRAFT_RESIGNED", "player_side": "WHITE"}
    room = runtime.rooms[match]
    assert room.game is None and room.final_result is None and not room.locally_saved
    assert runtime.active_match_id("alice") is None
    drain(bob)
    now[0] = 1000 * NS
    await runtime.tick()
    assert not drain(alice) and not drain(bob)
    assert room.draft is not None and not room.draft.snapshot().actions
    await send(runtime, alice, "QueueJoin")
    await send(runtime, bob, "QueueJoin")
    assert runtime.player_rooms["alice"] != match
    drain(alice)
    await runtime.handle(alice, request)
    assert drain(alice) == [receipt]


@pytest.mark.asyncio
async def test_grace_presence_reconnect_and_replaced_socket_detach(tmp_path: Path) -> None:
    runtime, now, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    await runtime.detach(bob)
    presence = [e for e in drain(alice) if e["type"] == "DraftPresence"]
    assert next(e for e in presence if e["payload"]["player_side"] == "BLACK")["payload"] == {
        "player_side": "BLACK",
        "connected": False,
        "reconnect_remaining_ms": 45000,
    }
    assert {e["state_version"] for e in presence} == {1}
    now[0] = 45 * NS - 1
    resumed, _ = await runtime.attach(Principal("bob"), cast(WebSocket, None))
    replacement, _ = await runtime.attach(Principal("bob"), cast(WebSocket, None))
    await runtime.detach(resumed)
    assert not runtime.rooms[match].reconnect_deadlines
    await runtime.tick()
    assert runtime.rooms[match].cancellation is None
    assert runtime.rooms[match].draft is not None
    assert runtime.rooms[match].draft.snapshot().action_ns == 20 * NS
    assert runtime.rooms[match].draft.snapshot().reserve_ns[Side.WHITE] == 60 * NS
    assert any(e["type"] == "DraftPresence" for e in drain(replacement))


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["tick", "command", "attach"])
async def test_exact_grace_deadline_precedes_every_entry_point(tmp_path: Path, entry: str) -> None:
    runtime, now, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    await runtime.detach(bob)
    drain(alice)
    now[0] = 45 * NS
    if entry == "tick":
        await runtime.tick()
    elif entry == "command":
        await send(
            runtime,
            alice,
            "DraftBan",
            match_id=match,
            expected_version=1,
            payload={"hero_id": "PUDGE"},
        )
    else:
        resumed, _ = await runtime.attach(Principal("bob"), cast(WebSocket, None))
        await send(runtime, resumed, "ResumeMatch", match_id=match)
    room = runtime.rooms[match]
    assert room.cancellation is not None
    assert room.cancellation.reason == "RECONNECT_TIMEOUT"
    assert room.cancellation.player_side is Side.BLACK
    assert room.game is None and room.draft is not None and not room.draft.snapshot().actions
    assert any(e["type"] == "MatchCancelled" for e in drain(alice))


@pytest.mark.asyncio
async def test_both_offline_first_expiry_wins(tmp_path: Path) -> None:
    runtime, now, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    await runtime.detach(bob)
    now[0] = NS
    await runtime.detach(alice)
    now[0] = 45 * NS
    await runtime.tick()
    cancellation = runtime.rooms[match].cancellation
    assert cancellation is not None and cancellation.player_side is Side.BLACK


@pytest.mark.asyncio
async def test_restart_keeps_remaining_grace_and_terminal_cancellation(tmp_path: Path) -> None:
    runtime, now, alice, bob, store = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    await runtime.detach(bob)
    now[0] = 20 * NS
    await runtime.tick()
    now[0] = 0
    resumed = Runtime(
        runtime.settings,
        runtime.store,
        lambda: now[0],
        draft_store=MemoryDrafts(),
        room_store=store,
    )
    await resumed.restore()
    assert resumed.rooms[match].reconnect_deadlines == {Side.WHITE: 45 * NS, Side.BLACK: 25 * NS}
    returned, _ = await resumed.attach(Principal("alice"), cast(WebSocket, None))
    now[0] = 25 * NS
    await resumed.tick()
    assert resumed.rooms[match].cancellation is not None
    restored = Runtime(
        runtime.settings,
        runtime.store,
        lambda: now[0],
        draft_store=MemoryDrafts(),
        room_store=store,
    )
    await restored.restore()
    assert restored.active_match_id("alice") is None
    assert restored.rooms[match].cancellation == resumed.rooms[match].cancellation
    assert any(e["type"] == "MatchCancelled" for e in drain(returned))


@pytest.mark.asyncio
async def test_failed_cancel_checkpoint_publishes_only_after_retry(tmp_path: Path) -> None:
    runtime, _, alice, bob, store = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    store.broken = True
    request = await send(runtime, alice, "Resign", match_id=match, expected_version=1)
    assert not any(e["type"] == "MatchCancelled" for e in drain(alice) + drain(bob))
    assert runtime.recovery_pending
    store.broken = False
    await runtime.handle(alice, request)
    assert any(e["type"] == "MatchCancelled" for e in drain(alice))
    assert runtime.rooms[match].cancellation is not None


@pytest.mark.asyncio
async def test_stale_resign_does_not_cancel(tmp_path: Path) -> None:
    runtime, _, alice, _, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    await send(runtime, alice, "Resign", match_id=match, expected_version=0)
    assert runtime.rooms[match].cancellation is None
    assert (
        next(e for e in drain(alice) if e["type"] == "CommandResult")["payload"]["code"]
        == "STALE_VERSION"
    )


@pytest.mark.asyncio
async def test_resign_in_preparation_and_presence_does_not_change_version(tmp_path: Path) -> None:
    runtime, _, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    room = runtime.rooms[match]
    assert room.draft is not None
    while room.draft.snapshot().expected is not None:
        expected = room.draft.snapshot().expected
        assert expected is not None
        await room.draft.choose(expected.side, room.draft.available_heroes()[0])
    assert room.draft.snapshot().phase.value == "PREPARATION"
    version = room.version
    await runtime.detach(bob)
    assert room.version == version
    await send(runtime, alice, "Resign", match_id=match, expected_version=version)
    assert room.cancellation is not None and room.cancellation.version == version + 1
    assert room.game is None


@pytest.mark.asyncio
async def test_complete_draft_waits_for_missing_player_without_resetting_clocks(
    tmp_path: Path,
) -> None:
    runtime, now, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    room = runtime.rooms[match]
    assert room.draft is not None
    while room.draft.snapshot().expected is not None:
        expected = room.draft.snapshot().expected
        assert expected is not None
        await room.draft.choose(expected.side, room.draft.available_heroes()[0])
    await runtime.detach(bob)
    now[0] = 15 * NS
    await runtime.tick()
    assert room.draft.snapshot().phase.value == "PREPARATION"
    assert room.draft.snapshot().preparation_ns == 60 * NS
    assert room.game is None
    await runtime.attach(Principal("bob"), cast(WebSocket, None))
    await runtime.tick()
    assert room.game is None
    now[0] += 60 * NS
    await runtime.tick()
    assert room.game is not None and room.cancellation is None
    assert any(e["type"] == "MatchStarted" for e in drain(alice))


@pytest.mark.asyncio
async def test_cancellation_checkpoint_rejects_terminal_version_mismatch(tmp_path: Path) -> None:
    from mobachess_server.recovery.store import RecoveryError

    runtime, now, alice, _, store = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    await send(runtime, alice, "Resign", match_id=match, expected_version=1)
    assert store.state is not None
    store.state["rooms"][0]["cancellation"]["version"] = 1
    restored = Runtime(
        runtime.settings,
        runtime.store,
        lambda: now[0],
        draft_store=MemoryDrafts(),
        room_store=store,
    )
    with pytest.raises(RecoveryError):
        await restored.restore()


@pytest.mark.asyncio
@pytest.mark.parametrize("elapsed", [5, 25, 79])
async def test_offline_freezes_action_reserve_and_auto_actions(
    tmp_path: Path, elapsed: int
) -> None:
    runtime, now, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    room = runtime.rooms[match]
    assert room.draft is not None
    now[0] = elapsed * NS
    await runtime.detach(bob)
    frozen = room.draft.snapshot()
    version = room.version
    now[0] += 44 * NS
    await runtime.tick()
    assert room.draft.snapshot() == frozen
    assert room.version == version
    # The pause is longer than the remaining budget for the 79-second case.
    assert not frozen.actions and room.cancellation is None
    await runtime.attach(Principal("bob"), cast(WebSocket, None))
    await runtime.tick()
    assert room.draft.snapshot() == frozen
    now[0] += NS
    await runtime.tick()
    if elapsed == 79:
        assert room.draft.snapshot().actions[0].automatic
    else:
        expected = 20 * NS - (elapsed + 1) * NS if elapsed < 20 else 0
        assert room.draft.snapshot().action_ns == expected
    drain(alice)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["DraftBan", "DraftPick", "PlaceHero", "ClearHeroPlacement"])
async def test_manual_draft_input_is_rejected_while_paused(tmp_path: Path, kind: str) -> None:
    runtime, now, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    room = runtime.rooms[match]
    assert room.draft is not None
    await runtime.detach(bob)
    drain(alice)
    before = room.draft.snapshot()
    now[0] = 40 * NS
    payload: dict[str, Any] = {"hero_id": "PUDGE"}
    if kind == "PlaceHero":
        payload["square"] = {"row": 1, "column": 0}
    await send(runtime, alice, kind, payload=payload, match_id=match, expected_version=room.version)
    receipt = next(e for e in drain(alice) if e["type"] == "CommandResult")
    assert receipt["payload"]["code"] == "DRAFT_PAUSED"
    assert not receipt["payload"]["accepted"]
    assert room.draft.snapshot() == before
    await send(runtime, alice, "Resign", match_id=match, expected_version=room.version)
    assert room.cancellation is not None and room.cancellation.reason == "DRAFT_RESIGNED"


@pytest.mark.asyncio
async def test_one_of_two_offline_players_returning_does_not_resume(tmp_path: Path) -> None:
    runtime, now, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    room = runtime.rooms[match]
    assert room.draft is not None
    now[0] = 5 * NS
    await runtime.detach(bob)
    frozen = room.draft.snapshot()
    now[0] = 10 * NS
    await runtime.detach(alice)
    now[0] = 20 * NS
    await runtime.attach(Principal("bob"), cast(WebSocket, None))
    now[0] = 30 * NS
    await runtime.tick()
    assert room.draft.snapshot() == frozen
    await runtime.attach(Principal("alice"), cast(WebSocket, None))
    now[0] += NS
    await runtime.tick()
    assert room.draft.snapshot().action_ns == frozen.action_ns - NS


@pytest.mark.asyncio
async def test_paused_restart_preserves_budgets_and_old_thirty_second_checkpoint(
    tmp_path: Path,
) -> None:
    runtime, now, _, bob, store = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    room = runtime.rooms[match]
    assert room.draft is not None
    now[0] = 25 * NS
    await runtime.detach(bob)
    frozen = room.draft.snapshot()
    now[0] = 30 * NS
    await runtime.tick()
    assert store.state is not None
    # An earlier release may have persisted <=30s of reconnect grace.
    store.state["rooms"][0]["reconnect_remaining_ns"] = {"BLACK": 30 * NS}
    now[0] = 0
    restored = Runtime(
        runtime.settings,
        runtime.store,
        lambda: now[0],
        draft_store=MemoryDrafts(),
        room_store=store,
    )
    await restored.restore()
    assert restored.rooms[match].reconnect_deadlines[Side.BLACK] == 30 * NS
    await restored.attach(Principal("alice"), cast(WebSocket, None))
    now[0] = 20 * NS
    await restored.tick()
    assert restored.rooms[match].draft is not None
    assert restored.rooms[match].draft.snapshot() == frozen
    await restored.attach(Principal("bob"), cast(WebSocket, None))
    now[0] += NS
    await restored.tick()
    assert restored.rooms[match].draft.snapshot().reserve_ns[Side.WHITE] == 54 * NS


@pytest.mark.asyncio
async def test_disconnect_clock_sample_storage_failure_still_pauses(tmp_path: Path) -> None:
    class SwitchDrafts(MemoryDrafts):
        broken = False

        def save(self, transcript: Any) -> None:
            if self.broken:
                raise OSError("draft archive unavailable")

    runtime, now, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    room = runtime.rooms[match]
    assert room.draft is not None
    drafts = SwitchDrafts()
    room.draft._store = drafts
    drafts.broken = True
    now[0] = 80 * NS  # Sampling the disconnect attempts an automatic action + save.
    await runtime.detach(bob)
    assert "bob" not in runtime.connections
    assert room.reconnect_deadlines == {Side.BLACK: 125 * NS}
    assert room.draft_storage_failed
    assert room.draft.snapshot().actions == ()  # Failed candidate was not adopted.
    now[0] += 10 * NS
    await runtime.tick()
    assert room.draft.snapshot().actions == ()
    drafts.broken = False
    await runtime.tick()
    assert not room.draft_storage_failed
    assert room.draft.snapshot().actions == ()
    await runtime.attach(Principal("bob"), cast(WebSocket, None))
    now[0] += NS
    await runtime.tick()
    assert room.draft.snapshot().action_ns == 19 * NS
    assert any(e["type"] == "StorageStatus" for e in drain(alice))


@pytest.mark.asyncio
async def test_deadline_between_admission_and_draft_advance_cannot_apply_command(
    tmp_path: Path,
) -> None:
    runtime, now, alice, bob, _ = await joined(tmp_path)
    match = runtime.player_rooms["alice"]
    room = runtime.rooms[match]
    await runtime.detach(bob)
    drain(alice)
    advance = runtime._advance_room

    async def late_advance(current: Any) -> bool:
        now[0] = 45 * NS
        return await advance(current)

    runtime._advance_room = late_advance  # type: ignore[method-assign]
    # Even a guessed terminal version must never admit a cancelled-room pick.
    await send(
        runtime, alice, "DraftBan", payload={"hero_id": "PUDGE"}, match_id=match, expected_version=2
    )
    assert room.cancellation is not None
    assert room.draft is not None and not room.draft.snapshot().actions
    assert (
        next(e for e in drain(alice) if e["type"] == "CommandResult")["payload"]["code"]
        == "MATCH_CANCELLED"
    )


@pytest.mark.asyncio
async def test_reconnect_with_initial_archive_unavailable_cannot_leak_connection(
    tmp_path: Path,
) -> None:
    class BrokenDrafts(MemoryDrafts):
        broken = True

        def save(self, transcript: Any) -> None:
            if self.broken:
                raise OSError("initial draft archive unavailable")

    drafts = BrokenDrafts()
    runtime, now, _, bob, _ = await joined(tmp_path, drafts=drafts)
    match = runtime.player_rooms["alice"]
    room = runtime.rooms[match]
    assert room.draft is not None
    assert room.draft.transcript is None and room.draft_storage_failed
    await runtime.detach(bob)
    assert Side.BLACK in room.reconnect_deadlines
    now[0] = 10 * NS
    returned, old = await runtime.attach(Principal("bob"), cast(WebSocket, None))
    assert old is None and runtime.connections["bob"] is returned
    assert not room.reconnect_deadlines
    # No archive write is needed to reanchor unchanged history during reconnect.
    assert room.draft.transcript is None and room.draft.version == 1
    assert room.draft.snapshot().action_ns == 20 * NS
    drafts.broken = False
    await runtime.tick()
    assert not room.draft_storage_failed
    assert room.draft.snapshot().action_ns == 20 * NS
    now[0] += NS
    await runtime.tick()
    assert room.draft.snapshot().action_ns == 19 * NS


@pytest.mark.asyncio
async def test_second_and_later_voluntary_departure_records_loss_after_restart(
    tmp_path: Path,
) -> None:
    runtime, now, alice, bob, store = await joined(tmp_path)
    first = runtime.player_rooms["alice"]
    await send(runtime, alice, "Resign", match_id=first, expected_version=1)
    restored = Runtime(
        runtime.settings,
        runtime.store,
        lambda: now[0],
        draft_store=MemoryDrafts(),
        room_store=store,
    )
    await restored.restore()
    alice, _ = await restored.attach(Principal("alice"), cast(WebSocket, None))
    bob, _ = await restored.attach(Principal("bob"), cast(WebSocket, None))
    for _ in range(2):
        await send(restored, alice, "QueueJoin")
        await send(restored, bob, "QueueJoin")
        match = restored.player_rooms["alice"]
        alice_events, bob_events = drain(alice), drain(bob)
        assert next(e for e in alice_events if e["type"] == "DraftSnapshot")["payload"][
            "resign_counts_as_loss"
        ]
        assert not next(e for e in bob_events if e["type"] == "DraftSnapshot")["payload"][
            "resign_counts_as_loss"
        ]
        request = await send(restored, alice, "Resign", match_id=match, expected_version=1)
        events = drain(alice)
        assert (
            next(e for e in events if e["type"] == "MatchCancelled")["payload"]["reason"]
            == "DRAFT_RESIGNED_PENALTY"
        )
        room = restored.rooms[match]
        assert room.game is None and room.locally_saved
        assert room.final_result is not None
        assert room.final_result.winner == "BLACK" and room.final_result.reason == "RESIGNATION"
        assert (
            room.final_result.draft is not None and room.final_result.draft.status == "UNAVAILABLE"
        )
        assert not room.final_result.draft.actions
        from dataclasses import replace
        from uuid import uuid4

        from mobachess_server.result_delivery.grpc_mapper import to_submit_request

        mapped = to_submit_request(
            replace(
                room.final_result,
                white_player=str(uuid4()),
                black_player=str(uuid4()),
                balance_version="test-balance",
            )
        )
        assert mapped.result.reason == mapped.result.RESIGNATION
        await restored.handle(alice, request)
        replies = drain(alice)
        assert sum(e["type"] == "CommandResult" for e in replies) == 1
        assert restored.rooms[match].final_result is room.final_result
    again = Runtime(
        runtime.settings,
        runtime.store,
        lambda: now[0],
        draft_store=MemoryDrafts(),
        room_store=store,
    )
    await again.restore()
    assert again.rooms[match].final_result == room.final_result
    assert again.draft_leavers == {"alice"}


@pytest.mark.asyncio
async def test_opponent_departure_does_not_spend_or_reset_free_leave(tmp_path: Path) -> None:
    runtime, _, alice, bob, _ = await joined(tmp_path)
    first = runtime.player_rooms["alice"]
    await send(runtime, alice, "Resign", match_id=first, expected_version=1)
    await send(runtime, alice, "QueueJoin")
    await send(runtime, bob, "QueueJoin")
    second = runtime.player_rooms["bob"]
    await send(runtime, bob, "Resign", match_id=second, expected_version=1)
    assert runtime.rooms[second].final_result is None
    assert runtime.draft_leavers == {"alice", "bob"}


@pytest.mark.asyncio
async def test_finished_game_restores_free_leave_for_both_players(tmp_path: Path) -> None:
    from mobachess_core.core.game import Game
    from mobachess_core.replay.engine import ReplayCommand

    runtime, now, alice, bob, _ = await joined(tmp_path)
    room = runtime.rooms[runtime.player_rooms["alice"]]
    runtime.draft_leavers.update(("alice", "bob"))
    room.game = Game(seconds=600, clock=lambda: now[0])
    assert runtime._record_game(room, ReplayCommand("RESIGN", Side.WHITE)).accepted
    await runtime.tick()
    assert not runtime.draft_leavers
    assert room.locally_saved


@pytest.mark.asyncio
async def test_penalty_result_storage_failure_retries_without_publishing_loss_early(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime, _, alice, bob, _ = await joined(tmp_path)
    runtime.draft_leavers.add("alice")
    match = runtime.player_rooms["alice"]
    original = runtime.store.save

    def broken(result: Any) -> None:
        raise OSError("temporary outage")

    monkeypatch.setattr(runtime.store, "save", broken)
    await send(runtime, alice, "Resign", match_id=match, expected_version=1)
    assert not any(e["type"] == "MatchCancelled" for e in drain(alice))
    assert not runtime.rooms[match].locally_saved
    assert not runtime.storage_healthy
    monkeypatch.setattr(runtime.store, "save", original)
    await runtime.tick()
    assert runtime.rooms[match].locally_saved
    assert any(e["type"] == "MatchCancelled" for e in drain(alice))
    assert runtime.storage_healthy


@pytest.mark.asyncio
async def test_player_names_survive_checkpoint_and_are_published_per_side(tmp_path: Path) -> None:
    runtime, now, alice, bob, store = await joined(tmp_path)
    room = runtime.rooms[runtime.player_rooms["alice"]]
    room.player_names = {"alice": "Игрок А", "bob": "Игрок Б"}
    await runtime.tick()
    snapshots = [e for e in drain(alice) if e["type"] == "DraftSnapshot"]
    assert snapshots[-1]["payload"]["player_names"] == {"WHITE": "Игрок А", "BLACK": "Игрок Б"}
    restored = Runtime(
        runtime.settings,
        runtime.store,
        lambda: now[0],
        draft_store=MemoryDrafts(),
        room_store=store,
    )
    await restored.restore()
    assert restored.rooms[room.id].player_names == room.player_names
