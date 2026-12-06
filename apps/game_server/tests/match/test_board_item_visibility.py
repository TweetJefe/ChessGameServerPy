"""Sight скрыт от получателя до раскрытия именно его клетки."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.items.state import ITEMS, BoardItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext


@pytest.mark.parametrize("distance", [0, 3, 4])
def test_sight_visibility_depends_on_reveal_at_its_square(distance):
    sight = BoardItem(Side.BLACK, Position(3, 3), 9)
    reveal = BoardItem(Side.WHITE, Position(3, 3 + distance), 3)
    branch = BoardItem(Side.BLACK, Position(2, 2), 3)
    match = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, Side.BLACK, Body.PAWN, sight.position),
        ),
        mechanics=MechanicStates().with_state(
            ITEMS, ItemState(sights=(sight, reveal), branches=(branch,))
        ),
        clock=lambda: 0,
    )
    builder = PlayerViewBuilder()
    snapshot = match.snapshot()
    owner = builder.build(snapshot, ViewerContext("bob", Side.BLACK))
    enemy = builder.build(snapshot, ViewerContext("alice", Side.WHITE))
    assert any(s["owner"] == "BLACK" for s in owner["items"]["sights"])
    assert any(s["owner"] == "BLACK" for s in enemy["items"]["sights"]) is (distance <= 3)
    assert len(enemy["items"]["branches"]) == len(owner["items"]["branches"]) == 1
    expired = snapshot.mechanics.get(ITEMS).expire(3)
    hidden_again = builder.build(
        replace(snapshot, turn_number=3, mechanics=snapshot.mechanics.with_state(ITEMS, expired)),
        ViewerContext("alice", Side.WHITE),
    )
    assert hidden_again["items"]["sights"] == []
    assert hidden_again["items"]["branches"] == []


@pytest.mark.parametrize("lotus", [False, True])
def test_sight_animation_metadata_only_marks_objects_dependent_on_sight(lotus):
    from mobachess_core.hero.faun.mechanic import FAUN, FaunState, Invisibility
    from mobachess_core.hero.moleminer.mines import MINES, MineCell, MineState
    from mobachess_core.hero.shiva.mechanic import SHIVA, Lotus, ShivaState

    match = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, Side.BLACK, Body.KNIGHT, Position(6, 6), "FAUN"),
        ),
        clock=lambda: 0,
    )
    snapshot = match.snapshot()
    mechanics = snapshot.mechanics.with_state(
        FAUN, FaunState(invisible=((3, Invisibility(1, 7)),))
    ).with_state(MINES, MineState(cells=((Position(5, 5), MineCell(3, 1)),)))
    enemy = BoardItem(Side.BLACK, Position(6, 6), 7)
    hidden = replace(snapshot, mechanics=mechanics.with_state(ITEMS, ItemState(sights=(enemy,))))
    builder = PlayerViewBuilder()
    viewer = ViewerContext("alice", Side.WHITE)
    assert 3 not in {p["id"] for p in builder.build(hidden, viewer)["pieces"]}
    assert builder.build(hidden, viewer)["items"]["sights"] == []
    assert builder.build(hidden, viewer)["terrain"]["mines"] == []
    mechanics = mechanics.with_state(
        ITEMS,
        ItemState(
            sights=(
                BoardItem(Side.WHITE, Position(3, 3), 7),
                enemy,
            )
        ),
    )
    if lotus:
        # A projection probe does not alter game state or require creating another match.
        mechanics = mechanics.with_state(
            SHIVA, ShivaState(lotuses=(Lotus(1, 2, 1, 7, 3, Position(3, 3)),))
        )
    revealed = replace(snapshot, mechanics=mechanics)
    view = builder.build(revealed, viewer)
    piece = next(p for p in view["pieces"] if p["id"] == 3)
    assert piece["invisible"] and piece["revealed_by_sight"] is (not lotus)
    sight = next(s for s in view["items"]["sights"] if s["owner"] == "BLACK")
    assert sight["revealed_by_sight"] is (not lotus)
    mine = view["terrain"]["mines"][0]
    assert mine["revealed"] and mine["revealed_by_sight"] is (not lotus)
    assert revealed.mechanics is mechanics
    assert len(mechanics.get(ITEMS).sights) == 2
