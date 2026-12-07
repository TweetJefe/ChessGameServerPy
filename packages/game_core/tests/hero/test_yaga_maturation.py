"""Yaga matures after four future owner turns, for either birth source."""

import pytest
from mobachess_core.core.game import Game
from mobachess_core.mechanic.summoning import SUMMONS
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.state.models import Body, Piece, Position, Side


@pytest.mark.parametrize("owner", (Side.WHITE, Side.BLACK))
@pytest.mark.parametrize("death", (False, True))
def test_four_owner_turns_after_ultimate_or_enemy_capture_and_restore(owner, death):
    active = owner.opponent if death else owner
    birth_turn = 1 if active is Side.WHITE else 2
    row = 3 if owner is Side.WHITE else 4
    enemy_row = 5 if owner is Side.WHITE else 2
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, owner, Body.ROOK, Position(row, 3), "IZBA", ultimate_charge=2),
            Piece(4, owner.opponent, Body.ROOK, Position(enemy_row, 3)),
        ),
        active=active,
        turn_number=birth_turn,
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    if death:
        assert game.move(active, 4, Position(row, 3)).accepted
    else:
        assert game.cast(owner, 3, "SUMMON_YAGA").accepted
    record = game.snapshot().mechanics.get(SUMMONS).records[0]
    deadline = birth_turn + (7 if death else 8)
    assert record.transforms_after_turn == deadline
    own_turns_completed = 0
    while game.snapshot().turn_number <= deadline:
        # Restoring mid-count must preserve the already chosen deadline.
        game = Game.restore_state(decode_value(encode_value(game.export_state())), clock=lambda: 0)
        state = game.snapshot()
        yaga = next(p for p in state.pieces if p.id == record.id)
        assert yaga.hero_id == "BABA_YAGA"
        king = next(p for p in state.pieces if p.body is Body.KING and p.side is state.active)
        if not state.move_used:
            assert king.position is not None
            row, base = (0, 0) if state.active is Side.WHITE else (7, 7)
            other = 1 if state.active is Side.WHITE else 6
            assert game.move(
                state.active,
                king.id,
                Position(row, other if king.position.column == base else base),
            ).accepted
        if state.active is owner and state.turn_number > birth_turn:
            own_turns_completed += 1
        assert game.end_turn(state.active).accepted
    matured = next(p for p in game.snapshot().pieces if p.id == record.id)
    assert own_turns_completed == 4
    assert matured.hero_id == "IZBA" and matured.body is Body.ROOK
    assert matured.ultimate_charge == 0
    assert game.snapshot().mechanics.get(SUMMONS).records[0].transformed
