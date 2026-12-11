"""Protective boxes move one empty square without changing their lifetime."""

from dataclasses import replace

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
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.rules import chess
from mobachess_core.state.models import Body, GameMode, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def game(body=Body.ROOK, side=W, *, extra=(), mechanics=MechanicStates(), registry=None):
    own = Piece(
        1,
        side,
        Body.KING,
        Position(3, 3) if body is Body.KING else Position(0, 0),
        boxed_through_turn=3 if body is Body.KING else 0,
    )
    pieces = (
        own,
        Piece(2, side.opponent, Body.KING, Position(7, 7)),
        Piece(9, side, Body.ROOK, Position(1, 0)),
        *extra,
    )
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
        assert not candidate.snapshot().move_used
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
    assert match.snapshot().ability_used and not match.snapshot().move_used
    assert not match.legal_moves(W, 4)
    assert match.move(W, 4, Position(2, 4)).code == "MOVE_ALREADY_USED"
    assert match.move(W, 1, Position(1, 0)).accepted
    assert match.end_turn(W).accepted
    assert match.move(B, 2, Position(7, 6)).accepted
    assert match.end_turn(B).accepted
    assert match.move(W, 4, Position(2, 4)).accepted
    match = Game.restore_state(decode_value(encode_value(match.export_state())), clock=lambda: 0)
    assert not match.legal_moves(W, 4)
    assert match.end_turn(W).code == "MOVE_REQUIRED"
    assert match.move(W, 1, Position(0, 0)).accepted
    assert match.end_turn(W).accepted
    actor = next(p for p in match.snapshot().pieces if p.id == 4)
    assert actor.body is Body.PAWN and actor.boxed_through_turn == 0


@pytest.mark.parametrize("ordinary_first", (False, True))
def test_each_box_has_a_separate_move_even_when_normal_budget_is_spent(ordinary_first):
    other = Piece(4, W, Body.BISHOP, Position(2, 5), boxed_through_turn=3)
    match = game(extra=(other,))
    if ordinary_first:
        assert match.move(W, 1, Position(0, 1)).accepted
    assert match.move(W, 3, Position(3, 4)).accepted
    assert match.snapshot().move_used is ordinary_first
    assert not match.visible_legal_moves(W, 3)
    assert Position(2, 4) in match.visible_legal_moves(W, 4)
    assert match.move(W, 4, Position(2, 4)).accepted
    assert match.snapshot().move_used is ordinary_first
    before = match.export_state()
    assert match.move(W, 4, Position(2, 5)).code == "MOVE_ALREADY_USED"
    assert match.export_state() == before
    if not ordinary_first:
        assert match.end_turn(W).code == "MOVE_REQUIRED"
        assert match.move(W, 1, Position(0, 1)).accepted
    assert match.end_turn(W).accepted


def test_box_step_preserves_en_passant_before_and_after_the_pawn_move():
    match = game(
        extra=(
            Piece(4, W, Body.PAWN, Position(1, 4)),
            Piece(5, B, Body.PAWN, Position(3, 5)),
            Piece(6, B, Body.BISHOP, Position(6, 2), boxed_through_turn=4),
        )
    )
    assert match.move(W, 4, Position(3, 4)).accepted
    assert match.move(W, 3, Position(2, 3)).accepted
    assert match.end_turn(W).accepted
    assert match.move(B, 6, Position(5, 2)).accepted
    assert Position(2, 4) in match.legal_moves(B, 5)
    assert match.move(B, 5, Position(2, 4)).accepted
    assert next(p for p in match.snapshot().pieces if p.id == 4).position is None


def test_ordinary_displacement_into_pawn_origin_still_revokes_en_passant():
    origin, ep = Position(1, 4), Position(2, 4)
    match = Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(6, 7)),
            Piece(3, W, Body.BISHOP, Position(2, 2), "GINSENG", starting_color=0),
            Piece(4, W, Body.PAWN, origin),
            Piece(5, B, Body.PAWN, Position(3, 5)),
            Piece(6, W, Body.ROOK, Position(2, 3)),
        ),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    assert match.move(W, 4, Position(3, 4)).accepted
    assert match.snapshot().en_passant_target == ep
    assert match.cast(W, 3, "DISPLACE", Position(2, 3), destination=origin).accepted
    assert match.snapshot().en_passant_target is None
    assert match.end_turn(W).accepted
    assert match.move(B, 5, ep).code == "ILLEGAL_MOVEMENT"


