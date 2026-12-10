"""Баланс после первого плейтеста: возврат Феникса раз в четыре своих хода."""

import json
from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.phoenix.definition import definition
from mobachess_core.hero.phoenix.rules import PhoenixRules
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.recovery import GameState
from mobachess_core.sandbox.policy import SANDBOX, SandboxPolicy
from mobachess_core.state.models import Body, Piece, Position, Side


def square(name: str, owner: Side = Side.WHITE) -> Position:
    row, column = int(name[1]) - 1, ord(name[0]) - ord("a")
    return Position(row, column) if owner is Side.WHITE else Position(7 - row, 7 - column)


def setup(
    owner: Side = Side.WHITE, *, cooldown: int = 4, sandbox: bool = False, charge: int = 0
) -> Game:
    registry = HeroRegistry(
        tuple(
            definition(PhoenixRules(return_cooldown=cooldown)) if d.id == "PHOENIX" else d
            for d in default_registry().definitions
        )
    )
    pieces = (
        Piece(1, owner, Body.KING, square("a1", owner)),
        Piece(2, owner.opponent, Body.KING, square("h8", owner)),
        Piece(3, owner, Body.KNIGHT, square("d4", owner), "PHOENIX", ultimate_charge=charge),
        Piece(4, owner.opponent, Body.PAWN, square("f5", owner)),
        Piece(5, owner.opponent, Body.PAWN, square("b5", owner)),
        Piece(6, owner.opponent, Body.PAWN, square("d6", owner)),
    )
    mechanics = MechanicStates().with_state(SANDBOX, SandboxPolicy(sandbox))
    return Game.from_pieces(
        pieces,
        active=owner,
        registry=registry,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=mechanics,
    )


def phoenix(game: Game) -> Piece:
    return next(p for p in game.snapshot().pieces if p.id == 3)


def move_king(game: Game, identity: int, owner: Side, first: str, second: str) -> None:
    king = next(p for p in game.snapshot().pieces if p.id == identity)
    target = second if king.position == square(first, owner) else first
    assert game.move(king.side, identity, square(target, owner)).accepted


@pytest.mark.parametrize("owner", (Side.WHITE, Side.BLACK))
def test_four_own_turns_restore_return_without_disabling_ordinary_captures(owner: Side) -> None:
    game = setup(owner)
    assert game.move(owner, 3, square("f5", owner)).accepted
    assert phoenix(game).position == square("d4", owner)
    assert phoenix(game).cooldown == 4
    for remaining in (3, 2, 1, 0):
        assert game.end_turn(owner).accepted
        assert phoenix(game).cooldown == remaining + 1  # Ход соперника не расходует КД.
        move_king(game, 2, owner, "h8", "h7")
        assert phoenix(game).cooldown == remaining + 1
        assert game.end_turn(owner.opponent).accepted
        assert phoenix(game).cooldown == remaining
        if remaining == 3:
            assert game.move(owner, 3, square("b5", owner)).accepted
            assert phoenix(game).position == square("b5", owner)
            assert phoenix(game).cooldown == 3
        elif remaining:
            move_king(game, 1, owner, "a1", "a2")
    assert game.move(owner, 3, square("d6", owner)).accepted
    assert phoenix(game).position == square("b5", owner)
    assert phoenix(game).cooldown == 4
    assert sum(e.effect_type == "phoenix.return" for e in game.snapshot().events) == 2


def test_ultimate_stays_available_while_passive_is_on_cooldown() -> None:
    game = setup(charge=1)
    assert game.move(Side.WHITE, 3, square("f5")).accepted
    assert phoenix(game).cooldown == 4
    assert game.ability_availability(Side.WHITE, 3, "phoenix.rebirth").accepted
    assert game.cast(Side.WHITE, 3, "phoenix.rebirth").accepted
    assert phoenix(game).body is Body.EGG


def test_custom_cooldown_and_saved_state_round_trip() -> None:
    game = setup(cooldown=2)
    assert game.move(Side.WHITE, 3, square("f5")).accepted
    assert phoenix(game).cooldown == 2
    saved = decode_value(json.loads(json.dumps(encode_value(game.export_state()))))
    assert isinstance(saved, GameState)
    restored = Game.restore_state(saved, clock=lambda: 0)
    assert phoenix(restored) == phoenix(game)
    assert restored.export_state().hero_rules == game.export_state().hero_rules


def test_sandbox_keeps_unlimited_passives_without_cooldown() -> None:
    game = setup(sandbox=True)
    for target in ("f5", "b5"):
        assert game.move(Side.WHITE, 3, square(target)).accepted
        assert phoenix(game).position == square("d4")
        assert phoenix(game).cooldown == 0
        assert game.end_turn(Side.WHITE).accepted
        assert game.end_turn(Side.BLACK).accepted


def test_failed_move_and_non_pawn_capture_do_not_start_cooldown() -> None:
    game = setup()
    before = game.snapshot()
    assert not game.move(Side.WHITE, 3, square("d5")).accepted
    assert game.snapshot() == before
    pieces = tuple(replace(p, body=Body.ROOK) if p.id == 4 else p for p in before.pieces)
    game = Game.from_pieces(pieces, clock=lambda: 0, castling_rights=frozenset())
    assert game.move(Side.WHITE, 3, square("f5")).accepted
    assert phoenix(game).position == square("f5")
    assert phoenix(game).cooldown == 0


@pytest.mark.parametrize("value", (-1, 101))
def test_invalid_cooldown_is_rejected(value: int) -> None:
    with pytest.raises(ValueError):
        PhoenixRules(return_cooldown=value)


def test_old_phoenix_rule_archives_keep_the_pre_playtest_balance() -> None:
    archived = encode_value(PhoenixRules())
    del archived["value"]["fields"]["return_cooldown"]
    restored = decode_value(archived)
    assert isinstance(restored, PhoenixRules)
    assert restored.return_cooldown == 0
    assert PhoenixRules().return_cooldown == 4

    assert encode_value(restored) == archived  # Хеши старых replay остаются точными.
