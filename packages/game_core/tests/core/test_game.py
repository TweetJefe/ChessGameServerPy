"""Behavioral cases drawn from Java GameTest, MobaGameTest and ClockTest."""

from dataclasses import FrozenInstanceError

import pytest
from mobachess_core.core.game import Game
from mobachess_core.rules import chess as rules
from mobachess_core.state.models import Body, GameMode, Piece, Position, Side


class FakeClock:
    def __init__(self) -> None:
        self.now = 0

    def __call__(self) -> int:
        return self.now


def pos(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - ord("a"))


def play(game: Game, source: str, target: str, promotion: Body | None = None) -> str:
    snap = game.snapshot()
    piece = next(p for p in snap.pieces if p.position == pos(source))
    return game.move(snap.active, piece.id, pos(target), promotion).code


def custom(*pieces: tuple[Side, Body, str]) -> Game:
    game = Game(GameMode.CLASSIC, clock=lambda: 0)
    board = {}
    for number, (side, body, square) in enumerate(pieces, 1):
        piece = Piece(number, side, body, pos(square))
        board[piece.position] = piece
    game._board = board
    return game


def test_initial_state_and_moba_turn_budget() -> None:
    game = Game(clock=lambda: 0)
    initial = game.snapshot()
    assert len(initial.pieces) == 32
    assert initial.pieces[12] == Piece(13, Side.WHITE, Body.PAWN, pos("e2"))
    assert game.end_turn(Side.WHITE).code == "MOVE_REQUIRED"
    assert game.move(Side.BLACK, 25, pos("a6")).code == "WRONG_PLAYER"
    assert game.move(Side.WHITE, 13, pos("e5")).code == "ILLEGAL_MOVEMENT"
    assert game.snapshot() == initial
    assert play(game, "e2", "e4") == "SUCCESS"
    moved = game.snapshot()
    assert moved.active is Side.WHITE and moved.move_used and moved.turn_number == 1
    assert game.move(Side.WHITE, 12, pos("d3")).code == "MOVE_ALREADY_USED"
    assert game.legal_moves(Side.WHITE, 12) == ()
    assert game.end_turn(Side.WHITE).accepted
    assert game.snapshot().active is Side.BLACK
    assert not game.snapshot().move_used
    assert game.snapshot().turn_number == 2
    assert initial.pieces[12].position == pos("e2")
    with pytest.raises(FrozenInstanceError):
        initial.pieces[12].body = Body.QUEEN  # type: ignore[misc]


@pytest.mark.parametrize(
    ("piece_id", "target", "code"),
    [
        (1, "a3", "ILLEGAL_MOVEMENT"),
        (13, "e2", "SAME_SQUARE"),
        (25, "a6", "WRONG_FIGURE_COLOR"),
        (5, "d1", "OWN_PIECE_AT_TARGET"),
        (999, "e4", "EMPTY_SOURCE"),
    ],
)
def test_rejections_do_not_publish(piece_id: int, target: str, code: str) -> None:
    game = Game(clock=lambda: 0)
    before = game.snapshot()
    assert game.move(Side.WHITE, piece_id, pos(target)).code == code
    assert game.snapshot() == before
    assert game.move(Side.WHITE, piece_id, Position(-1, 0)).code == "OUT_OF_BOUNDS"


def test_queries_are_pure_and_rejections_charge_elapsed_time() -> None:
    clock = FakeClock()
    game = Game(clock=clock, seconds=10)
    before = game.snapshot()
    clock.now = 250_000_000
    assert game.legal_moves(Side.WHITE, 13) == (pos("e3"), pos("e4"))
    assert game.snapshot() == before
    assert game.move(Side.WHITE, 1, pos("a3")).code == "ILLEGAL_MOVEMENT"
    after = game.snapshot()
    assert after.pieces == before.pieces and after.version == before.version
    assert after.clock.white_ns == 9_750_000_000
    clock.now = 10_000_000_000
    assert game.move(Side.WHITE, 13, pos("e4")).code == "GAME_OVER"
    assert game.snapshot().outcome.reason == "TIMEOUT"
    assert game.snapshot().outcome.winner is Side.BLACK
    assert game.snapshot().pieces == before.pieces
    ended = game.snapshot()
    clock.now += 100_000_000_000
    game.tick()
    assert game.snapshot() == ended


def test_timeout_during_preview_never_applies_move() -> None:
    moments = iter((0, 0, 1_000_000_000))
    game = Game(seconds=1, clock=lambda: next(moments))
    before = game.snapshot()
    assert game.move(Side.WHITE, 13, pos("e4")).code == "GAME_OVER"
    assert game.snapshot().pieces == before.pieces


def test_classic_capture_and_fools_mate() -> None:
    game = Game(GameMode.CLASSIC, clock=lambda: 0)
    for source, target in (("f2", "f3"), ("e7", "e5"), ("g2", "g4"), ("d8", "h4")):
        assert play(game, source, target) == "SUCCESS"
    assert game.snapshot().outcome.reason == "CHECKMATE"
    assert game.snapshot().outcome.winner is Side.BLACK
    assert game.snapshot().clock.running_side is None
    assert game.end_turn(Side.WHITE).code == "GAME_OVER"


def test_en_passant_removes_victim_with_stable_actor_id() -> None:
    game = Game(GameMode.CLASSIC, clock=lambda: 0)
    for source, target in (("e2", "e4"), ("a7", "a6"), ("e4", "e5"), ("d7", "d5"), ("e5", "d6")):
        assert play(game, source, target) == "SUCCESS"
    assert len(game.snapshot().pieces) == 31
    assert next(p for p in game.snapshot().pieces if p.id == 13).position == pos("d6")
    assert all(p.position != pos("d5") for p in game.snapshot().pieces)


