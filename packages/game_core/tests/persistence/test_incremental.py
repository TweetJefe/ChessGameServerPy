import gc
import hashlib
import json
from dataclasses import replace
from types import MappingProxyType
from typing import Any

import pytest
from mobachess_core.core.game import Game
from mobachess_core.persistence import codec
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.state.models import GameEvent, Position, Side


def canonical(value: object) -> bytes:
    return json.dumps(
        codec.encode_value(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


@pytest.mark.parametrize(
    "value",
    [
        None,
        True,
        17,
        "кириллица\n",
        Side.WHITE,
        Position(2, 4),
        (Side.BLACK, "BLACK"),
        frozenset((Position(1, 2), Position(2, 1))),
        {"x": [1, (2,)]},
        Game(clock=lambda: 0).export_state(),
    ],
)
def test_exact_legacy_tree_bytes_and_digest(value: object) -> None:
    encoder = StateEncoder()
    expected = canonical(value)
    for _ in range(2):
        assert encoder.encode(value) == codec.encode_value(value)
        assert encoder.canonical(value) == expected
        assert encoder.digest(value) == hashlib.sha256(expected).hexdigest()


def test_history_subtrees_and_canonical_bytes_are_reused() -> None:
    encoder = StateEncoder()
    events = tuple(GameEvent(n, "MOVE", 1) for n in range(1500))
    first = encoder.encode(events)
    encoder.canonical(events)
    entry = encoder._values[id(events)]
    before_bytes = entry.canonical
    second = encoder.encode(events)
    assert first["value"] is second["value"]
    assert encoder._values[id(events)].canonical is before_bytes
    extended = encoder.encode(events + (GameEvent(1501, "MOVE", 1),))
    assert extended["value"]["$tuple"][0] is first["value"]["$tuple"][0]
    changed = (replace(events[0], kind="CHANGED"),) + events[1:]
    assert encoder.canonical(changed) == canonical(changed)
    assert encoder.canonical(changed) != canonical(events)


def test_mutable_values_inside_frozen_dataclass_and_proxy_are_rechecked() -> None:
    encoder = StateEncoder()
    mutable: dict[str, Any] = {"x": [1]}
    state = replace(Game(clock=lambda: 0).export_state(), repetitions=(((mutable,), 1),))
    first = encoder.canonical(state)
    mutable["x"].append(2)
    assert encoder.canonical(state) == canonical(state)
    assert encoder.canonical(state) != first
    proxy = MappingProxyType(mutable)
    encoder.canonical((proxy,))
    mutable["y"] = 3
    assert encoder.canonical((proxy,)) == canonical((proxy,))


def test_obsolete_snapshot_and_tuple_versions_are_not_retained() -> None:
    encoder = StateEncoder()
    state = Game(clock=lambda: 0).export_state()
    for n in range(100):
        state = replace(state, snapshot=replace(state.snapshot, version=n + 1))
        encoder.encode(state)
    gc.collect()
    snapshots = [
        entry for entry in encoder._values.values() if type(entry.source) is type(state.snapshot)
    ]
    assert len(snapshots) == 1
    assert snapshots[0].source is state.snapshot


def test_cached_subtrees_still_count_against_complexity_budget(monkeypatch: Any) -> None:
    encoder = StateEncoder()
    value = ((1, 2), (3, 4))
    encoder.encode(value)
    monkeypatch.setattr(codec, "MAX_NODES", 7)
    assert encoder.encode(value) == codec.encode_value(value)
    with pytest.raises(ValueError, match="complexity"):
        encoder.encode((value, value))
    monkeypatch.setattr(codec, "MAX_DEPTH", 1)
    with pytest.raises(ValueError, match="complexity"):
        encoder.encode(value)


@pytest.mark.parametrize("value", [1.5, 1 << 64, {1, 2}, object(), Position(True, 0)])
def test_rejects_the_same_invalid_values_as_legacy(value: object) -> None:
    for encode in (StateEncoder().encode, codec.encode_value):
        with pytest.raises(ValueError):
            encode(value)
