"""Expected observations come only from the executable Java oracle adapter."""

import json
from pathlib import Path

from mobachess_core.core.game import Game
from mobachess_core.economy.income import TURN_INCOME, TurnIncomeRules
from mobachess_core.economy.rules import ECONOMY_RULES, LEGACY_ECONOMY
from mobachess_core.state.models import GameMode, Position, Side

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/java_moba_commands.ndjson"


def name(value):
    return value.value if hasattr(value, "value") else value


def projection(snapshot):
    return {
        "version": snapshot.version,
        "active": name(snapshot.active),
        "turn_number": snapshot.turn_number,
        "move_used": snapshot.move_used,
        "pieces": sorted(
            [
                {
                    "id": p.id,
                    "side": name(p.side),
                    "body": name(p.body),
                    "row": p.position.row,
                    "column": p.position.column,
                }
                for p in snapshot.pieces
            ],
            key=lambda p: p["id"],
        ),
        "clock": {
            "white_ns": snapshot.clock.white_ns,
            "black_ns": snapshot.clock.black_ns,
            "running_side": name(snapshot.clock.running_side),
        },
        "outcome": {
            "winner": name(snapshot.outcome.winner),
            # Python None expresses the same ongoing outcome as Java IN_PROGRESS.
            "reason": name(snapshot.outcome.reason) or "IN_PROGRESS",
            "finished": snapshot.outcome.finished,
        },
    }


def square(value):
    return Position(int(value[1]) - 1, ord(value[0]) - ord("a"))


def test_moba_commands_match_java_oracle():
    now = [0]
    # The frozen Java baseline predates periodic income.
    game = Game(mode=GameMode.MOBA, seconds=600, clock=lambda: now[0])
    game._mechanics = game._mechanics.with_state(
        TURN_INCOME, TurnIncomeRules(enabled=False)
    ).with_state(ECONOMY_RULES, LEGACY_ECONOMY)
    for line in FIXTURE.read_text(encoding="utf-8-sig").splitlines():
        expected = json.loads(line)
        command = expected["action"]
        now[0] = command["time_ns"]
        result = None
        if command["op"] == "move":
            actor = next(p for p in game.snapshot().pieces if p.position == square(command["from"]))
            result = game.move(Side(command["side"]), actor.id, square(command["to"]))
        elif command["op"] == "end_turn":
            result = game.end_turn(Side(command["side"]))
        elif command["op"] == "tick":
            game.tick()
        if expected["accepted"] is not None:
            assert result.accepted == expected["accepted"], expected["name"]
            assert name(result.code) == expected["code"], expected["name"]
        assert projection(game.snapshot()) == expected["state"], expected["name"]
        # A view read must be pure even if the controllable clock advances.
        frozen = game.snapshot()
        now[0] += 1
        assert game.snapshot() == frozen, f"impure snapshot: {expected['name']}"
        now[0] -= 1
