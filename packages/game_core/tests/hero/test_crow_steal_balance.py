"""Crow steals up to three gold, conserving both wallets."""

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldState
from mobachess_core.hero.bountycrow.rules import BountyCrowRules
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, Position, Side


@pytest.mark.parametrize("owner", (Side.WHITE, Side.BLACK))
@pytest.mark.parametrize("enemy_halves", (0, 1, 5, 6, 12))
def test_steal_transfers_up_to_six_halves_and_never_overdraws(owner, enemy_halves):
    own = 4
    gold = GoldState(
        white_halves=own if owner is Side.WHITE else enemy_halves,
        black_halves=own if owner is Side.BLACK else enemy_halves,
    )
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, owner, Body.PAWN, Position(3, 3), "BOUNTY_CROW", ultimate_charge=2),
        ),
        active=owner,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates().with_state(GOLD, gold),
    )
    before = game.export_state()
    recorder = ReplayRecorder.begin(game)
    result = recorder.record(game, ReplayCommand("CAST", owner, 3, ability_id="STEAL"))
    if enemy_halves == 0:
        assert not result.accepted and result.code == "NO_GOLD_TO_STEAL"
        assert game.export_state() == before
        return
    assert result.accepted
    state = game.snapshot()
    wallet = state.mechanics.get(GOLD)
    taken = min(6, enemy_halves)
    assert wallet.balance(owner) == own + taken
    assert wallet.balance(owner.opponent) == enemy_halves - taken
    assert wallet.white_halves + wallet.black_halves == own + enemy_halves
    assert wallet.history[-1].base_halves == taken
    assert next(p for p in state.pieces if p.id == 3).ultimate_charge == 0
    assert replay(recorder.export_state()).export_state() == game.export_state()
    assert (
        Game.restore_state(
            decode_value(encode_value(game.export_state())), clock=lambda: 0
        ).snapshot()
        == state
    )


def test_legacy_crow_profile_keeps_two_gold_and_original_archive_shape():
    rules = BountyCrowRules(steal_halves=4)
    archived = encode_value(rules)
    assert "steal_halves" not in archived["value"]["fields"]
    assert decode_value(archived) == rules
    assert StateEncoder().encode(rules) == archived
