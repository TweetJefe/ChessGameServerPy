from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.phoenix.definition import definition as phoenix
from mobachess_core.hero.phoenix.rules import PhoenixRules
from mobachess_core.hero.registry import HeroRegistry
from mobachess_server.app import create_app
from mobachess_server.match.scenarios import create_game
from mobachess_server.settings import Settings
from support.ws import authenticate, command, join, public_board, until


@pytest.fixture
def life_clients(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    def historical_game(settings: Settings, clock: Any) -> Game:
        current = create_game(settings, clock)
        registry = HeroRegistry(
            tuple(
                phoenix(PhoenixRules(ultimate_captures=1, egg_turns=2)) if d.id == "PHOENIX" else d
                for d in default_registry().definitions
            )
        )
        return Game.from_pieces(
            current.snapshot().pieces, clock=clock, seconds=settings.seconds, registry=registry
        )

    monkeypatch.setattr("mobachess_server.room.runtime.create_game", historical_game)
    settings = Settings(
        local_mode=True, game_setup="life_trio_demo", tick_seconds=1, result_directory=tmp_path
    )
    with TestClient(create_app(settings, clock=lambda: 0)) as client:
        yield client


@pytest.mark.parametrize("resume_ticket", ["alice-local", "bob-local"])
def test_summon_trees_egg_hatch_mass_moves_and_resume(
    life_clients: TestClient, resume_ticket: str
) -> None:
    with (
        life_clients.websocket_connect("/ws") as white,
        life_clients.websocket_connect("/ws") as black,
    ):
        match_id, version = join(white, black)
        views: dict[str, dict[str, Any]] = {}

        def verify(first: dict[str, Any], other: Any) -> None:
            second = until(other, "Snapshot")
            while second["state_version"] < first["state_version"]:
                second = until(other, "Snapshot")
            assert first["state_version"] == second["state_version"]
            assert public_board(first) == public_board(second)
            for key in ("life", "events", "economy", "terrain"):
                assert first["payload"][key] == second["payload"][key]
            for event in first["payload"]["events"]:
                assert "random" not in event["effect_attributes"]
            views[first["payload"]["viewer_side"]] = first
            views[second["payload"]["viewer_side"]] = second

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
            verify(state, other)
            if kind == "CastAbility":
                player.send_json(request)
                assert until(player, "CommandResult", request["request_id"]) == receipt
                repeated = until(player, "Snapshot")
                assert repeated == state
                verify(repeated, other)
            return state

        def cast(
            player: Any,
            other: Any,
            actor: int,
            ability: str,
            row: int | None = None,
            column: int | None = None,
        ) -> dict[str, Any]:
            payload: dict[str, Any] = {"piece_id": actor, "ability_id": ability}
            if row is not None:
                payload["target"] = {"row": row, "column": column}
                query = command(
                    "GetAbilityTargets",
                    {"piece_id": actor, "ability_id": ability},
                    match_id=match_id,
                )
                player.send_json(query)
                response = until(player, "AbilityTargets", query["request_id"])
                assert payload["target"] in response["payload"]["targets"], response
                assert response["state_version"] == version
                verify(until(player, "Snapshot"), other)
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

        born = cast(white, black, 4, "SUMMON_YAGA")
        assert piece(born, 10)["hero_id"] == "BABA_YAGA"
        assert piece(born, 10)["position"] == {"row": 1, "column": 3}
        assert born["payload"]["life"]["yagas"][0]["expires_after_turn"] == 9
        returned = move(white, black, 3, 4, 3)
        assert piece(returned, 3)["position"] == {"row": 2, "column": 2}
        assert any(e["effect_type"] == "phoenix.return" for e in returned["payload"]["events"])
        act(white, black, "EndTurn")
        vines = cast(black, white, 5, "leshy.vine")
        assert len(vines["payload"]["life"]["vines"][0]["cells"]) == 3
        move(black, white, 2, 7, 6)
        act(black, white, "EndTurn")
        egg = cast(white, black, 3, "phoenix.rebirth")
        assert piece(egg, 3)["body"] == "EGG"
        assert egg["payload"]["life"]["eggs"][0]["hatch_after_turn"] == 7
        move(white, black, 1, 1, 0)
        act(white, black, "EndTurn")
        trees = cast(black, white, 5, "leshy.forest")
        assert {t["target_id"] for t in trees["payload"]["life"]["trees"]} == {6, 7}
        assert piece(trees, 6)["tree"] and piece(trees, 7)["protected"]
        assert piece(trees, 6)["body"] == "PAWN"
        move(black, white, 2, 7, 7)
        act(black, white, "EndTurn")
        move(white, black, 4, 4, 0)
        act(white, black, "EndTurn")
        move(black, white, 2, 7, 6)
        act(black, white, "EndTurn")
        move(white, black, 1, 0, 0)
        hatched = act(white, black, "EndTurn")
        assert piece(hatched, 3)["hero_id"] == "SUPERNOVA"
        assert piece(hatched, 3)["body"] == "ARCHBISHOP"
        assert piece(hatched, 10)["hero_id"] == "BABA_YAGA"
        assert piece(hatched, 10)["body"] == "PAWN"
        assert hatched["payload"]["life"]["eggs"] == []
        assert not hatched["payload"]["life"]["yagas"][0]["transformed"]
        move(black, white, 2, 7, 7)
        expired = act(black, white, "EndTurn")
        assert expired["payload"]["life"]["vines"] == []
        assert {t["target_id"] for t in expired["payload"]["life"]["trees"]} == {7}
        move(white, black, 3, 4, 4)
        pulled = cast(white, black, 3, "supernova.pull", 5, 4)
        assert piece(pulled, 6)["position"] == {"row": 4, "column": 3}
        assert piece(pulled, 3)["ultimate_charge"] == 1
        matured = act(white, black, "EndTurn")
        assert piece(matured, 10)["hero_id"] == "IZBA"
        assert piece(matured, 10)["body"] == "ROOK"
        assert matured["payload"]["life"]["yagas"][0]["transformed"]
        move(black, white, 2, 7, 6)
        act(black, white, "EndTurn")
        shuffled = cast(white, black, 3, "supernova.shuffle", 4, 3)
        assert {tuple(piece(shuffled, i)["position"].values()) for i in (3, 5, 6)} == {
            (4, 4),
            (5, 5),
            (4, 3),
        }
        assert piece(shuffled, 3)["ultimate_charge"] == 0
        move(white, black, 1, 1, 0)
        final = act(white, black, "EndTurn")
        assert version == 29 and final["payload"]["turn_number"] == 12
        assert len(final["payload"]["pieces"]) == 8
        assert final["payload"]["economy"]["white_halves"] == 12
        assert final["payload"]["economy"]["black_halves"] == 4
        abilities = [
            e["ability_id"] for e in final["payload"]["events"] if e["kind"] == "ABILITY_USED"
        ]
        assert abilities == [
            "SUMMON_YAGA",
            "leshy.vine",
            "phoenix.rebirth",
            "leshy.forest",
            "supernova.pull",
            "supernova.shuffle",
        ]
        expected = views["WHITE" if resume_ticket == "alice-local" else "BLACK"]
        with life_clients.websocket_connect("/ws") as replacement:
            authenticate(replacement, resume_ticket)
            replacement.send_json(command("ResumeMatch", match_id=match_id))
            until(replacement, "CommandResult")
            assert until(replacement, "Snapshot") == expected
