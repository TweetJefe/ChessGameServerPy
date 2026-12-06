"""Публичный статус защиты без раскрытия скрытой фигуры и приватных ресурсов."""

from dataclasses import replace

from mobachess_core.core.game import Game
from mobachess_core.hero.faun.mechanic import FAUN, FaunState, Invisibility
from mobachess_core.items.state import ITEMS, EquippedItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext


def test_immunity_is_visible_to_both_players_only_while_active():
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, Side.WHITE, Body.KNIGHT, Position(3, 3), "FAUN"),
        ),
        clock=lambda: 0,
        mechanics=MechanicStates().with_state(
            ITEMS, ItemState(inventory=(EquippedItem(3, 0, "KINGS_IMMUNITY"),))
        ),
    )
    builder = PlayerViewBuilder()
    assert game.use_item(Side.WHITE, 3, 0).accepted
    snapshot = game.snapshot()
    for side in Side:
        view = builder.build(snapshot, ViewerContext(side.value, side))
        piece = next(p for p in view["pieces"] if p["id"] == 3)
        assert piece["magic_immune"] is True
        if side is Side.BLACK:
            assert piece["cooldown"] == piece["ultimate_charge"] == 0
    expired = snapshot.mechanics.get(ITEMS).expire(5)
    after = replace(
        snapshot, turn_number=5, mechanics=snapshot.mechanics.with_state(ITEMS, expired)
    )
    assert not next(
        p for p in builder.build(after, ViewerContext("bob", Side.BLACK))["pieces"] if p["id"] == 3
    )["magic_immune"]
    hidden = replace(
        snapshot,
        mechanics=snapshot.mechanics.with_state(
            FAUN, FaunState(invisible=((3, Invisibility(1, 7)),))
        ),
    )
    assert 3 not in {
        p["id"] for p in builder.build(hidden, ViewerContext("bob", Side.BLACK))["pieces"]
    }
