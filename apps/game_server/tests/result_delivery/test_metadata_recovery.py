"""Restart must not rewrite match facts using new process settings."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
from mobachess_server.app import create_app
from mobachess_server.settings import Settings
from support.ws import command, join, until


def test_original_start_clock_and_balance_survive_configuration_change(tmp_path: Path) -> None:
    original = Settings(
        local_mode=True,
        game_setup="ordinary",
        seconds=321,
        balance_version="original-release",
        result_directory=tmp_path / "results",
        draft_directory=tmp_path / "drafts",
        room_directory=tmp_path / "rooms",
    )
    first = create_app(original, clock=lambda: 0)
    with TestClient(first) as client, client.websocket_connect("/ws") as white:
        with client.websocket_connect("/ws") as black:
            match_id, _ = join(white, black)
            started_at = first.state.runtime.rooms[match_id].started_at
            assert started_at is not None
    updated = original.model_copy(update={"seconds": 999, "balance_version": "new-release"})
    second = create_app(updated, clock=lambda: 0)
    with TestClient(second) as client, client.websocket_connect("/ws") as black:
        black.send_json(command("Authenticate", {"ticket": "bob-local"}))
        until(black, "Authenticated")
        black.send_json(command("ResumeMatch", match_id=match_id))
        until(black, "CommandResult")
        snapshot = until(black, "Snapshot")
        request = command("Resign", match_id=match_id, expected_version=snapshot["state_version"])
        black.send_json(request)
        assert until(black, "CommandResult", request["request_id"])["payload"]["accepted"]
        assert until(black, "Snapshot")["payload"]["backend_confirmed"] is False
    result = json.loads((original.result_directory / f"{match_id}.json").read_text())
    assert result["started_at"] == started_at
    assert result["clock_initial_ms"] == 321000
    assert result["balance_version"] == "original-release"
