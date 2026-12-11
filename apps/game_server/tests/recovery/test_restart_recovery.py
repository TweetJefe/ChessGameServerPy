import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from mobachess_core.state.models import Side
from mobachess_server.app import create_app
from mobachess_server.match.views import ViewerContext
from mobachess_server.recovery.store import LocalRoomStateStore, RecoveryError
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.room.models import Room
from mobachess_server.room.runtime import Runtime
from support.draft import act, draft_join, latest, select_all
from support.scenarios import illusion_game
from support.settings import settings
from support.ws import authenticate, command, join, until

NS = 1_000_000_000


def test_fresh_app_restores_same_match_receipts_and_clock_anchor(tmp_path: Path) -> None:
    now = [0]
    config = settings(tmp_path)
    first = create_app(config, clock=lambda: now[0])
    with (
        TestClient(first) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        request, receipt = act(
            a, match, version, "MovePiece", {"piece_id": 9, "destination": {"row": 2, "column": 0}}
        )
        assert receipt["payload"]["accepted"]
        until(a, "Snapshot")
        until(b, "Snapshot")
        now[0] = 4 * NS
        assert test.portal is not None
        test.portal.call(first.state.runtime.tick)
        before = until(a, "Snapshot")
        assert before["payload"]["clock"]["white_ns"] == (config.seconds - 4) * NS
    now[0] = 0  # New process monotonic origin, not old process absolute timestamp.
    second = create_app(config, clock=lambda: now[0])
    with (
        TestClient(second) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        a.send_json(command("Authenticate", {"ticket": "alice-local"}))
        assert until(a, "Authenticated")["payload"]["active_match_id"] == match
        authenticate(b, "bob-local")
        a.send_json(command("ResumeMatch", match_id=match))
        assert until(a, "CommandResult")["payload"]["accepted"]
        assert until(a, "MatchStarted")["match_id"] == match
        restored = until(a, "Snapshot")
        until(b, "Snapshot")
        assert restored == before
        a.send_json(request)
        assert until(a, "CommandResult", request["request_id"]) == receipt
        assert until(a, "Snapshot") == restored
        until(b, "Snapshot")
        _, end = act(a, match, restored["state_version"], "EndTurn", {})
        assert end["payload"]["accepted"]
        assert until(a, "Snapshot")["payload"]["active_side"] == "BLACK"


@pytest.mark.parametrize("phase", ["SELECTION", "PREPARATION"])
def test_draft_and_placements_restore_without_double_reserve_charge(
    tmp_path: Path, phase: str
) -> None:
    now = [0]
    config = settings(tmp_path, "draft")
    first = create_app(config, clock=lambda: now[0])
    with (
        TestClient(first) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, av, bv = draft_join(a, b)
        if phase == "SELECTION":
            now[0] = 25 * NS
            assert test.portal is not None
            test.portal.call(first.state.runtime.tick)
            saved = latest(a, 1)
        else:
            av, bv, _, _ = select_all(a, b, match, av, bv)
            hero = av["payload"]["rosters"]["WHITE"][0]
            target = av["payload"]["placement_targets"][hero][-1]
            request, receipt = act(
                a, match, av["state_version"], "PlaceHero", {"hero_id": hero, "square": target}
            )
            assert receipt["payload"]["accepted"]
            av, bv = latest(a, receipt["state_version"]), latest(b, receipt["state_version"])
            now[0] = 5 * NS
            assert test.portal is not None
            test.portal.call(first.state.runtime.tick)
            saved = latest(a, av["state_version"])
            while saved["payload"]["clocks"]["preparation_ms"] != 55000:
                saved = latest(a, av["state_version"])
    now[0] = 0
    second = create_app(config, clock=lambda: now[0])
    with (
        TestClient(second) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        authenticate(a, "alice-local")
        # Both participants must return before any draft clock resumes.
        authenticate(b, "bob-local")
        a.send_json(command("ResumeMatch", match_id=match))
        assert until(a, "CommandResult")["payload"]["accepted"]
        restored = until(a, "DraftSnapshot")
        assert restored == saved
        if phase == "SELECTION":
            assert restored["payload"]["clocks"]["reserve_ms"]["WHITE"] == 55000
            now[0] = NS
            assert test.portal is not None
            test.portal.call(second.state.runtime.tick)
            while until(a, "DraftSnapshot")["payload"]["clocks"]["reserve_ms"]["WHITE"] != 54000:
                pass
        else:
            a.send_json(request)
            assert until(a, "CommandResult", request["request_id"]) == receipt
            until(a, "DraftSnapshot")
            now[0] = 55 * NS
            assert test.portal is not None
            test.portal.call(second.state.runtime.tick)
            until(a, "MatchStarted")
            board = until(a, "Snapshot")
            assert (
                next(p for p in board["payload"]["pieces"] if p["hero_id"] == hero)["position"]
                == target
            )


@pytest.mark.asyncio
async def test_private_aliases_and_filtered_history_survive_restart(tmp_path: Path) -> None:
    config = settings(tmp_path, "final_five_demo")
    first = Runtime(config, LocalResultStore(config.result_directory), clock=lambda: 0)
    game = illusion_game()
    room = Room(str(uuid4()), "alice", "bob", game, rules_scope="final_five_demo-v1")
    first.rooms[room.id] = room
    first.player_rooms = {"alice": room.id, "bob": room.id}
    await first._publish(room)
    assert await first._persist()
    before = {
        s: first.views.build(
            game.snapshot(),
            ViewerContext("alice" if s is Side.WHITE else "bob", s),
            room.event_history.for_side(s),
            room.identities,
        )
        for s in Side
    }
    # Persist event_views populated during projection, not only aliases themselves.
    assert await first._persist()
    second = Runtime(config, LocalResultStore(config.result_directory), clock=lambda: 900 * NS)
    await second.restore()
    restored = second.rooms[room.id]
    assert restored.game is not None
    await second._publish(restored)
    after = {
        s: second.views.build(
            restored.game.snapshot(),
            ViewerContext("alice" if s is Side.WHITE else "bob", s),
            restored.event_history.for_side(s),
            restored.identities,
        )
        for s in Side
    }
    assert before == after
    assert restored.identities.aliases == room.identities.aliases
    assert restored.event_history == room.event_history
    assert restored.game.export_state() == game.export_state()


@pytest.mark.parametrize("restart_while_broken", [False, True])
def test_failed_checkpoint_never_acknowledges_or_publishes_unsaved_move(
    tmp_path: Path, restart_while_broken: bool
) -> None:
    class SwitchStore(LocalRoomStateStore):
        broken = False

        def save(self, state: dict[str, Any]) -> None:
            if self.broken:
                raise OSError("disk unavailable")
            super().save(state)

    config = settings(tmp_path)
    first = create_app(config, clock=lambda: 0)
    store = SwitchStore(config.room_directory)
    first.state.runtime.room_store = store
    with (
        TestClient(first) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        store.broken = True
        request, receipt = act(
            a, match, version, "MovePiece", {"piece_id": 9, "destination": {"row": 2, "column": 0}}
        )
        assert receipt["payload"] == {"accepted": False, "code": "LOCAL_STORAGE_UNAVAILABLE"}
        assert first.state.runtime.rooms[match].game.snapshot().version == 2
        assert test.get("/health/ready").status_code == 503
        # A fresh load sees only the last committed version, not the pending in-memory move.
        probe = Runtime(config, LocalResultStore(config.result_directory), clock=lambda: 0)
        assert test.portal is not None
        test.portal.call(probe.restore)
        assert probe.rooms[match].game.snapshot().version == 1
        if not restart_while_broken:
            store.broken = False
            a.send_json(request)
            accepted = until(a, "CommandResult", request["request_id"])
            assert accepted["payload"]["accepted"]
            assert accepted["state_version"] == 2
            assert until(a, "Snapshot")["state_version"] == 2
            assert test.get("/health/ready").status_code == 200
    second = create_app(config, clock=lambda: 0)
    with TestClient(second) as test, test.websocket_connect("/ws") as a:
        authenticate(a, "alice-local")
        a.send_json(request)
        receipt = until(a, "CommandResult", request["request_id"])
        assert receipt["payload"]["accepted"]
        assert until(a, "Snapshot")["state_version"] == 2


def test_corrupt_checkpoint_blocks_startup_without_overwriting(tmp_path: Path) -> None:
    config = settings(tmp_path)
    store = LocalRoomStateStore(config.room_directory)
    store.save({"rooms": [], "player_rooms": {}, "lobby_receipts": {}})
    original = store.path.read_bytes()
    data = json.loads(original)
    data["state"]["rooms"] = [{"id": "corrupted"}]
    store.path.write_text(json.dumps(data), encoding="utf-8")
    corrupt = store.path.read_bytes()
    with pytest.raises(RecoveryError), TestClient(create_app(config, clock=lambda: 0)):
        pass
    assert store.path.read_bytes() == corrupt


def test_journal_sync_failure_preserves_previous_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = LocalRoomStateStore(tmp_path)
    store.save({"version": 1})

    def broken_sync(*_: Any) -> None:
        raise OSError("journal sync failed")

    monkeypatch.setattr("mobachess_server.recovery.store.os.fsync", broken_sync)
    with pytest.raises(OSError):
        store.save({"version": 2})
    assert store.load() == {"version": 1}
    assert not list(tmp_path.glob(".pending-*"))


def test_state_directory_has_only_one_server_owner(tmp_path: Path) -> None:
    first, second = LocalRoomStateStore(tmp_path), LocalRoomStateStore(tmp_path)
    first.acquire()
    try:
        with pytest.raises(RecoveryError, match="already owned"):
            second.acquire()
    finally:
        first.close()
    second.acquire()
    second.close()


def test_unacknowledged_draft_archive_tail_is_reconciled_to_checkpoint(tmp_path: Path) -> None:
    class SwitchStore(LocalRoomStateStore):
        broken = False

        def save(self, state: dict[str, Any]) -> None:
            if self.broken:
                raise OSError("disk unavailable")
            super().save(state)

    config = settings(tmp_path, "draft")
    first = create_app(config, clock=lambda: 0)
    store = SwitchStore(config.room_directory)
    first.state.runtime.room_store = store
    with (
        TestClient(first) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, av, _ = draft_join(a, b)
        store.broken = True
        _, receipt = act(a, match, av["state_version"], "DraftBan", {"hero_id": "PUDGE"})
        assert receipt["payload"]["code"] == "LOCAL_STORAGE_UNAVAILABLE"
        assert (
            len(
                json.loads((config.draft_directory / f"{match}.json").read_text(encoding="utf-8"))[
                    "actions"
                ]
            )
            == 1
        )
    second = create_app(config, clock=lambda: 0)
    with (
        TestClient(second) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        authenticate(a, "alice-local")
        authenticate(b, "bob-local")
        assert second.state.runtime.rooms[match].draft.snapshot().step == 0
        _, receipt = act(a, match, 1, "DraftBan", {"hero_id": "IZBA"})
        assert receipt["payload"]["accepted"]
        assert until(a, "DraftSnapshot")["payload"]["bans"] == ["IZBA"]


def test_pending_final_result_is_restored_and_saved_once(tmp_path: Path) -> None:
    class BrokenResults:
        def save(self, result: Any) -> None:
            raise OSError("results unavailable")

    config = settings(tmp_path)
    first = create_app(config, store=BrokenResults(), clock=lambda: 0)
    with (
        TestClient(first) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        request, receipt = act(a, match, version, "Resign", {})
        assert receipt["payload"]["accepted"]
        until(a, "StorageStatus")
        before = first.state.runtime.rooms[match].final_result
        assert before is not None
    second = create_app(config, clock=lambda: 0)
    with TestClient(second) as test, test.websocket_connect("/ws") as a:
        authenticate(a, "alice-local")
        a.send_json(command("ResumeMatch", match_id=match))
        until(a, "CommandResult")
        state = until(a, "Snapshot")
        assert state["payload"]["result_storage"] == "LOCAL_ONLY"
        assert state["payload"]["backend_confirmed"] is False
        assert second.state.runtime.rooms[match].final_result == before
        a.send_json(request)
        assert until(a, "CommandResult", request["request_id"]) == receipt
        result = json.loads((config.result_directory / f"{match}.json").read_text(encoding="utf-8"))
        assert result["finished_at"] == before.finished_at
