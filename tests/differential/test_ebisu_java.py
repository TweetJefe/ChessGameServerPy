"""Independent differential replay of observations emitted by the real Java engine.

Only representation differences are normalized: nullable ongoing reason, position
objects and event field names. Piece IDs and event order remain unchanged.
"""

import json
from itertools import groupby
from pathlib import Path

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.income import TURN_INCOME, TurnIncomeRules
from mobachess_core.economy.rules import ECONOMY_RULES, LEGACY_ECONOMY
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, GameMode, Piece, PieceStatus, Position, Side
from support.legacy_heroes import legacy_ebisu_registry

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/ebisu_java_commands.ndjson"
ROWS = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8-sig").splitlines()]
SCENARIOS = [(name, list(rows)) for name, rows in groupby(ROWS, key=lambda row: row["scenario"])]


def square(value):
    if value is None:
        return None
    if isinstance(value, str):
        return Position(int(value[1]) - 1, ord(value[0]) - ord("a"))
    return Position(*value)


def coordinates(value):
    return None if value is None else [value.row, value.column]


def projection(snapshot, initial_side):
    pieces = {piece.id: piece for piece in snapshot.pieces}
    events = []
    for event in snapshot.events:
        actor = pieces.get(event.actor_id)
        side = (
            actor.side
            if actor
            else (initial_side if event.turn_number % 2 else initial_side.opponent)
        )
        events.append(
            {
                "sequence": event.id,
                "turn": event.turn_number,
                "kind": event.kind,
                "side": side,
                "actor_id": event.actor_id,
                "target_id": event.target_id,
                "from": coordinates(event.from_position),
                "to": coordinates(event.to_position),
                "ability_id": event.ability_id,
            }
        )
    return {
        "version": snapshot.version,
        "active": snapshot.active,
        "turn_number": snapshot.turn_number,
        "move_used": snapshot.move_used,
        "ability_used": snapshot.ability_used,
        "castling_rights": sorted(
            [side, king_side] for side, king_side in snapshot.castling_rights
        ),
        "en_passant_target": coordinates(snapshot.en_passant_target),
        "pieces": [
            {
                "id": piece.id,
                "side": piece.side,
                "body": piece.body,
                "position": coordinates(piece.position),
                "status": piece.status,
                "hero_id": piece.hero_id,
                "cooldown": piece.cooldown,
                "ultimate_charge": piece.ultimate_charge,
                "stored_piece_id": piece.stored_piece_id,
            }
            for piece in sorted(snapshot.pieces, key=lambda piece: piece.id)
        ],
        "economy": {
            "white_halves": snapshot.white_halves,
            "black_halves": snapshot.black_halves,
        },
        "clock": {
            "white_ns": snapshot.clock.white_ns,
            "black_ns": snapshot.clock.black_ns,
            "running_side": snapshot.clock.running_side,
        },
        "events": events,
        "outcome": {
            "winner": snapshot.outcome.winner,
            "reason": snapshot.outcome.reason or "IN_PROGRESS",
            "finished": snapshot.outcome.finished,
        },
    }


@pytest.mark.parametrize(("scenario", "observations"), SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_ebisu_matches_executable_java(scenario, observations):
    now = [0]
    initial = observations[0]
    initial_side = Side(initial["action"]["active"])
    pieces = tuple(
        Piece(
            id=p["id"],
            side=Side(p["side"]),
            body=Body(p["body"]),
            position=square(p["position"]),
            hero_id=p["hero_id"],
            cooldown=p["cooldown"],
            ultimate_charge=p["ultimate_charge"],
            stored_piece_id=p["stored_piece_id"],
            status=PieceStatus(p["status"]),
        )
        for p in initial["state"]["pieces"]
    )
    # The frozen Java baseline predates periodic income.
    game = Game.from_pieces(
        pieces,
        mechanics=MechanicStates()
        .with_state(TURN_INCOME, TurnIncomeRules(enabled=False))
        .with_state(ECONOMY_RULES, LEGACY_ECONOMY),
        active=initial_side,
        mode=GameMode.MOBA,
        seconds=600,
        clock=lambda: now[0],
        castling_rights=frozenset(
            (Side(side), king_side) for side, king_side in initial["state"]["castling_rights"]
        ),
        en_passant_target=square(initial["state"]["en_passant_target"]),
        registry=legacy_ebisu_registry(),
    )
    for expected in observations:
        action = expected["action"]
        now[0] = action.get("time_ns", 0)
        result = None
        if action["op"] == "cast":
            result = game.cast(
                Side(action["side"]),
                action["actor_id"],
                action["ability_id"],
                square(action["to"]),
            )
        elif action["op"] == "move":
            result = game.move(Side(action["side"]), action["actor_id"], square(action["to"]))
        elif action["op"] == "end_turn":
            result = game.end_turn(Side(action["side"]))
        context = f"{scenario}/{expected['name']}"
        if result is not None:
            assert result.accepted == expected["accepted"], context
            assert result.code == expected["code"], context
        assert projection(game.snapshot(), initial_side) == expected["state"], context
        frozen = game.snapshot()
        for query in expected["queries"]:
            readiness = game.ability_availability(
                frozen.active,
                query["actor_id"],
                query["ability_id"],
            )
            assert readiness.code == query["code"], (context, query)
            targets = game.ability_targets(frozen.active, query["actor_id"], query["ability_id"])
            assert sorted(map(coordinates, targets)) == query["targets"], (context, query)
        assert game.snapshot() == frozen, f"Queries mutated state: {context}"
        now[0] += 1
        assert game.snapshot() == frozen, f"Snapshot advanced the clock: {context}"
        now[0] -= 1
