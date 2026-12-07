"""Protective boxes move one empty square without changing their lifetime."""

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.clownganger.definition import definition
from mobachess_core.hero.clownganger.rules import ClowngangerRules
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.items.state import ITEMS, BoardItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.rules import chess
from mobachess_core.state.models import Body, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def game(body=Body.ROOK, side=W, *, extra=(), mechanics=MechanicStates(), registry=None):
    own = Piece(
        1,
        side,
        Body.KING,
        Position(3, 3) if body is Body.KING else Position(0, 0),
        boxed_through_turn=3 if body is Body.KING else 0,
    )
    pieces = (own, Piece(2, side.opponent, Body.KING, Position(7, 7)), *extra)
    if body is not Body.KING:
        pieces += (Piece(3, side, body, Position(3, 3), boxed_through_turn=3),)
    return Game.from_pieces(
        pieces,
        active=side,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=mechanics,
        registry=registry,
    )


@pytest.mark.parametrize("side", (W, B))
@pytest.mark.parametrize(
    "body", (Body.PAWN, Body.KNIGHT, Body.BISHOP, Body.ROOK, Body.QUEEN, Body.KING)
)
def test_all_ordinary_bodies_in_boxes_have_eight_empty_adjacent_moves(side, body):
    match = game(body, side)
    identity = 1 if body is Body.KING else 3
    expected = {Position(r, c) for r in range(2, 5) for c in range(2, 5)} - {Position(3, 3)}
    assert set(match.legal_moves(side, identity)) == expected
    for target in expected:
        candidate = match.fork()
        assert candidate.move(side, identity, target).accepted
        actor = next(p for p in candidate.snapshot().pieces if p.id == identity)
        assert actor.body is body and actor.boxed_through_turn == 3
        assert candidate.snapshot().move_used
        assert candidate.move(side, identity, Position(3, 3)).code == "MOVE_ALREADY_USED"


def test_box_rejects_long_moves_captures_and_obstacles_without_mutation():
    match = game(extra=(Piece(4, B, Body.PAWN, Position(4, 4)),))
    before = match.export_state()
    assert match.move(W, 3, Position(3, 5)).code == "ILLEGAL_MOVEMENT"
    assert match.move(W, 3, Position(4, 4)).code == "BOXED"
    assert match.export_state() == before
    blocked = game(
        mechanics=MechanicStates().with_state(
            ITEMS, ItemState(branches=(BoardItem(W, Position(4, 3), 3),))
        )
    )
    assert not blocked.move(W, 3, Position(4, 3)).accepted
    board = {p.position: p for p in match.snapshot().pieces if p.position is not None}
    assert not chess.attacked({Position(3, 3): board[Position(3, 3)]}, Position(3, 4), W)


def test_actual_box_cast_moves_restores_and_expires_without_extending_protection():
    match = Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, W, Body.KNIGHT, Position(2, 2), "CLOWNGANGER"),
            Piece(4, W, Body.PAWN, Position(2, 3)),
        ),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    assert match.cast(W, 3, "BOX", Position(2, 3)).accepted
    assert match.move(W, 4, Position(2, 4)).accepted
    match = Game.restore_state(decode_value(encode_value(match.export_state())), clock=lambda: 0)
    assert match.end_turn(W).accepted
    assert match.move(B, 2, Position(7, 6)).accepted
    assert match.end_turn(B).accepted
    assert match.move(W, 4, Position(1, 4)).accepted
    assert match.end_turn(W).accepted
    actor = next(p for p in match.snapshot().pieces if p.id == 4)
    assert actor.body is Body.PAWN and actor.boxed_through_turn == 0


def test_boxed_king_cannot_castle_or_approach_enemy_king():
    match = game(Body.KING, extra=(Piece(4, B, Body.ROOK, Position(0, 4)),))
    assert match.move(W, 1, Position(3, 5)).code == "ILLEGAL_MOVEMENT"
    board = {
        Position(0, 4): Piece(1, W, Body.KING, Position(0, 4)),
        Position(0, 7): Piece(3, W, Body.ROOK, Position(0, 7), boxed_through_turn=3),
        Position(7, 7): Piece(2, B, Body.KING, Position(7, 7)),
    }
    assert (
        chess.preview(
            board, frozenset({(W, True)}), None, W, board[Position(0, 4)], Position(0, 6), None
        ).code
        == "ILLEGAL_MOVEMENT"
    )
    board = {
        Position(3, 3): Piece(1, W, Body.KING, Position(3, 3), boxed_through_turn=3),
        Position(3, 5): Piece(2, B, Body.KING, Position(3, 5)),
    }
    assert (
        chess.preview(board, frozenset(), None, W, board[Position(3, 3)], Position(3, 4), None).code
        == "KING_IN_CHECK"
    )


def test_archived_immobile_box_profile_preserves_shape_and_recovery():
    rules = ClowngangerRules(mobile_boxes=False)
    archived = encode_value(rules)
    assert "mobile_boxes" not in archived["value"]["fields"]
    assert decode_value(archived) == rules
    assert StateEncoder().encode(rules) == archived
    registry = HeroRegistry(
        tuple(
            definition(rules) if d.id == "CLOWNGANGER" else d
            for d in default_registry().definitions
        )
    )
    match = game(registry=registry)
    assert not match.legal_moves(W, 3)
    assert match.move(W, 3, Position(3, 4)).code == "BOXED"
