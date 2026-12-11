"""Bounty cooldown and gold transfers under current and archived Crow rules."""

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldState
from mobachess_core.hero.bountycrow.rules import BountyCrowRules
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.persistence.recovery import GameState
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


@pytest.mark.parametrize("cooldown", (4, 3), ids=("new-match", "previous-checkpoint"))
def test_bounty_cooldown_on_owners_turns_and_replay(cooldown: int) -> None:
    white, black = Side.WHITE, Side.BLACK
    target = Position(5, 7)
    game = Game.from_pieces(
        (
            Piece(1, white, Body.KING, Position(0, 0)),
            Piece(2, black, Body.KING, Position(7, 7)),
            Piece(3, white, Body.PAWN, Position(3, 3), "BOUNTY_CROW"),
            Piece(4, white, Body.PAWN, Position(1, 1)),
            Piece(5, black, Body.PAWN, Position(6, 6)),
            Piece(6, black, Body.ROOK, target),
        ),
        castling_rights=frozenset(),
        clock=lambda: 0,
    )
    if cooldown == 3:
        checkpoint = encode_value(game.export_state())
        profiles = checkpoint["value"]["fields"]["hero_rules"]["$tuple"]
        crow = next(p["$tuple"][1]["fields"] for p in profiles if p["$tuple"][0] == "BOUNTY_CROW")
        crow["bounty_cooldown"] = 3
        state = decode_value(checkpoint)
        assert isinstance(state, GameState)
        game = Game.restore_state(state, clock=lambda: 0)

    recorder = ReplayRecorder.begin(game)
    bounty = ReplayCommand("CAST", white, 3, target, ability_id="BOUNTY")

    def remaining() -> int:
        return next(p.cooldown for p in game.snapshot().pieces if p.id == 3)

    assert recorder.record(game, bounty).accepted
    assert remaining() == cooldown
    for turn in range(cooldown):
        assert recorder.record(
            game, ReplayCommand("MOVE", white, 4, Position(2 + turn, 1))
        ).accepted
        assert recorder.record(game, ReplayCommand("END_TURN", white)).accepted
        assert remaining() == cooldown - turn
        assert recorder.record(
            game, ReplayCommand("MOVE", black, 5, Position(5 - turn, 6))
        ).accepted
        assert recorder.record(game, ReplayCommand("END_TURN", black)).accepted
        assert remaining() == cooldown - turn - 1
        if remaining():
            assert recorder.record(game, bounty).code == "ABILITY_COOLDOWN"
    assert recorder.record(game, bounty).accepted
    assert remaining() == cooldown
    assert replay(recorder.export_state()).export_state() == game.export_state()


def test_legacy_crow_profile_keeps_two_gold_and_original_archive_shape():
    rules = BountyCrowRules(bounty_cooldown=3, steal_halves=4)
    archived = encode_value(rules)
    assert "steal_halves" not in archived["value"]["fields"]
    assert decode_value(archived) == rules
    assert StateEncoder().encode(rules) == archived
