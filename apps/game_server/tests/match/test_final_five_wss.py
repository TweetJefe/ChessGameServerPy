from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mobachess_server.app import create_app
from mobachess_server.settings import Settings
from support.ws import authenticate, command, join, until


@pytest.fixture
def five_clients(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        local_mode=True,
        game_setup="final_five_demo",
        tick_seconds=1,
        result_directory=tmp_path,
        max_messages_per_second=100,
    )
    with TestClient(create_app(settings, clock=lambda: 0)) as client:
        yield client


@pytest.mark.parametrize("resume_ticket", ["alice-local", "bob-local"])
def test_five_native_borrowed_composite_revival_skip_and_privacy(
    five_clients: TestClient, resume_ticket: str
) -> None:
    with (
        five_clients.websocket_connect("/ws") as white,
        five_clients.websocket_connect("/ws") as black,
    ):
        match_id, version = join(white, black)
        views: dict[str, dict[str, Any]] = {}

        def verify(first: dict[str, Any], other: Any) -> None:
            second = until(other, "Snapshot")
            while second["state_version"] < first["state_version"]:
                second = until(other, "Snapshot")
            assert first["state_version"] == second["state_version"]
            for value in (first, second):
                views[value["payload"]["viewer_side"]] = value
                assert len({p["id"] for p in value["payload"]["pieces"]}) == len(
                    value["payload"]["pieces"]
                )
                assert all(
                    e["effect_type"] != "positionHistory.frame" for e in value["payload"]["events"]
                )
                assert all(
                    "random" not in e["effect_attributes"] and "seed" not in e["effect_attributes"]
                    for e in value["payload"]["events"]
                )

            def geometry(state: dict[str, Any]) -> list[tuple[Any, ...]]:
                return sorted(
                    (
                        p["position"]["row"],
                        p["position"]["column"],
                        p["side"],
                        p["body"],
                        p["potted"],
                        p["boxed"],
                    )
                    for p in state["payload"]["pieces"]
                )

            assert geometry(first) == geometry(second)
            for key in ("active_side", "turn_number", "outcome", "clock"):
                assert first["payload"][key] == second["payload"][key]
            for key in ("white_halves", "black_halves"):
                assert first["payload"]["economy"][key] == second["payload"]["economy"][key]

        def act(
            player: Any, other: Any, kind: str, payload: dict[str, Any] | None = None
        ) -> dict[str, Any]:
            nonlocal version
            request = command(kind, payload, match_id=match_id, expected_version=version)
            player.send_json(request)
            receipt = until(player, "CommandResult", request["request_id"])
            assert receipt["payload"]["accepted"], receipt
            result = until(player, "Snapshot")
            assert result["state_version"] == version + 1
            version = result["state_version"]
            verify(result, other)
            if kind == "CastAbility":
                player.send_json(request)
                assert until(player, "CommandResult", request["request_id"]) == receipt
                repeated = until(player, "Snapshot")
                assert repeated == result
                verify(repeated, other)
            return result

        def cast(
            player: Any,
            other: Any,
            actor: int,
            ability: str,
            target: tuple[int, int] | None = None,
            destination: tuple[int, int] | None = None,
            borrowed: bool = False,
        ) -> dict[str, Any]:
            payload: dict[str, Any] = {
                "piece_id": actor,
                "ability_id": ability,
                "borrowed": borrowed,
            }
            if target is not None:
                target_square = dict(zip(("row", "column"), target, strict=True))
                payload["target"] = target_square
                for selected in [None, target_square] if destination is not None else [None]:
                    query_payload = {"piece_id": actor, "ability_id": ability, "borrowed": borrowed}
                    if selected is not None:
                        query_payload["target"] = selected
                    query = command("GetAbilityTargets", query_payload, match_id=match_id)
                    player.send_json(query)
                    response = until(player, "AbilityTargets", query["request_id"])
                    assert response["payload"]["borrowed"] == borrowed
                    assert response["state_version"] == version
                    if selected is None:
                        assert target_square in response["payload"]["targets"], response
                    else:
                        assert (
                            dict(zip(("row", "column"), destination, strict=True))
                            in response["payload"]["destinations"]
                        ), response
                    verify(until(player, "Snapshot"), other)
            if destination is not None:
                payload["destination"] = dict(zip(("row", "column"), destination, strict=True))
            return act(player, other, "CastAbility", payload)

        def move(player: Any, other: Any, actor: int, row: int, column: int) -> dict[str, Any]:
            return act(
                player,
                other,
                "MovePiece",
                {"piece_id": actor, "destination": {"row": row, "column": column}},
            )

        def piece(state: dict[str, Any], actor: int) -> dict[str, Any]:
            return next(p for p in state["payload"]["pieces"] if p["id"] == actor)

        displaced = cast(white, black, 3, "DISPLACE", (1, 3), (2, 3))
        assert piece(displaced, 4)["position"] == {"row": 2, "column": 3}
        move(white, black, 1, 1, 0)
        act(white, black, "EndTurn")
        cast(black, white, 7, "sunwukong.shapeshift")
        move(black, white, 2, 7, 6)
        act(black, white, "EndTurn")
        copied = cast(white, black, 3, "COPY_SPELL", (5, 6))
        assert (
            copied["payload"]["final"]["borrowed_slots"][0]["ability_id"] == "sunwukong.shapeshift"
        )
        assert not copied["payload"]["final"]["borrowed_slots"][0]["ready"]
        assert views["BLACK"]["payload"]["final"]["borrowed_slots"] == []
        move(white, black, 4, 3, 3)
        act(white, black, "EndTurn")
        boxed = cast(black, white, 6, "BOX", (6, 5))
        assert piece(boxed, 8)["boxed"]
        move(black, white, 2, 6, 7)
        act(black, white, "EndTurn")
        used = cast(white, black, 3, "sunwukong.shapeshift", borrowed=True)
        assert used["payload"]["final"]["borrowed_slots"] == []
        assert any(
            e["borrowed"] and e["ability_id"] == "sunwukong.shapeshift"
            for e in used["payload"]["events"]
        )
        move(white, black, 1, 0, 0)
        act(white, black, "EndTurn")
        split = cast(black, white, 6, "ILLUSION", (7, 6), (3, 6))
        assert split["payload"]["active_side"] == "WHITE" and split["payload"]["turn_number"] == 7
        assert piece(split, 10)["hero_id"] == "ILLUSION"
        assert not piece(split, 8)["boxed"]
        enemy = views["WHITE"]["payload"]
        assert not {6, 10} & {p["id"] for p in enemy["pieces"]}
        assert enemy["final"]["illusions"] == []
        group = [p for p in enemy["pieces"] if p["hero_id"] == "CLOWNGANGER"]
        assert len(group) == 2 and all(p["id"] >= 1_000_000_000 for p in group)
        assert all(not p["is_illusion"] for p in group)
        assert all(e["ability_id"] != "ILLUSION" for e in enemy["events"])
        rewound = cast(white, black, 4, "strix.rewind", (3, 3))
        assert piece(rewound, 4)["position"] == {"row": 2, "column": 3}
        move(white, black, 5, 3, 6)
        act(white, black, "EndTurn")
        cloned = cast(black, white, 7, "sunwukong.clone", (6, 5))
        assert piece(cloned, 8)["hero_id"] == "SUN_WUKONG"
        move(black, white, 2, 7, 6)
        act(black, white, "EndTurn")
        move(white, black, 1, 1, 0)
        reborn = cast(white, black, 5, "shiva.rebirth")
        births = reborn["payload"]["final"]["births"]
        assert {b["piece_id"] for b in births} == {11, 12}
        assert piece(reborn, 11)["side"] == "WHITE" and piece(reborn, 12)["side"] == "BLACK"
        act(white, black, "EndTurn")
        move(black, white, 2, 7, 5)
        act(black, white, "EndTurn")
        dispelled = cast(white, black, 5, "shiva.lotus", (3, 6))
        assert dispelled["payload"]["final"]["lotuses"] == []
        assert any(e["effect_type"] == "shiva.dispelled" for e in dispelled["payload"]["events"])
        move(white, black, 5, 3, 7)
        act(white, black, "EndTurn")
        move(black, white, 2, 7, 6)
        act(black, white, "EndTurn")
        cast(white, black, 4, "strix.timeSkip")
        move(white, black, 5, 3, 6)
        final = act(white, black, "EndTurn")
        assert version == 36 and final["payload"]["turn_number"] == 15
        assert final["payload"]["active_side"] == "WHITE"
        assert not final["payload"]["move_used"] and not final["payload"]["ability_used"]
        assert final["payload"]["final"]["pending_skip"] is None
        assert len(final["payload"]["pieces"]) == 9
        assert final["payload"]["economy"]["white_halves"] == 11
        assert final["payload"]["economy"]["black_halves"] == 5
        assert any(e["effect_type"] == "turnFlow.skipped" for e in final["payload"]["events"])
        native = {
            e["ability_id"]
            for view in views.values()
            for e in view["payload"]["events"]
            if e["kind"] == "ABILITY_USED" and not e["borrowed"]
        }
        assert native == {
            "DISPLACE",
            "COPY_SPELL",
            "BOX",
            "ILLUSION",
            "sunwukong.shapeshift",
            "sunwukong.clone",
            "strix.rewind",
            "strix.timeSkip",
            "shiva.lotus",
            "shiva.rebirth",
        }
        expected = views["WHITE" if resume_ticket == "alice-local" else "BLACK"]
        with five_clients.websocket_connect("/ws") as replacement:
            authenticate(replacement, resume_ticket)
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            until(replacement, "CommandResult")
            assert until(replacement, "Snapshot") == expected
