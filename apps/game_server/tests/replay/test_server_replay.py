import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mobachess_core.replay.engine import replay
from mobachess_server.app import create_app
from mobachess_server.recovery.store import LocalRoomStateStore, RecoveryError
from support.draft import act, draft_join, select_all
from support.settings import settings
from support.ws import authenticate, command, join, until

NS = 1_000_000_000


def journal(runtime: Any, match: str) -> dict[str, Any]:
    recorder = runtime.rooms[match].replay
    assert recorder is not None
    return recorder.export_state()


def test_recording_is_durable_and_continues_across_new_monotonic_origin(tmp_path: Path) -> None:
    now = [0]
    config = settings(tmp_path)
    first = create_app(config, clock=lambda: now[0])
    with (
        TestClient(first) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        now[0] = 2 * NS
        request, receipt = act(
            a, match, version, "MovePiece", {"piece_id": 9, "destination": {"row": 2, "column": 0}}
        )
        assert receipt["payload"]["accepted"]
        state = until(a, "Snapshot")
        until(b, "Snapshot")
        assert '"clock_reads"' not in json.dumps(state)
        doc = journal(first.state.runtime, match)
        assert sum(e["command"]["kind"] == "MOVE" for e in doc["entries"]) == 1
        # A success receipt is observable only after the journal is in the authoritative file.
        saved = LocalRoomStateStore(config.room_directory).load()
        assert saved is not None
        assert saved["rooms"][0]["replay"] == doc
        a.send_json(request)
        assert until(a, "CommandResult", request["request_id"]) == receipt
        until(a, "Snapshot")
        until(b, "Snapshot")
        assert (
            sum(
                e["command"]["kind"] == "MOVE"
                for e in journal(first.state.runtime, match)["entries"]
            )
            == 1
        )
        assert (
            replay(journal(first.state.runtime, match)).export_state()
            == first.state.runtime.rooms[match].game.export_state()
        )
    now[0] = 0
    second = create_app(config, clock=lambda: now[0])
    with TestClient(second) as test, test.websocket_connect("/ws") as a:
        authenticate(a, "alice-local")
        now[0] = NS
        a.send_json(command("ResumeMatch", match_id=match))
        until(a, "CommandResult")
        restored = until(a, "Snapshot")
        _, ended = act(a, match, restored["state_version"], "EndTurn", {})
        assert ended["payload"]["accepted"]
        state = until(a, "Snapshot")
        assert state["payload"]["clock"]["white_ns"] == (config.seconds - 3) * NS
        doc = journal(second.state.runtime, match)
        assert doc["origin_kind"] == "NEW_MATCH"
        assert replay(doc).export_state() == second.state.runtime.rooms[match].game.export_state()
        origin = replay(doc, through=0)
        assert origin.snapshot().version == 1
        assert origin.snapshot().clock.white_ns == config.seconds * NS


def test_denied_commands_timeout_and_ticks_are_replayable(tmp_path: Path) -> None:
    now = [0]
    config = settings(tmp_path)
    app = create_app(config, clock=lambda: now[0])
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        _, denied = act(
            b, match, version, "MovePiece", {"piece_id": 17, "destination": {"row": 5, "column": 0}}
        )
        assert not denied["payload"]["accepted"]
        until(a, "Snapshot")
        until(b, "Snapshot")
        doc = journal(app.state.runtime, match)
        assert any(not e["accepted"] and e["code"] == "WRONG_PLAYER" for e in doc["entries"])
        before = len(doc["entries"])
        assert test.portal is not None
        for i in range(1, 21):
            now[0] = i * NS
            test.portal.call(app.state.runtime.tick)
        assert len(journal(app.state.runtime, match)["entries"]) <= before + 1
        now[0] = (config.seconds + 1) * NS
        test.portal.call(app.state.runtime.tick)
        doc = journal(app.state.runtime, match)
        result = replay(doc)
        assert result.snapshot().outcome.finished
        assert result.snapshot().outcome.reason == "TIMEOUT"
        assert result.export_state() == app.state.runtime.rooms[match].game.export_state()


def test_draft_transition_starts_game_replay_at_real_initial_board(tmp_path: Path) -> None:
    now = [0]
    config = settings(tmp_path, "draft")
    app = create_app(config, clock=lambda: now[0])
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, av, bv = draft_join(a, b)
        assert app.state.runtime.rooms[match].replay is None
        av, bv, _, _ = select_all(a, b, match, av, bv)
        now[0] = 60 * NS
        assert test.portal is not None
        test.portal.call(app.state.runtime.tick)
        until(a, "MatchStarted")
        state = until(a, "Snapshot")
        doc = journal(app.state.runtime, match)
        assert doc["origin_kind"] == "DRAFT_COMPLETED"
        origin = replay(doc, through=0)
        assert origin.snapshot().version == 1
        assert sum(p.hero_id is not None for p in origin.snapshot().pieces) == 10
        assert origin.export_state() == app.state.runtime.rooms[match].game.export_state()
        assert state["state_version"] == 1


def test_older_checkpoint_starts_new_replay_without_inventing_past_commands(tmp_path: Path) -> None:
    config = settings(tmp_path)
    app = create_app(config, clock=lambda: 0)
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        _, receipt = act(
            a, match, version, "MovePiece", {"piece_id": 9, "destination": {"row": 2, "column": 0}}
        )
        assert receipt["payload"]["accepted"]
        until(a, "Snapshot")
    store = LocalRoomStateStore(config.room_directory)
    old = store.load()
    assert old is not None
    for room in old["rooms"]:
        room.pop("replay")
    store.save(old)
    resumed = create_app(config, clock=lambda: 0)
    with TestClient(resumed) as test, test.websocket_connect("/ws") as a:
        authenticate(a, "alice-local")
        room = resumed.state.runtime.rooms[match]
        doc = journal(resumed.state.runtime, match)
        assert doc["origin_kind"] == "RECOVERED_CHECKPOINT"
        assert doc["entries"] == []
        assert replay(doc).export_state() == room.game.export_state()
        assert replay(doc).snapshot().version == 2
        _, receipt = act(a, match, 2, "EndTurn", {})
        assert receipt["payload"]["accepted"]
        until(a, "Snapshot")
        assert (
            replay(journal(resumed.state.runtime, match)).export_state() == room.game.export_state()
        )


def test_replay_final_state_mismatch_blocks_recovery(tmp_path: Path) -> None:
    config = settings(tmp_path)
    app = create_app(config, clock=lambda: 0)
    with (
        TestClient(app) as test,
        test.websocket_connect("/ws") as a,
        test.websocket_connect("/ws") as b,
    ):
        match, version = join(a, b)
        _, receipt = act(
            a, match, version, "MovePiece", {"piece_id": 9, "destination": {"row": 2, "column": 0}}
        )
        assert receipt["payload"]["accepted"]
        until(a, "Snapshot")
    store = LocalRoomStateStore(config.room_directory)
    saved = store.load()
    assert saved is not None
    malformed = deepcopy(saved)
    malformed["rooms"][0]["replay"]["entries"][-1]["after_hash"] = "0" * 64
    store.save(malformed)
    with pytest.raises(RecoveryError), TestClient(create_app(config, clock=lambda: 0)):
        pass
