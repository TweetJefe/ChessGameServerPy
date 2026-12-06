"""Shiva creates fresh Zeus identities without duplicating an original hero."""

import pytest
from mobachess_core.core.game import Game
from mobachess_core.creation.state import CREATION
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side

W, B = Side.WHITE, Side.BLACK


def square(cell: str) -> Position:
    return Position(int(cell[1]) - 1, ord(cell[0]) - ord("a"))


def piece(identity: int, side: Side, cell: str, hero: str | None = None, charge: int = 0) -> Piece:
    return Piece(identity, side, Body.ROOK, square(cell), hero, ultimate_charge=charge)


def test_public_shiva_revives_zeus_with_new_identity_and_verified_recovery_replay() -> None:
    game = Game.from_pieces(
        (
            Piece(1, W, Body.KING, square("a1")),
            Piece(2, B, Body.KING, square("h8")),
            piece(3, W, "d1"),
            piece(4, B, "d4", "ZEUS"),
            piece(5, B, "b7", "SHIVA", 2),
        ),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    recorder = ReplayRecorder.begin(game)
    for command in (
        ReplayCommand("MOVE", W, 3, square("d4")),
        ReplayCommand("END_TURN", W),
        ReplayCommand("CAST", B, 5, ability_id="shiva.rebirth"),
    ):
        result = recorder.record(game, command)
        assert result.accepted, (command, result)
        state = game.export_state()
        assert Game.restore_state(state, clock=lambda: 0).export_state() == state

    snapshot = game.snapshot()
    original = next(p for p in snapshot.pieces if p.id == 4)
    revived = next(p for p in snapshot.pieces if p.id != 4 and p.hero_id == "ZEUS")
    assert original.status is PieceStatus.CAPTURED and original.position is None
    assert revived.status is PieceStatus.BOARD and revived.id > 5
    birth = next(b for b in snapshot.mechanics.get(CREATION).births if b.id == revived.id)
    assert birth.corpse == original.id and birth.hero_id == "ZEUS"
    assert replay(recorder.export_state()).export_state() == game.export_state()


def test_two_original_zeus_still_rejected() -> None:
    with pytest.raises(ValueError, match="Only one Zeus per match"):
        Game.from_pieces(
            (
                Piece(1, W, Body.KING, square("a1")),
                Piece(2, B, Body.KING, square("h8")),
                piece(3, W, "d2", "ZEUS"),
                piece(4, B, "d7", "ZEUS"),
            ),
            clock=lambda: 0,
            castling_rights=frozenset(),
        )
