"""Recipient query privacy and state invariants beside Java differential replay."""

from dataclasses import replace

import pytest
from mobachess_core.core.action_engine import ActionEngine, Context
from mobachess_core.core.game import Game
from mobachess_core.hero.bolotnik.definition import DEFINITION as BOLOTNIK
from mobachess_core.hero.bolotnik.terrain import TERRAIN, MudCell, TerrainState
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.faun.mechanic import FAUN, Cloud, FaunState, Invisibility, hidden_piece
from mobachess_core.hero.moleminer.definition import DEFINITION as MOLEMINER
from mobachess_core.hero.moleminer.mines import MINES, MineCell, MineState, visible_mines
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.zeus.lightning import LIGHTNING, LightningCharge, LightningState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side
from support.legacy_heroes import legacy_ebisu_registry

W, B = Side.WHITE, Side.BLACK


def square(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - 97)


def piece(i: int, side: Side, body: Body, name: str, hero: str | None = None) -> Piece:
    return Piece(i, side, body, square(name), hero_id=hero)


def game(
    *pieces: Piece,
    mechanics: MechanicStates = MechanicStates(),
    registry: HeroRegistry | None = None,
) -> Game:
    return Game.from_pieces(
        (piece(1, W, Body.KING, "a1"), piece(2, B, Body.KING, "h8"), *pieces),
        mechanics=mechanics,
        clock=lambda: 0,
        registry=registry,
    )


def concealed() -> MechanicStates:
    return MechanicStates().with_state(FAUN, FaunState(invisible=((4, Invisibility(1, 5)),)))


def test_hidden_blocker_does_not_change_recipient_move_queries() -> None:
    # Actual chess rules retain the piece; optimistic network hints see an empty ray.
    g = game(
        piece(3, W, Body.ROOK, "d1"), piece(4, B, Body.KNIGHT, "d4", "FAUN"), mechanics=concealed()
    )
    original = g.snapshot()
    assert square("d8") not in g.legal_moves(W, 3)
    assert square("d8") in g.visible_legal_moves(W, 3)
    assert g.snapshot() == original
    shifted = game(
        piece(3, W, Body.ROOK, "d1"), piece(4, B, Body.KNIGHT, "e4", "FAUN"), mechanics=concealed()
    )
    assert g.visible_legal_moves(W, 3) == shifted.visible_legal_moves(W, 3)


def test_hidden_blocker_does_not_change_recipient_ability_queries() -> None:
    g = game(
        piece(3, W, Body.ROOK, "d1", "PUDGE"),
        piece(4, B, Body.KNIGHT, "d2", "FAUN"),
        piece(5, B, Body.PAWN, "d4"),
        mechanics=concealed(),
    )
    original = g.snapshot()
    assert square("d4") not in g.ability_targets(W, 3, "HOOK")
    assert square("d4") in g.visible_ability_targets(W, 3, "HOOK")
    assert square("d2") not in g.visible_ability_targets(W, 3, "HOOK")
    assert g.snapshot() == original


def test_hidden_pawn_blocker_does_not_change_recipient_move_queries() -> None:
    g = game(
        piece(3, W, Body.PAWN, "d2"), piece(4, B, Body.KNIGHT, "d3", "FAUN"), mechanics=concealed()
    )
    assert square("d3") not in g.legal_moves(W, 3)
    assert square("d3") in g.visible_legal_moves(W, 3)


def test_hostile_mine_does_not_remove_king_hint_and_preview_is_pure() -> None:
    state = MechanicStates().with_state(MINES, MineState(((square("b1"), MineCell(4, 1)),)))
    g = game(piece(4, B, Body.PAWN, "a7", "MOLEMINER"), mechanics=state)
    original = g.snapshot()
    assert square("b1") not in g.legal_moves(W, 1)
    assert square("b1") in g.visible_legal_moves(W, 1)
    assert g.move(W, 1, square("b1")).code == "KING_IMMUNE"
    assert g.snapshot() == original


