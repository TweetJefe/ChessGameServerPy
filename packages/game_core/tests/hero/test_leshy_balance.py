"""Playtest balance: two-turn vines and a two-capture ultimate."""

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.leshy.mechanic import LESHY
from mobachess_core.items.state import ITEMS, EquippedItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.state.models import Body, Piece, Position, Side


@pytest.mark.parametrize("side", (Side.WHITE, Side.BLACK))
def test_vine_roots_for_two_next_own_turns_and_recovers_exact_deadline(side):
    row = 2 if side is Side.WHITE else 5
    direction = 1 if side is Side.WHITE else -1
    turn = 1 if side is Side.WHITE else 2
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, side, Body.PAWN, Position(row, 3), "LESHY"),
            Piece(4, side.opponent, Body.ROOK, Position(row + direction, 3)),
        ),
        active=side,
        turn_number=turn,
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    assert game.cast(side, 3, "leshy.vine").accepted
    vine = game.snapshot().mechanics.get(LESHY).vines[0]
    assert vine.until == turn + 4
    assert len(vine.cells) == 3
    game = Game.restore_state(decode_value(encode_value(game.export_state())), clock=lambda: 0)
    for index in range(5):
        active = game.snapshot().active
        assert game.snapshot().mechanics.get(LESHY).vines == (vine,)
        if active is side.opponent:
            assert not game.legal_moves(active, 4)
        king = next(p for p in game.snapshot().pieces if p.body is Body.KING and p.side is active)
        base_row, base_col = (0, 0) if active is Side.WHITE else (7, 7)
        assert king.position is not None
        target_col = (
            base_col + (1 if active is Side.WHITE else -1)
            if king.position.column == base_col
            else base_col
        )
        assert game.move(active, king.id, Position(base_row, target_col)).accepted
        assert game.end_turn(active).accepted
    assert not game.snapshot().mechanics.get(LESHY).vines
    assert game.legal_moves(side.opponent, 4)


def test_forest_needs_two_charges_and_root_contributes_only_one():
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, Side.WHITE, Body.PAWN, Position(3, 3), "LESHY", ultimate_charge=1),
            Piece(4, Side.BLACK, Body.ROOK, Position(3, 4)),
        ),
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates().with_state(
            ITEMS, ItemState(inventory=(EquippedItem(3, 0, "GINSENGS_ROOT"),))
        ),
    )
    before = game.export_state()
    assert game.ability_availability(Side.WHITE, 3, "leshy.forest").code == "ULTIMATE_NOT_READY"
    assert not game.cast(Side.WHITE, 3, "leshy.forest").accepted
    assert game.export_state() == before
    assert game.use_item(Side.WHITE, 3, 0).accepted
    assert next(p for p in game.snapshot().pieces if p.id == 3).ultimate_charge == 2
    assert game.cast(Side.WHITE, 3, "leshy.forest").accepted
    assert next(p for p in game.snapshot().pieces if p.id == 3).ultimate_charge == 0
    assert game.snapshot().mechanics.get(LESHY).trees[0].target == 4