def test_castling_moves_rook_and_cannot_cross_attacked_square() -> None:
    game = custom(
        (Side.WHITE, Body.KING, "e1"),
        (Side.WHITE, Body.ROOK, "h1"),
        (Side.BLACK, Body.KING, "a8"),
        (Side.BLACK, Body.ROOK, "f8"),
    )
    before = game.snapshot()
    assert play(game, "e1", "g1") == "KING_IN_CHECK"
    assert game.snapshot() == before
    game._board.pop(pos("f8"))
    assert play(game, "e1", "g1") == "SUCCESS"
    assert {p.position for p in game.snapshot().pieces if p.side is Side.WHITE} == {
        pos("g1"),
        pos("f1"),
    }


def test_promotion_choice_is_required_and_actor_id_is_preserved() -> None:
    game = custom(
        (Side.WHITE, Body.KING, "a1"), (Side.BLACK, Body.KING, "h8"), (Side.WHITE, Body.PAWN, "b7")
    )
    assert play(game, "b7", "b8") == "PROMOTION_REQUIRED"
    assert play(game, "b7", "b8", Body.KING) == "INVALID_PROMOTION"
    assert play(game, "b7", "b8", Body.ROOK) == "SUCCESS"
    assert next(p for p in game.snapshot().pieces if p.id == 3).body is Body.ROOK


def test_pin_and_pawn_attack_protect_empty_squares() -> None:
    game = custom(
        (Side.WHITE, Body.KING, "e1"),
        (Side.WHITE, Body.ROOK, "e2"),
        (Side.BLACK, Body.KING, "h8"),
        (Side.BLACK, Body.ROOK, "e8"),
    )
    assert play(game, "e2", "f2") == "KING_IN_CHECK"
    assert pos("f2") not in game.legal_moves(Side.WHITE, 2)
    game = custom(
        (Side.WHITE, Body.KING, "e1"), (Side.BLACK, Body.KING, "h8"), (Side.BLACK, Body.PAWN, "d3")
    )
    assert play(game, "e1", "e2") == "KING_IN_CHECK"


def test_resignation_allowed_for_inactive_side_and_material_timeout_draw() -> None:
    game = Game(clock=lambda: 0)
    assert game.resign(Side.BLACK).accepted
    assert game.snapshot().outcome.winner is Side.WHITE
    game = custom(
        (Side.WHITE, Body.KING, "a1"), (Side.BLACK, Body.KING, "h8"), (Side.WHITE, Body.ROOK, "c1")
    )
    assert not rules.can_mate(game._board, Side.BLACK)
    game._remaining[Side.WHITE] = 0
    game.tick()
    assert game.snapshot().outcome.reason == "TIMEOUT_DRAW"


def test_fivefold_repetition_is_automatic_only_in_classic() -> None:
    game = Game(GameMode.CLASSIC, clock=lambda: 0)
    for _ in range(4):
        for source, target in (("g1", "f3"), ("g8", "f6"), ("f3", "g1"), ("f6", "g8")):
            assert play(game, source, target) == "SUCCESS"
    assert game.snapshot().outcome.reason == "FIVEFOLD_REPETITION"


def test_en_passant_expires_after_opponents_other_move() -> None:
    game = Game(GameMode.CLASSIC, clock=lambda: 0)
    for source, target in (
        ("e2", "e4"),
        ("a7", "a6"),
        ("e4", "e5"),
        ("d7", "d5"),
        ("h2", "h3"),
        ("a6", "a5"),
    ):
        assert play(game, source, target) == "SUCCESS"
    assert play(game, "e5", "d6") == "ILLEGAL_MOVEMENT"


def test_king_capture_and_adjacent_kings_are_forbidden() -> None:
    game = custom(
        (Side.WHITE, Body.KING, "a1"),
        (Side.BLACK, Body.KING, "h8"),
        (Side.WHITE, Body.ROOK, "h1"),
    )
    assert play(game, "h1", "h8") == "KING_CAPTURE_NOT_ALLOWED"
    game = custom((Side.WHITE, Body.KING, "e1"), (Side.BLACK, Body.KING, "e3"))
    assert play(game, "e1", "e2") == "KING_IN_CHECK"


def test_stalemate_and_insufficient_material() -> None:
    game = custom(
        (Side.WHITE, Body.KING, "c6"),
        (Side.BLACK, Body.KING, "a8"),
        (Side.WHITE, Body.QUEEN, "c7"),
    )
    assert play(game, "c7", "b6") == "SUCCESS"
    assert game.snapshot().outcome.reason == "STALEMATE"
    assert game.snapshot().outcome.winner is None
    game = custom((Side.WHITE, Body.KING, "a1"), (Side.BLACK, Body.KING, "h8"))
    assert play(game, "a1", "a2") == "SUCCESS"
    assert game.snapshot().outcome.reason == "INSUFFICIENT_MATERIAL"


def test_fractional_clock_switch_preserves_both_balances() -> None:
    clock = FakeClock()
    game = Game(GameMode.CLASSIC, seconds=10, clock=clock)
    clock.now = 250_000_000
    assert play(game, "e2", "e4") == "SUCCESS"
    clock.now = 625_000_000
    assert play(game, "e7", "e5") == "SUCCESS"
    clock.now = 750_000_000
    game.tick()
    assert game.snapshot().clock.white_ns == 9_625_000_000
    assert game.snapshot().clock.black_ns == 9_625_000_000
