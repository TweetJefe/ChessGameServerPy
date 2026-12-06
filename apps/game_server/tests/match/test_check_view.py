"""Публичный шах использует ту же геометрию и ограничения, что игровые действия."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.sandbox import editor
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext


@pytest.mark.parametrize("active", list(Side))
@pytest.mark.parametrize("status", ["normal", "blind", "stunned", "potted", "boxed"])
def test_check_is_public_immutable_and_respects_disabled_attackers(active, status):
    attacker = Piece(3, Side.BLACK, Body.ROOK, Position(3, 0))
    if status == "blind":
        attacker = replace(attacker, blind_turns=1)
    elif status == "stunned":
        attacker = replace(attacker, stunned_through_turn=5)
    elif status == "potted":
        attacker = replace(attacker, potted=True)
    elif status == "boxed":
        attacker = replace(attacker, boxed_through_turn=5)
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            attacker,
        ),
        active=active,
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    state = game.snapshot()
    for side in Side:
        view = PlayerViewBuilder().build(state, ViewerContext(side.value, side))
        assert view["checked_sides"] == (["WHITE"] if status == "normal" else [])
    assert game.snapshot() == state


def test_mud_sandbox_repeat_cast_expiry_and_clear_keep_real_terrain():
    game = editor.place(
        editor.create_sandbox(), Body.KNIGHT, "BOLOTNIK", Side.WHITE, Position(1, 1)
    )
    caster = next(p.id for p in game.snapshot().pieces if p.hero_id == "BOLOTNIK")
    for target in (Position(2, 2), Position(2, 3)):
        assert game.cast(Side.WHITE, caster, "MUD", target).accepted
    before = game.snapshot()
    view = PlayerViewBuilder().build(before, ViewerContext("sandbox", Side.WHITE))
    assert len(view["terrain"]["mud"]) == 2
    assert {m["kind"] for m in view["terrain"]["mud"]} == {"MUD"}
    cleared = editor.clear(Game.restore_state(game.export_state()))
    cleared_view = PlayerViewBuilder().build(
        cleared.snapshot(), ViewerContext("sandbox", Side.WHITE)
    )
    assert cleared_view["terrain"]["mud"] == []
    for _ in range(5):
        assert game.end_turn(game.snapshot().active).accepted
    expired = PlayerViewBuilder().build(game.snapshot(), ViewerContext("sandbox", Side.WHITE))
    assert expired["terrain"]["mud"] == []
