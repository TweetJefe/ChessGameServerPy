"""Finite per-player shop stock and deferred movement of summoned pawns."""

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldState
from mobachess_core.items.state import ITEMS, ItemState
from mobachess_core.items.views import item_view
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.state.models import Body, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def game(side=W):
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, W, Body.ROOK, Position(3, 3)),
            Piece(4, B, Body.ROOK, Position(5, 6)),
        ),
        active=side,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates().with_state(GOLD, GoldState(white_halves=100, black_halves=100)),
    )


def end(match):
    side = match.snapshot().active
    king = next(p for p in match.snapshot().pieces if p.body is Body.KING and p.side is side)
    row, col = (0, 0) if side is W else (7, 7)
    assert king.position is not None
    alternate = 1 if side is W else 6
    assert match.move(
        side, king.id, Position(row, alternate if king.position.column == col else col)
    ).accepted
    assert match.end_turn(side).accepted


@pytest.mark.parametrize("side", (W, B))
def test_three_purchases_share_stock_across_holders_and_survive_recovery(side):
    match = game(side)
    holder = 3 if side is W else 4
    king = 1 if side is W else 2
    for index in range(3):
        assert match.buy_item(side, holder if index != 1 else king, "POCKET_WARRIOR").accepted
        assert item_view(match.snapshot(), side)["pocket_warrior_stock"] == 2 - index
        assert item_view(match.snapshot(), side.opponent)["pocket_warrior_stock"] == 3
        end(match)
        end(match)
    match = Game.restore_state(decode_value(encode_value(match.export_state())), clock=lambda: 0)
    before = match.export_state()
    assert match.buy_item(side, king, "POCKET_WARRIOR").code == "OUT_OF_STOCK"
    assert match.export_state() == before
    target = Position(3, 4) if side is W else Position(5, 5)
    assert match.use_item(side, holder, 0, target).accepted
    assert item_view(match.snapshot(), side)["pocket_warrior_stock"] == 0


@pytest.mark.parametrize("side", (W, B))
def test_pawn_cannot_move_or_capture_until_next_own_turn_even_after_restore(side):
    match = game(side)
    holder = 3 if side is W else 4
    target = Position(3, 4) if side is W else Position(4, 6)
    step = 1 if side is W else -1
    assert match.buy_item(side, holder, "POCKET_WARRIOR").accepted
    assert match.use_item(side, holder, 0, target).accepted
    pawn = next(p for p in match.snapshot().pieces if p.position == target)
    match = Game.restore_state(decode_value(encode_value(match.export_state())), clock=lambda: 0)
    before = match.export_state()
    assert not match.legal_moves(side, pawn.id)
    assert match.move(side, pawn.id, Position(target.row + step, target.column)).code == "ROOTED"
    assert (
        match.move(
            side, pawn.id, Position(target.row + step, target.column + (1 if side is W else -1))
        ).code
        == "ROOTED"
    )
    assert match.export_state() == before
    assert match.end_turn(side).code == "MOVE_REQUIRED"
    end(match)
    end(match)
    assert not match.snapshot().mechanics.get(ITEMS).resting_pawns
    assert match.move(side, pawn.id, Position(target.row + step, target.column)).accepted


def test_old_empty_item_state_keeps_archive_shape_and_incremental_encoding():
    state = ItemState()
    archived = encode_value(state)
    assert "white_warriors_bought" not in archived["value"]["fields"]
    assert "black_warriors_bought" not in archived["value"]["fields"]
    assert "resting_pawns" not in archived["value"]["fields"]
    assert decode_value(archived) == state
    assert StateEncoder().encode(state) == archived
    state = ItemState(white_warriors_bought=3, resting_pawns=((1, 3),))
    assert decode_value(encode_value(state)) == state
    assert StateEncoder().encode(state) == encode_value(state)
