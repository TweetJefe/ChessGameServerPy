from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.bolotnik.terrain import TERRAIN, MudCell, TerrainState
from mobachess_core.hero.faun.mechanic import FAUN, FaunState, Invisibility
from mobachess_core.items.state import ITEMS, BoardItem, EquippedItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def sq(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - 97)


def unit(i: int, side: Side, body: Body, name: str, hero: str | None = None) -> Piece:
    return Piece(i, side, body, sq(name), hero)


def match(
    *actors: Piece,
    items: ItemState,
    white_king: str = "a1",
    mechanics: MechanicStates = MechanicStates(),
) -> Game:
    return Game.from_pieces(
        (unit(1, W, Body.KING, white_king), unit(2, B, Body.KING, "h8"), *actors),
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=mechanics.with_state(ITEMS, items),
    )


@pytest.mark.parametrize("owner", (W, B))
def test_branch_blocks_landing_path_and_summons_but_knights_can_jump(owner: Side) -> None:
    items = ItemState(
        branches=(BoardItem(owner, sq("c4"), 3),), inventory=(EquippedItem(3, 0, "POCKET_WARRIOR"),)
    )
    for body, blocked in ((Body.ROOK, "c5"), (Body.PAWN, "c4")):
        m = match(unit(3, W, body, "c3"), items=items)
        assert not m.move(W, 3, sq(blocked)).accepted
        assert sq("c4") not in m.visible_item_targets(W, 3, 0)
        assert not m.use_item(W, 3, 0, sq("c4")).accepted
    m = match(unit(3, W, Body.KNIGHT, "c3"), items=items)
    assert sq("d5") in m.legal_moves(W, 3)
    assert m.move(W, 3, sq("d5")).accepted


def test_expiring_enemy_branch_cannot_leave_own_king_in_check_at_handoff() -> None:
    m = Game.from_pieces(
        (
            unit(1, W, Body.KING, "a1"),
            unit(2, B, Body.KING, "h8"),
            unit(3, B, Body.ROOK, "a8"),
            unit(4, W, Body.ROOK, "c4"),
        ),
        turn_number=3,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates().with_state(
            ITEMS, ItemState(branches=(BoardItem(B, sq("a2"), 4),))
        ),
    )
    before = m.snapshot()
    assert not m.move(W, 4, sq("d4")).accepted
    assert m.snapshot() == before
    assert m.move(W, 1, sq("b1")).accepted and m.end_turn(W).accepted
    assert not m.snapshot().mechanics.get(ITEMS).branches


def test_branch_cannot_shield_a_king_from_a_knight_jump() -> None:
    m = match(
        unit(3, B, Body.KNIGHT, "c3"),
        white_king="e4",
        items=ItemState(branches=(BoardItem(W, sq("d3"), 3),)),
    )
    assert m._in_check(m._context(), W)


@pytest.mark.parametrize(
    "hero,body,ability,source,target",
    [
        ("LUMESHARD", Body.BISHOP, "TELEPORT", "c3", "d4"),
        ("SHIVA", Body.ROOK, "shiva.lotus", "c3", "d4"),
    ],
)
def test_branch_blocks_spells_landing_or_creating_piece_on_it(
    hero: str, body: Body, ability: str, source: str, target: str
) -> None:
    actor = unit(3, W, body, source, hero)
    m = match(actor, items=ItemState(branches=(BoardItem(B, sq(target), 3),), roots=frozenset({3})))
    before = m.snapshot()
    assert not m.cast(W, 3, ability, sq(target)).accepted
    assert m.snapshot() == before
    assert sq(target) not in m.visible_ability_targets(W, 3, ability)


def test_summoned_pawn_triggers_enemy_mud_on_its_square() -> None:
    mud = TerrainState(((sq("d4"), MudCell(4, "MUD", 5)),))
    m = match(
        unit(3, W, Body.ROOK, "c3"),
        unit(4, B, Body.KNIGHT, "f5", "BOLOTNIK"),
        mechanics=MechanicStates().with_state(TERRAIN, mud),
        items=ItemState(inventory=(EquippedItem(3, 0, "POCKET_WARRIOR"),)),
    )
    assert m.use_item(W, 3, 0, sq("d4")).accepted
    board = {p.id: p for p in m.snapshot().pieces}
    assert board[4].position == sq("d4") and board[5].position is None


