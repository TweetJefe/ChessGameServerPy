"""Независимые subprocess-проверки публичного offline replay CLI."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from mobachess_core.core.game import Game
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder
from mobachess_core.state.models import Position, Side
from mobachess_server.recovery.store import LocalRoomStateStore

ROOT = Path(__file__).resolve().parents[4]
CLI = ROOT / "tools/replay/replay_match.py"
Recording = tuple[Path, str, dict[str, Any], dict[str, Any]]


def invoke(*arguments: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *(str(a) for a in arguments)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )


@pytest.fixture
def recording(tmp_path: Path) -> Recording:
    game = Game(clock=lambda: 0)
    recorder = ReplayRecorder.begin(game)
    assert recorder.record(game, ReplayCommand("MOVE", Side.WHITE, 9, Position(2, 0))).accepted
    assert recorder.record(game, ReplayCommand("END_TURN", Side.WHITE)).accepted
    match = str(uuid4())
    directory = tmp_path / "rooms"
    document, state = recorder.export_state(), encode_value(game.export_state())
    LocalRoomStateStore(directory).save(
        {"rooms": [{"id": match, "game": state, "replay": document}]}
    )
    return directory, match, document, state


def test_export_verify_seek_and_source_remains_byte_identical(
    recording: Recording, tmp_path: Path
) -> None:
    directory, match, document, state = recording
    source = directory / "runtime.json"
    before = source.read_bytes()
    export, snapshot = tmp_path / "export.json", tmp_path / "state.json"
    result = invoke(
        "--room-directory",
        directory,
        "--match-id",
        match,
        "--export",
        export,
        "--snapshot",
        snapshot,
    )
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["verified_steps"] == summary["recorded_steps"] == 2
    assert summary["state_version"] == 3 and summary["turn_number"] == 2
    assert json.loads(export.read_text()) == document
    assert json.loads(snapshot.read_text()) == state
    for cursor, version, turn in ((0, 1, 1), (1, 2, 1), (2, 3, 2)):
        checked = invoke("--replay-file", export, "--through", cursor, "--snapshot", snapshot)
        assert checked.returncode == 0, checked.stderr
        seek = json.loads(checked.stdout)
        assert (seek["verified_steps"], seek["state_version"], seek["turn_number"]) == (
            cursor,
            version,
            turn,
        )
    assert source.read_bytes() == before


def test_tampered_command_rejected_without_partial_outputs(
    recording: Recording, tmp_path: Path
) -> None:
    _, _, document, _ = recording
    document["entries"][0]["command"]["target"]["row"] = 3
    replay_file, output, export = (
        tmp_path / "bad.json",
        tmp_path / "partial.json",
        tmp_path / "partial-export.json",
    )
    replay_file.write_text(json.dumps(document))
    result = invoke("--replay-file", replay_file, "--snapshot", output, "--export", export)
    assert result.returncode != 0 and "Replay" in result.stderr
    assert not output.exists() and not export.exists()


@pytest.mark.parametrize("collision", ["source", "outputs", "journal"])
def test_cli_rejects_output_collisions_without_changing_source(
    recording: Recording, tmp_path: Path, collision: str
) -> None:
    directory, match, _, _ = recording
    source = directory / "runtime.json"
    before = source.read_bytes()
    destination = (
        source
        if collision == "source"
        else directory / "runtime.wal"
        if collision == "journal"
        else tmp_path / "same.json"
    )
    exported = tmp_path / "export.json" if collision != "outputs" else destination
    result = invoke(
        "--room-directory",
        directory,
        "--match-id",
        match,
        "--snapshot",
        destination,
        "--export",
        exported,
    )
    assert result.returncode != 0
    assert source.read_bytes() == before
    if collision == "outputs":
        assert not destination.exists()


def test_seek_past_recorded_range_does_not_create_snapshot(
    recording: Recording, tmp_path: Path
) -> None:
    directory, match, _, _ = recording
    output = tmp_path / "out-of-range.json"
    result = invoke(
        "--room-directory", directory, "--match-id", match, "--through", 3, "--snapshot", output
    )
    assert result.returncode != 0 and not output.exists()


def test_cli_uses_latest_wal_game_and_replay_without_changing_sources(
    recording: Recording, tmp_path: Path
) -> None:
    directory, match, document, encoded = recording
    game = Game.restore_state(decode_value(encoded), clock=lambda: 0)
    recorder = ReplayRecorder.restore_state(document, game)
    assert recorder.record(game, ReplayCommand("MOVE", Side.BLACK, 17, Position(5, 0))).accepted
    store = LocalRoomStateStore(directory)
    state = store.load()
    state["rooms"][0]["game"] = encode_value(game.export_state())
    state["rooms"][0]["replay"] = recorder.export_state()
    store.save(state)
    base_before, wal_before = store.path.read_bytes(), store.wal_path.read_bytes()
    output = tmp_path / "latest-state.json"
    result = invoke("--room-directory", directory, "--match-id", match, "--snapshot", output)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["verified_steps"] == 3
    assert json.loads(output.read_text()) == encode_value(game.export_state())
    assert store.path.read_bytes() == base_before
    assert store.wal_path.read_bytes() == wal_before