def test_box_can_occupy_pawn_origin_and_expire_without_revoking_en_passant():
    origin, ep, pawn_square = Position(1, 4), Position(2, 4), Position(3, 4)
    match = Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, W, Body.KNIGHT, Position(2, 3), boxed_through_turn=1),
            Piece(4, W, Body.PAWN, origin),
            Piece(5, B, Body.PAWN, Position(3, 5)),
        ),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    recorder = ReplayRecorder.begin(match)
    for command in (
        ReplayCommand("MOVE", W, 4, pawn_square),
        ReplayCommand("MOVE", W, 3, origin),
        ReplayCommand("END_TURN", W),
    ):
        assert recorder.record(match, command).accepted
        assert match.snapshot().en_passant_target == ep
    box = next(p for p in match.snapshot().pieces if p.id == 3)
    assert box.position == origin and box.boxed_through_turn == 0
    restored = Game.restore_state(decode_value(encode_value(match.export_state())), clock=lambda: 0)
    rebuilt = Game.from_pieces(
        match.snapshot().pieces,
        active=B,
        en_passant_target=ep,
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    capture = ReplayCommand("MOVE", B, 5, ep)
    assert recorder.record(match, capture).accepted
    for candidate in (restored, rebuilt):
        assert ep in candidate.legal_moves(B, 5)
        assert candidate.move(B, 5, ep).accepted
        assert next(p for p in candidate.snapshot().pieces if p.id == 4).position is None
    assert (
        replay(recorder.export_state()).export_state()
        == restored.export_state()
        == match.export_state()
    )


@pytest.mark.parametrize(
    "mode,mobile", ((GameMode.MOBA, True), (GameMode.MOBA, False), (GameMode.CLASSIC, True))
)
def test_legacy_and_classic_en_passant_require_empty_pawn_origin(mode, mobile):
    registry = default_registry()
    if mode is GameMode.MOBA:
        rules = ClowngangerRules(mobile_boxes=mobile, independent_box_moves=False)
        registry = HeroRegistry(
            tuple(
                definition(rules) if hero.id == "CLOWNGANGER" else hero
                for hero in registry.definitions
            )
        )
    ep = Position(2, 4)
    pieces = (
        Piece(1, W, Body.KING, Position(0, 0)),
        Piece(2, B, Body.KING, Position(7, 7)),
        Piece(3, W, Body.KNIGHT, Position(1, 4)),
        Piece(4, W, Body.PAWN, Position(3, 4)),
        Piece(5, B, Body.PAWN, Position(3, 5)),
    )
    match = Game.from_pieces(pieces, mode=mode, active=B, registry=registry, clock=lambda: 0)
    with pytest.raises(ValueError, match="preceding double pawn move"):
        Game.from_pieces(pieces, mode=mode, active=B, registry=registry, en_passant_target=ep)
    state = match.export_state()
    with pytest.raises(ValueError, match="Recovery en passant"):
        Game.restore_state(replace(state, snapshot=replace(state.snapshot, en_passant_target=ep)))


def test_independent_escape_still_needs_a_legal_ordinary_move():
    # A boxed king alone cannot meet the ordinary-move requirement.
    match = Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0), boxed_through_turn=3),
            Piece(2, B, Body.KING, Position(7, 7)),
        ),
        castling_rights=frozenset(),
        clock=lambda: 0,
    )
    assert not match.legal_moves(W, 1)
    assert not match.move(W, 1, Position(1, 0)).accepted


def test_expiring_box_cannot_leave_its_king_in_check():
    king = Piece(1, W, Body.KING, Position(0, 0), boxed_through_turn=1)
    match = Game.from_pieces(
        (
            king,
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, B, Body.ROOK, Position(7, 0)),
            Piece(4, W, Body.PAWN, Position(1, 6)),
        ),
        castling_rights=frozenset(),
        clock=lambda: 0,
    )
    assert match.move(W, 4, Position(2, 6)).accepted
    assert match.end_turn(W).code == "KING_IN_CHECK"
    assert Position(1, 0) not in match.visible_legal_moves(W, 1)
    assert match.move(W, 1, Position(1, 0)).code == "KING_IN_CHECK"
    assert match.move(W, 1, Position(0, 1)).accepted
    assert match.end_turn(W).accepted


def test_archived_mobile_box_uses_ordinary_budget_and_can_move_immediately():
    rules = ClowngangerRules(independent_box_moves=False)
    archived = encode_value(rules)
    assert "independent_box_moves" not in archived["value"]["fields"]
    assert archived["value"]["fields"]["mobile_boxes"] is True
    assert decode_value(archived) == rules and StateEncoder().encode(rules) == archived
    registry = HeroRegistry(
        tuple(
            definition(rules) if hero.id == "CLOWNGANGER" else hero
            for hero in default_registry().definitions
        )
    )
    match = Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, W, Body.KNIGHT, Position(2, 2), "CLOWNGANGER"),
            Piece(4, W, Body.PAWN, Position(2, 3)),
        ),
        registry=registry,
        castling_rights=frozenset(),
        clock=lambda: 0,
    )
    assert match.cast(W, 3, "BOX", Position(2, 3)).accepted
    match = Game.restore_state(decode_value(encode_value(match.export_state())), clock=lambda: 0)
    assert match.move(W, 4, Position(2, 4)).accepted
    assert match.snapshot().move_used and not match.legal_moves(W, 1)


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
    rules = ClowngangerRules(mobile_boxes=False, independent_box_moves=False)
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