def test_spear_stops_before_a_branch() -> None:
    m = match(
        unit(3, W, Body.BISHOP, "c3", "ARES"),
        unit(4, B, Body.PAWN, "e3"),
        items=ItemState(branches=(BoardItem(B, sq("d3"), 3),)),
    )
    assert m.cast(W, 3, "SPEAR", sq("f3")).accepted
    assert next(p for p in m.snapshot().pieces if p.id == 4).position == sq("e3")


def test_sight_reveals_exactly_three_cells_in_projected_queries_and_hides_again() -> None:
    faun = unit(3, B, Body.KNIGHT, "e5", "FAUN")
    concealed = MechanicStates().with_state(FAUN, FaunState(invisible=((3, Invisibility(1, 10)),)))
    active = ItemState(sights=(BoardItem(W, sq("b2"), 3),))
    for position, expected in (("e5", True), ("f6", False)):
        m = match(replace(faun, position=sq(position)), items=active, mechanics=concealed)
        assert (sq(position) in m._visible_query(W)._context().board) is expected
    m = match(faun, items=active, mechanics=concealed)
    assert m.move(W, 1, sq("b1")).accepted and m.end_turn(W).accepted
    assert m.move(B, 2, sq("g8")).accepted and m.end_turn(B).accepted
    assert sq("e5") not in m._visible_query(W)._context().board


def test_hidden_and_absent_sight_return_same_response_for_every_attacker() -> None:
    m = match(
        replace(unit(3, W, Body.ROOK, "d2"), blind_turns=1),
        items=ItemState(sights=(BoardItem(B, sq("d3"), 7),)),
    )
    for i in (1, 2, 3, 99):
        assert m.destroy_sight(W, i, sq("d3")) == m.destroy_sight(W, i, sq("e3"))


def test_sight_targets_are_pure_visible_stationary_attacks_even_under_a_piece():
    m = match(
        unit(3, W, Body.ROOK, "c3"),
        unit(4, W, Body.PAWN, "d3"),
        items=ItemState(
            sights=(BoardItem(W, sq("c3"), 7), BoardItem(B, sq("d3"), 7), BoardItem(B, sq("g3"), 7))
        ),
    )
    before = m.export_state()
    assert m.visible_sight_targets(W, 3) == (sq("d3"),)
    assert m.visible_sight_targets(B, 3) == ()
    assert m.visible_sight_targets(W, 4) == ()
    assert m.visible_sight_targets(W, True) == ()
    assert m.export_state() == before
    assert m.destroy_sight(W, 3, sq("d3")).accepted
    assert next(p for p in m.snapshot().pieces if p.id == 3).position == sq("c3")
    assert next(p for p in m.snapshot().pieces if p.id == 4).position == sq("d3")
    assert m.snapshot().move_used
    assert m.visible_sight_targets(W, 3) == ()


def test_sight_query_never_exposes_unrevealed_sights_or_accepts_disabled_attackers():
    hidden = match(
        unit(3, W, Body.ROOK, "c3"), items=ItemState(sights=(BoardItem(B, sq("d3"), 7),))
    )
    absent = match(unit(3, W, Body.ROOK, "c3"), items=ItemState())
    assert hidden.visible_sight_targets(W, 3) == absent.visible_sight_targets(W, 3) == ()
    for fields in ({"blind_turns": 1}, {"stunned_through_turn": 3}, {"potted": True}):
        m = match(
            replace(unit(3, W, Body.ROOK, "c3"), **fields),
            items=ItemState(sights=(BoardItem(W, sq("c3"), 7), BoardItem(B, sq("d3"), 7))),
        )
        before = m.export_state()
        assert m.visible_sight_targets(W, 3) == ()
        assert m.export_state() == before
