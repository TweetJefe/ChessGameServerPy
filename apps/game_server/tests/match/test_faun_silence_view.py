"""Немота тучки одинакова в проверке действий и публичном статусе фигуры."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.faun.mechanic import FAUN, Cloud, FaunState
from mobachess_core.items.state import ITEMS, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext


@pytest.mark.parametrize("side", list(Side))
@pytest.mark.parametrize("friendly", [False, True])
@pytest.mark.parametrize("immune", [False, True])
@pytest.mark.parametrize("source_alive", [False, True])
def test_cloud_only_silences_nonimmune_enemies(side, friendly, immune, source_alive):
    other = Side.BLACK if side is Side.WHITE else Side.WHITE
    source_side = side if friendly else other
    source = Piece(4, source_side, Body.KNIGHT, Position(5, 1), "FAUN")
    if not source_alive:
        source = replace(source, position=None, status=PieceStatus.CAPTURED)
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, side, Body.BISHOP, Position(3, 3), "GINSENG", starting_color=0),
            source,
        ),
        active=side,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates()
        .with_state(FAUN, FaunState(clouds=(Cloud(4, Position(3, 3), 1, 7),)))
        .with_state(ITEMS, ItemState(immunities=((3, 5),) if immune else ())),
    )
    expected = not friendly and not immune
    before = game.snapshot()
    assert game.ability_availability(side, 3, "DISPLACE").code == (
        "SILENCED" if expected else "SUCCESS"
    )
    for viewer in Side:
        view = PlayerViewBuilder().build(before, ViewerContext(viewer.value, viewer))
        assert next(p for p in view["pieces"] if p["id"] == 3)["silenced"] is expected
    result = game.cast(side, 3, "DISPLACE", Position(3, 3), Position(4, 3))
    assert result.code == ("SILENCED" if expected else "SUCCESS")
    if expected:
        assert game.snapshot() == before


@pytest.mark.parametrize("side", list(Side))
def test_faun_can_use_ultimate_inside_own_cloud(side):
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, side, Body.KNIGHT, Position(3, 3), "FAUN", ultimate_charge=2),
        ),
        active=side,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates().with_state(
            FAUN, FaunState(clouds=(Cloud(3, Position(3, 3), 1, 7),))
        ),
    )
    assert game.ability_availability(side, 3, "INVISIBILITY").code == "SUCCESS"
    assert game.cast(side, 3, "INVISIBILITY").accepted
    view = PlayerViewBuilder().build(game.snapshot(), ViewerContext("owner", side))
    assert not next(p for p in view["pieces"] if p["id"] == 3)["silenced"]
