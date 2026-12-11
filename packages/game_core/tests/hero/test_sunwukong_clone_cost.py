import json
from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.sunwukong.rules import SunWukongRules
from mobachess_core.mechanic.spells import SPELLS, BorrowedAbility, SpellState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.recovery import GameState
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, Position, Side

WHITE, BLACK = Side.WHITE, Side.BLACK
CLONE = "sunwukong.clone"
TARGET = Position(1, 0)
WUKONG = Piece(3, WHITE, Body.PAWN, Position(2, 3), "SUN_WUKONG")


def board(*pieces: Piece, mechanics: MechanicStates | None = None, turn: int = 1) -> Game:
    return Game.from_pieces(
        (
            Piece(1, WHITE, Body.KING, Position(0, 0)),
            Piece(2, BLACK, Body.KING, Position(7, 7)),
            Piece(4, WHITE, Body.PAWN, TARGET),
            *pieces,
        ),
        clock=lambda: 0,
        mechanics=mechanics,
        turn_number=turn,
    )


def piece(game: Game, identity: int) -> Piece:
    return next(p for p in game.snapshot().pieces if p.id == identity)


def test_native_clone_requires_and_spends_two_capture_charges() -> None:
    first, second = Position(3, 4), Position(4, 3)
    game = board(WUKONG, Piece(5, BLACK, Body.PAWN, first), Piece(6, BLACK, Body.PAWN, second))
    assert game.move(WHITE, 3, first).accepted
    assert piece(game, 3).ultimate_charge == 1
    before = game.snapshot()
    assert game.cast(WHITE, 3, CLONE, TARGET).code == "ULTIMATE_NOT_READY"
    assert game.snapshot() == before

    assert game.end_turn(WHITE).accepted
    assert game.move(BLACK, 2, Position(7, 6)).accepted
    assert game.end_turn(BLACK).accepted
    assert game.move(WHITE, 3, second).accepted
    assert piece(game, 3).ultimate_charge == 2
    assert game.cast(WHITE, 3, CLONE, TARGET).accepted
    assert piece(game, 3).ultimate_charge == piece(game, 4).ultimate_charge == 0
    assert piece(game, 4).hero_id == "SUN_WUKONG"
    rewards = [t for t in game.snapshot().economy.history if t.kind == "CAPTURE"]
    assert [(t.victim_id, t.total_halves) for t in rewards] == [(5, 1), (6, 1)]


def test_borrowed_clone_consumes_copy_and_preserves_charge() -> None:
    source = replace(WUKONG, side=BLACK, ultimate_charge=1)
    borrower = Piece(5, WHITE, Body.BISHOP, Position(2, 1), "GINSENG", ultimate_charge=1)
    spells = SpellState(borrowed=((5, BorrowedAbility(CLONE, source.id, 1)),))
    game = board(source, borrower, mechanics=MechanicStates().with_state(SPELLS, spells), turn=3)

    assert game.cast(WHITE, 5, CLONE, TARGET, borrowed=True).accepted
    assert piece(game, 3).ultimate_charge == piece(game, 5).ultimate_charge == 1
    assert piece(game, 4).hero_id == "SUN_WUKONG" and piece(game, 4).ultimate_charge == 0
    assert not game.snapshot().mechanics.get(SPELLS).borrowed


@pytest.mark.parametrize("cost", [1, 2], ids=["legacy", "current"])
def test_restore_and_replay_use_saved_clone_cost(cost: int) -> None:
    state = board(replace(WUKONG, ultimate_charge=1)).export_state()
    assert dict(state.hero_rules)["SUN_WUKONG"] == SunWukongRules(ultimate_captures=2)
    if cost == 1:
        state = replace(
            state,
            hero_rules=tuple(
                (hero, SunWukongRules(ultimate_captures=1) if hero == "SUN_WUKONG" else rules)
                for hero, rules in state.hero_rules
            ),
        )

    decoded = decode_value(json.loads(json.dumps(encode_value(state))))
    assert isinstance(decoded, GameState)
    recovered = Game.restore_state(decoded, clock=lambda: 0)
    assert recovered.export_state() == state
    recorder = ReplayRecorder.begin(recovered)
    result = recorder.record(recovered, ReplayCommand("CAST", WHITE, 3, TARGET, ability_id=CLONE))
    assert result.code == ("SUCCESS" if cost == 1 else "ULTIMATE_NOT_READY")
    assert piece(recovered, 3).ultimate_charge == (0 if cost == 1 else 1)
    assert replay(json.loads(json.dumps(recorder.export_state()))).export_state() == (
        recovered.export_state()
    )
