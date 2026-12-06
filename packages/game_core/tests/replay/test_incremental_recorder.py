from dataclasses import replace
from typing import Any, cast

import pytest
from mobachess_core.core.game import Game
from mobachess_core.replay.engine import (
    ReplayCommand,
    ReplayError,
    ReplayRecorder,
    game_state_hash,
    replay,
)
from mobachess_core.state.models import GameEvent, Side


def test_incremental_recorder_hashes_match_legacy_and_replay() -> None:
    now = [0]
    game = Game(clock=lambda: now[0])
    recorder = ReplayRecorder.begin(game)
    for n in range(1, 8):
        before = game_state_hash(game.export_state())
        now[0] = n * 1000
        recorder.record(game, ReplayCommand("TICK"))
        doc: Any = recorder.export_state()
        assert doc["entries"][-1]["after_hash"] == game_state_hash(game.export_state())
        if n == 1:
            assert doc["entries"][-1]["before_hash"] == before
    assert replay(recorder.export_state()).export_state() == game.export_state()


def test_direct_same_length_history_replacement_is_detected() -> None:
    game = Game(clock=lambda: 0)
    game._events = (GameEvent(1, "MOVE", 1),)
    recorder = ReplayRecorder.begin(game)
    recorder.record(game, ReplayCommand("TICK"))
    game._events = (replace(game._events[0], kind="CHANGED"),)
    with pytest.raises(ReplayError, match="does not match"):
        recorder.record(game, ReplayCommand("TICK"))


def test_shared_export_reuses_prefix_and_default_export_is_owned() -> None:
    game = Game(clock=lambda: 0)
    recorder = ReplayRecorder.begin(game)
    recorder.record(game, ReplayCommand("END_TURN", Side.WHITE))
    first = cast(dict[str, Any], recorder.export_state(shared=True))
    assert first == recorder.export_state()
    assert cast(dict[str, Any], recorder.export_state(shared=True))["entries"] is first["entries"]
    recorder.record(game, ReplayCommand("TICK"))
    second = cast(dict[str, Any], recorder.export_state(shared=True))
    assert first["origin"] is second["origin"]
    assert first["entries"][0] is second["entries"][0]
    recorder.record(game, ReplayCommand("TICK"))
    third = cast(dict[str, Any], recorder.export_state(shared=True))
    assert third["entries"][0] is second["entries"][0]
    assert third["entries"][-1] is not second["entries"][-1]
    owned = cast(dict[str, Any], recorder.export_state())
    owned["origin"].clear()
    owned["entries"][0].clear()
    assert recorder.export_state(shared=True) == recorder.export_state()
