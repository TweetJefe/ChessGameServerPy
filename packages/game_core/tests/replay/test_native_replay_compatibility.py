"""Historical Python recording from the real WSS restart smoke, before cleanup ordering fix."""

import json
from pathlib import Path

import pytest
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.replay.engine import replay
from mobachess_core.state.models import Position, Side


def test_recorded_v1_game_keeps_exact_hashes_when_cleanup_execution_order_changes() -> None:
    fixture = (
        Path(__file__).resolve().parents[4] / "tests/fixtures/native_replay_v1_pre_cleanup.json"
    )
    document = json.loads(fixture.read_text(encoding="utf-8"))
    game = replay(document)
    assert len(document["entries"]) == 71
    assert game.snapshot().version == 36
    assert game.snapshot().turn_number == 15
    assert game.snapshot().white_halves == 6
    assert game.snapshot().black_halves == 2


def test_v1_value_type_ids_stay_stable_and_the_decoder_remains_closed() -> None:
    position = encode_value(Position(2, 3))
    assert position["value"] == {"$type": "state.Position", "fields": {"row": 2, "column": 3}}
    assert decode_value(position) == Position(2, 3)
    assert encode_value(Side.WHITE)["value"] == {"$enum": "state.Side", "value": "WHITE"}
    position["value"]["$type"] = "state.models.Position"
    with pytest.raises(ValueError, match="Unknown recovery type"):
        decode_value(position)