def test_hidden_charged_target_does_not_enable_visible_ultimate() -> None:
    state = concealed().with_state(LIGHTNING, LightningState((LightningCharge(3, 4, 1, 5),)))
    g = game(
        replace(piece(3, W, Body.ROOK, "d1", "ZEUS"), ultimate_charge=2),
        piece(4, B, Body.KNIGHT, "d4", "FAUN"),
        mechanics=state,
        registry=legacy_ebisu_registry(),
    )
    original = g.snapshot()
    assert g.ability_availability(W, 3, "THUNDERSTORM").accepted
    assert g.visible_ability_availability(W, 3, "THUNDERSTORM").code == "NO_CHARGED_TARGETS"
    assert g.snapshot() == original


def test_projection_helpers_use_explicit_viewer() -> None:
    pawn = piece(5, B, Body.PAWN, "a7", "MOLEMINER")
    faun = piece(4, B, Body.KNIGHT, "d4", "FAUN")
    state = concealed().with_state(MINES, MineState(((square("b1"), MineCell(5, 1)),)))
    context = HeroActionContext({4: faun, 5: pawn}, mechanics=state)
    assert hidden_piece(context, faun, W)
    assert not hidden_piece(context, faun, B)
    assert visible_mines(context, W) == ()
    assert visible_mines(context, B) == state.get(MINES).cells


@pytest.mark.parametrize("definitions", [(MOLEMINER, BOLOTNIK), (BOLOTNIK, MOLEMINER)])
def test_entry_order_is_independent_of_registration_order(definitions: tuple) -> None:
    # MineResolver is ordered before TerrainResolver in the Java mechanic graph.
    pieces = (
        piece(1, W, Body.KING, "a1"),
        piece(2, B, Body.KING, "h8"),
        piece(3, W, Body.PAWN, "a2", "MOLEMINER"),
        piece(4, W, Body.KNIGHT, "a3", "BOLOTNIK"),
        piece(5, B, Body.ROOK, "e8"),
    )
    state = (
        MechanicStates()
        .with_state(MINES, MineState(((square("e4"), MineCell(3, 1)),)))
        .with_state(TERRAIN, TerrainState(((square("e4"), MudCell(4, "MUD", 5)),)))
    )
    prepared = ActionEngine(HeroRegistry(definitions)).move(
        Context(pieces, frozenset(), None, state), B, 5, square("e4")
    )
    assert prepared.context is not None
    assert [event.kind for event in prepared.events] == ["MOVE", "MINE_TRIGGER", "MINE_CAPTURE"]
    assert prepared.context.mechanics.get(TERRAIN).cells == state.get(TERRAIN).cells
    assert next(p for p in prepared.context.pieces if p.id == 4).position == square("a3")


def test_invalid_hidden_bog_without_terrain_is_rejected() -> None:
    with pytest.raises(ValueError, match="Hidden hero differs"):
        game(
            replace(
                piece(3, W, Body.KNIGHT, "d4", "BOLOTNIK"),
                position=None,
                status=PieceStatus.HIDDEN_BOG,
            )
        )


def test_missing_cloud_source_is_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid cloud source"):
        game(
            mechanics=MechanicStates().with_state(FAUN, FaunState((Cloud(99, square("d4"), 1, 5),)))
        )


def test_mechanic_pairs_and_registered_hook_sequences_are_defensively_copied() -> None:
    pair = [square("d4"), MineCell(3, 1)]
    state = MineState([pair])  # type: ignore[arg-type]
    pair[0] = square("e4")  # type: ignore[assignment]
    assert state.cells[0][0] == square("d4")
    hooks = list(MOLEMINER.entry_hooks)
    definition = replace(MOLEMINER, entry_hooks=hooks)  # type: ignore[arg-type]
    hooks.clear()
    assert len(definition.entry_hooks) == 1
    assert default_registry().get("MOLEMINER") is MOLEMINER
