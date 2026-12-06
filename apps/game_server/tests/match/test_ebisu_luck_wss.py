"""Повтор команды и reconnect не разыгрывают ульту заново."""

import json

import pytest
from fastapi.testclient import TestClient
from mobachess_core.hero.ebisu.luck import EBISU_LUCK, EbisuLuckState
from mobachess_server.app import create_app
from mobachess_server.room import runtime
from mobachess_server.settings import Settings
from support.ws import authenticate, command, join, until


@pytest.mark.parametrize(("seed", "winner"), [(15, "WITHERED_BRANCH"), (4, "")])
def test_luck_has_one_server_outcome_across_duplicate_and_resume(
    tmp_path, monkeypatch, seed, winner
):
    original = runtime.create_game

    def create(settings, clock):
        game = original(settings, clock)
        game._mechanics = game._mechanics.with_state(EBISU_LUCK, EbisuLuckState(seed))
        return game

    monkeypatch.setattr(runtime, "create_game", create)
    app = create_app(
        Settings(local_mode=True, game_setup="ebisu_demo", result_directory=tmp_path),
        clock=lambda: 0,
    )
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as white,
        client.websocket_connect("/ws") as black,
    ):
        match_id, version = join(white, black)
        request = command(
            "CastAbility",
            {"piece_id": 2, "ability_id": "EBISU_LUCK"},
            match_id=match_id,
            expected_version=version,
        )
        white.send_json(request)
        receipt = until(white, "CommandResult", request["request_id"])
        assert receipt["payload"]["accepted"]
        first = until(white, "Snapshot")
        opponent = until(black, "Snapshot")
        effect = next(e for e in first["payload"]["events"] if e.get("effect_type") == "ebisu.luck")
        assert effect["effect_attributes"]["item"] == winner
        assert opponent["payload"]["events"] == first["payload"]["events"]
        assert "ebisuLuck" not in json.dumps(first) and "random_state" not in json.dumps(first)
        white.send_json(request)
        assert until(white, "CommandResult", request["request_id"]) == receipt
        assert until(white, "Snapshot") == first
        until(black, "Snapshot")
        with client.websocket_connect("/ws") as replacement:
            authenticate(replacement, "alice-local")
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            assert until(replacement, "CommandResult")["payload"]["accepted"]
            resumed = until(replacement, "Snapshot")
            assert resumed["state_version"] == first["state_version"]
            assert resumed["payload"]["pieces"] == first["payload"]["pieces"]
            assert resumed["payload"]["items"] == first["payload"]["items"]
            assert resumed["payload"]["events"] == first["payload"]["events"]
            until(black, "Snapshot")
