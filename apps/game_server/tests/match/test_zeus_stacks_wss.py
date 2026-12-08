"""Existing client wire contract for mass thunderstorm and aggregate charge pools."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mobachess_core.core.game import Game
from mobachess_core.hero.faun.mechanic import FAUN, FaunState, Invisibility
from mobachess_core.hero.zeus.lightning import LIGHTNING, LightningState, PermanentLightningCharge
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonState
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.app import create_app
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext
from mobachess_server.settings import Settings
from support.ws import command, join, until

W, B = Side.WHITE, Side.BLACK


def match_game(*, hidden: bool = False) -> Game:
    mechanics = (
        MechanicStates()
        .with_state(
            LIGHTNING,
            LightningState(permanent=() if hidden else (PermanentLightningCharge(3, 4, 1),)),
        )
        .with_state(SUMMONS, SummonState(True, 1234567))
    )
    if hidden:
        mechanics = mechanics.with_state(FAUN, FaunState(invisible=((4, Invisibility(1, 5)),)))
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, W, Body.ROOK, Position(3, 3), "ZEUS", ultimate_charge=2),
            Piece(4, B, Body.KNIGHT, Position(5, 3), "FAUN" if hidden else None),
            Piece(5, B, Body.PAWN, Position(5, 4)),
            Piece(6, B, Body.PAWN, Position(7, 0)),
        ),
        mechanics=mechanics,
        clock=lambda: 0,
        castling_rights=frozenset(),
    )


def test_aggregate_projection_filters_hidden_targets_and_keeps_old_wire_keys() -> None:
    match = match_game(hidden=True)
    before = match.export_state()
    assert match.visible_ability_availability(W, 3, "THUNDERSTORM").accepted
    assert match.export_state() == before
    assert match.cast(W, 3, "THUNDERSTORM").accepted
    after = match.export_state()
    builder = PlayerViewBuilder()
    white = builder.build(match.snapshot(), ViewerContext("alice", W))
    black = builder.build(match.snapshot(), ViewerContext("bob", B))
    assert {row["target_id"] for row in white["lightning"]["charges"]} == {5, 6}
    assert {row["target_id"] for row in black["lightning"]["charges"]} == {4, 5, 6}
    for row in black["lightning"]["charges"]:
        assert set(row) == {"caster_id", "target_id", "count", "expires_after_turn"}
        assert row["count"] == 2 and row["expires_after_turn"] == 5
    assert all(e["target_id"] != 4 for e in white["events"])
    assert all(row["target_id"] != 4 for row in white["lightning"]["pulses"])
    assert "permanent_charges" not in json.dumps(white)
    assert match.export_state() == after


def test_wss_mass_ultimate_has_one_supported_leg_per_target_and_deduplicates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    match = match_game()
    monkeypatch.setattr("mobachess_server.room.runtime.create_game", lambda settings, clock: match)
    settings = Settings(
        local_mode=True,
        game_setup="next_three_heroes_demo",
        tick_seconds=1,
        result_directory=tmp_path,
    )
    with TestClient(create_app(settings, clock=lambda: 0)) as client:
        with client.websocket_connect("/ws") as white, client.websocket_connect("/ws") as black:
            match_id, version = join(white, black)
            request = command(
                "CastAbility",
                {"piece_id": 3, "ability_id": "THUNDERSTORM"},
                match_id=match_id,
                expected_version=version,
            )
            white.send_json(request)
            receipt = until(white, "CommandResult", request["request_id"])
            assert receipt["payload"]["accepted"], receipt
            first = until(white, "Snapshot")
            other = until(black, "Snapshot")
            assert first["state_version"] == other["state_version"] == version + 1
            for response in (first, other):
                events = response["payload"]["events"]
                assert sum(e["ability_id"] == "THUNDERSTORM" for e in events) == 1
                legs = [
                    e
                    for e in events
                    if e["effect_type"]
                    in ("legacy.lightning_capture", "legacy.lightning_discharge")
                ]
                # The existing pipeline publishes survivor beams before real capture events.
                assert [e["target_id"] for e in legs] == [5, 6, 4]
                assert all(
                    e["actor_id"] == 3 and e["ability_id"] is None and e["to_position"] is not None
                    for e in legs
                )
                charges = response["payload"]["lightning"]["charges"]
                assert [(c["target_id"], c["count"], c["expires_after_turn"]) for c in charges] == [
                    (5, 2, 5),
                    (6, 2, 5),
                ]
            original = match.export_state()
            white.send_json(request)
            assert until(white, "CommandResult", request["request_id"]) == receipt
            assert until(white, "Snapshot") == first
            assert until(black, "Snapshot") == other
            assert match.export_state() == original
