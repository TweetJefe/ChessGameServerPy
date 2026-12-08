from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mobachess_server.app import create_app
from mobachess_server.settings import Settings
from support.ws import authenticate, command, join, public_board, until


@pytest.fixture
def three_clients(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        local_mode=True, game_setup="three_heroes_demo", tick_seconds=1, result_directory=tmp_path
    )
    with TestClient(create_app(settings, clock=lambda: 0)) as client:
        yield client


def test_three_hero_commands_finances_passive_and_resume(three_clients: TestClient) -> None:
    with (
        three_clients.websocket_connect("/ws") as white,
        three_clients.websocket_connect("/ws") as black,
    ):
        match_id, version = join(white, black)

        def verify_pair(first: dict[str, Any], other: Any) -> None:
            second = until(other, "Snapshot")
            while second["state_version"] < first["state_version"]:
                second = until(other, "Snapshot")
            assert second["state_version"] == first["state_version"]
            assert public_board(first) == public_board(second)
            assert first["payload"]["economy"] == second["payload"]["economy"]
            assert first["payload"]["events"] == second["payload"]["events"]

        def act(
            player: Any, other: Any, kind: str, payload: dict[str, Any] | None = None
        ) -> dict[str, Any]:
            nonlocal version
            request = command(kind, payload, match_id=match_id, expected_version=version)
            player.send_json(request)
            receipt = until(player, "CommandResult", request["request_id"])
            assert receipt["payload"]["accepted"], receipt
            state = until(player, "Snapshot")
            assert state["state_version"] == version + 1
            version = state["state_version"]
            verify_pair(state, other)
            if kind == "CastAbility":
                player.send_json(request)
                assert until(player, "CommandResult", request["request_id"]) == receipt
                repeated = until(player, "Snapshot")
                assert repeated["state_version"] == version
                assert repeated["payload"]["events"] == state["payload"]["events"]
                assert repeated["payload"]["economy"] == state["payload"]["economy"]
                verify_pair(repeated, other)
            return state

        def targets(
            player: Any, other: Any, piece: int, ability: str, expected: dict[str, int]
        ) -> None:
            request = command(
                "GetAbilityTargets", {"piece_id": piece, "ability_id": ability}, match_id=match_id
            )
            player.send_json(request)
            response = until(player, "AbilityTargets", request["request_id"])
            assert expected in response["payload"]["targets"]
            assert response["state_version"] == version
            verify_pair(until(player, "Snapshot"), other)

        def move(player: Any, other: Any, piece: int, row: int, column: int) -> dict[str, Any]:
            return act(
                player,
                other,
                "MovePiece",
                {
                    "piece_id": piece,
                    "destination": {"row": row, "column": column},
                },
            )

        targets(white, black, 3, "LASER", {"row": 2, "column": 5})
        laser = act(
            white,
            black,
            "CastAbility",
            {
                "piece_id": 3,
                "ability_id": "LASER",
                "target": {"row": 2, "column": 5},
            },
        )
        assert next(p for p in laser["payload"]["pieces"] if p["id"] == 7)["blind_turns"] == 1
        move(white, black, 6, 2, 6)
        act(white, black, "EndTurn")
        targets(black, white, 5, "SPEAR", {"row": 1, "column": 1})
        spear = act(
            black,
            white,
            "CastAbility",
            {
                "piece_id": 5,
                "ability_id": "SPEAR",
                "target": {"row": 1, "column": 1},
            },
        )
        assert next(p for p in spear["payload"]["pieces"] if p["id"] == 3)["position"] == {
            "row": 1,
            "column": 1,
        }
        move(black, white, 5, 6, 6)
        act(black, white, "EndTurn")
        targets(white, black, 3, "TELEPORT", {"row": 4, "column": 2})
        teleport = act(
            white,
            black,
            "CastAbility",
            {
                "piece_id": 3,
                "ability_id": "TELEPORT",
                "target": {"row": 4, "column": 2},
            },
        )
        lumi = next(p for p in teleport["payload"]["pieces"] if p["id"] == 3)
        assert lumi["ultimate_charge"] == 0 and lumi["cooldown"] == 2
        move(white, black, 3, 5, 1)
        act(white, black, "EndTurn")
        marked = act(
            black,
            white,
            "CastAbility",
            {
                "piece_id": 4,
                "ability_id": "BOUNTY",
                "target": {"row": 2, "column": 6},
            },
        )
        assert marked["payload"]["economy"]["marks"] == [
            {"source_id": 4, "target_id": 6, "expires_after_turn": 8},
        ]
        move(black, white, 4, 5, 4)
        act(black, white, "EndTurn")
        move(white, black, 1, 2, 0)
        act(white, black, "EndTurn")
        stolen = act(black, white, "CastAbility", {"piece_id": 4, "ability_id": "STEAL"})
        assert stolen["payload"]["economy"]["white_halves"] == 0
        assert stolen["payload"]["economy"]["black_halves"] == 6
        move(black, white, 4, 4, 4)
        act(black, white, "EndTurn")
        revenge = move(white, black, 6, 6, 6)
        assert {p["id"] for p in revenge["payload"]["pieces"]} == {1, 2, 3, 4, 7}
        revenge_event = next(
            e for e in revenge["payload"]["events"] if e["effect_type"] == "legacy.ares_revenge"
        )
        assert revenge_event["canonical_kind"] == "MECHANIC_EFFECT"
        assert revenge_event["effect_attributes"] == {
            "source": "5",
            "target": "6",
            "from": "g7",
            "to": "g7",
        }
        act(white, black, "EndTurn")
        move(black, white, 2, 7, 7)
        final = act(black, white, "EndTurn")
        assert final["payload"]["turn_number"] == 9
        assert final["payload"]["economy"]["white_halves"] == 6
        assert final["payload"]["economy"]["black_halves"] == 23
        assert final["payload"]["economy"]["marks"] == []
        history = final["payload"]["economy"]["history"]
        assert [(entry["kind"], entry["total_halves"]) for entry in history] == [
            ("CAPTURE", 2),
            ("INCOME", 4),
            ("STEAL", 6),
            ("INCOME", 4),
            ("CAPTURE", 6),
            ("CAPTURE", 13),
        ]
        white.send_json(command("ResumeMatch", match_id=match_id))
        until(white, "CommandResult")
        expected_white = until(white, "Snapshot")
        until(black, "Snapshot")
        with three_clients.websocket_connect("/ws") as replacement:
            authenticate(replacement, "alice-local")
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            until(replacement, "CommandResult")
            resumed = until(replacement, "Snapshot")
            assert resumed == expected_white


