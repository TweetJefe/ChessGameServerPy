"""MUD recovery on the owner's turns under current and archived match rules."""

import pytest
from mobachess_core.core.game import Game
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.recovery import GameState
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, Position, Side


@pytest.mark.parametrize("cooldown", [5, 4], ids=["new-match", "previous-checkpoint"])
def test_mud_cooldown_and_replay(cooldown: int) -> None:
    white, black = Side.WHITE, Side.BLACK
    game = Game.from_pieces(
        (
            Piece(1, white, Body.KING, Position(0, 0)),
            Piece(2, black, Body.KING, Position(7, 7)),
            Piece(3, white, Body.KNIGHT, Position(3, 3), "BOLOTNIK"),
            Piece(4, white, Body.PAWN, Position(1, 1)),
            Piece(5, black, Body.PAWN, Position(6, 6)),
        ),
        castling_rights=frozenset(),
        clock=lambda: 0,
    )
    if cooldown == 4:
        checkpoint = encode_value(game.export_state())
        profiles = checkpoint["value"]["fields"]["hero_rules"]["$tuple"]
        bolotnik = next(p["$tuple"][1]["fields"] for p in profiles if p["$tuple"][0] == "BOLOTNIK")
        bolotnik["mud_cooldown"] = 4
        state = decode_value(checkpoint)
        assert isinstance(state, GameState)
        game = Game.restore_state(state, clock=lambda: 0)

    recorder = ReplayRecorder.begin(game)

    def remaining() -> int:
        return next(p.cooldown for p in game.snapshot().pieces if p.id == 3)

    mud = ReplayCommand("CAST", white, 3, Position(2, 3), ability_id="MUD")
    assert recorder.record(game, mud).accepted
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
            assert recorder.record(game, mud).code == "ABILITY_COOLDOWN"
    assert recorder.record(game, mud).accepted
    assert remaining() == cooldown
    assert replay(recorder.export_state()).export_state() == game.export_state()