def test_untargeted_cast_requires_opponent_gold_and_preserves_charge(
    three_clients: TestClient,
) -> None:
    with (
        three_clients.websocket_connect("/ws") as white,
        three_clients.websocket_connect("/ws") as black,
    ):
        match_id, version = join(white, black)
        white.send_json(
            command(
                "MovePiece",
                {"piece_id": 1, "destination": {"row": 2, "column": 0}},
                match_id=match_id,
                expected_version=version,
            )
        )
        until(white, "CommandResult")
        moved = until(white, "Snapshot")
        until(black, "Snapshot")
        white.send_json(
            command("EndTurn", match_id=match_id, expected_version=moved["state_version"])
        )
        until(white, "CommandResult")
        until(white, "Snapshot")
        before = until(black, "Snapshot")
        black.send_json(
            command(
                "CastAbility",
                {"piece_id": 4, "ability_id": "STEAL", "target": None},
                match_id=match_id,
                expected_version=before["state_version"],
            )
        )
        assert until(black, "CommandResult")["payload"]["code"] == "NO_GOLD_TO_STEAL"
        after = until(black, "Snapshot")
        assert after == before


@pytest.mark.parametrize("extra", [{}, {"target": None}])
def test_square_ability_requires_target_without_mutation(
    three_clients: TestClient,
    extra: dict[str, Any],
) -> None:
    with (
        three_clients.websocket_connect("/ws") as white,
        three_clients.websocket_connect("/ws") as black,
    ):
        match_id, version = join(white, black)
        white.send_json(command("ResumeMatch", match_id=match_id))
        until(white, "CommandResult")
        before = until(white, "Snapshot")
        until(black, "Snapshot")
        white.send_json(
            command(
                "CastAbility",
                {"piece_id": 3, "ability_id": "LASER", **extra},
                match_id=match_id,
                expected_version=version,
            )
        )
        assert until(white, "CommandResult")["payload"]["code"] == "OUT_OF_BOUNDS"
        assert until(white, "Snapshot") == before
