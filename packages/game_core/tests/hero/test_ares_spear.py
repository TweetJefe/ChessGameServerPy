"""Ares pins enemies against pieces and solid ground obstacles up to the spear's range."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.ares.definition import definition
from mobachess_core.hero.ares.rules import AresRules
from mobachess_core.hero.bolotnik.terrain import TERRAIN, MudCell, TerrainState
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.leshy.mechanic import LESHY, LeshyState, Tree, Vine
from mobachess_core.hero.moleminer.mines import MINES, MineCell, MineState
from mobachess_core.hero.phoenix.mechanic import PHOENIX, Incubation, PhoenixState
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.items.state import ITEMS, BoardItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.state.models import Body, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def sq(name):
    return Position(int(name[1]) - 1, ord(name[0]) - ord("a"))


def game(
    *others, start="c4", enemy="d4", black_king="h8", mechanics=MechanicStates(), registry=None
):
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, sq("a1")),
            Piece(2, B, Body.KING, sq(black_king)),
            Piece(3, W, Body.BISHOP, sq(start), "ARES"),
            Piece(4, B, Body.PAWN, sq(enemy)),
            *others,
        ),
        clock=lambda: 0,
        mechanics=mechanics,
        registry=registry,
        castling_rights=frozenset(),
    )


def cast(match, direction="f4"):
    result = match.cast(W, 3, "SPEAR", sq(direction))
    assert result.accepted, result.code
    return {p.id: p for p in match.snapshot().pieces}


@pytest.mark.parametrize("kind", ["piece", "pot", "tree", "box", "egg", "lotus", "branch", "vine"])
@pytest.mark.parametrize("owner", [W, B])
def test_enemy_stuns_against_obstacle_of_either_side(kind, owner):
    obstacle = sq("f4")
    pieces = []
    mechanics = MechanicStates()
    blocker = Piece(5, owner, Body.PAWN, obstacle)
    if kind == "branch":
        mechanics = mechanics.with_state(
            ITEMS, ItemState(branches=(BoardItem(owner, obstacle, 5),))
        )
    elif kind == "vine":
        pieces.append(Piece(6, owner, Body.PAWN, sq("b3"), "LESHY"))
        mechanics = mechanics.with_state(LESHY, LeshyState(vines=(Vine(6, 1, 5, (obstacle,)),)))
    else:
        if kind == "pot":
            blocker = replace(blocker, potted=True)
        elif kind == "box":
            blocker = replace(blocker, boxed_through_turn=5)
        elif kind == "tree":
            pieces.append(Piece(6, owner.opponent, Body.PAWN, sq("b3"), "LESHY"))
            mechanics = mechanics.with_state(LESHY, LeshyState(trees=(Tree(6, 5, 1, 5, obstacle),)))
        elif kind == "egg":
            blocker = replace(blocker, body=Body.EGG, hero_id="PHOENIX")
            eggs = ((5, Incubation("PHOENIX", Body.KNIGHT, 5)),)
            mechanics = mechanics.with_state(PHOENIX, PhoenixState(eggs=eggs, shells=eggs))
        elif kind == "lotus":
            blocker = replace(blocker, body=Body.WARD)
        pieces.append(blocker)
    match = game(*pieces, mechanics=mechanics)
    board = cast(match)
    assert (board[4].position, board[4].stunned_through_turn) == (sq("e4"), 2)
    if 5 in board:
        assert board[5].position == obstacle
        assert board[5].stunned_through_turn == (2 if owner is B and kind != "pot" else 0)


@pytest.mark.parametrize("square", ["e4", "f4"])
@pytest.mark.parametrize("kind", ["mine", "sight"])
def test_mine_and_sight_do_not_pin_the_carried_piece(square, kind):
    cell = sq(square)
    marker = BoardItem(W, cell, 5)
    miner = Piece(5, W, Body.KNIGHT, sq("b3"), "MOLEMINER")
    mechanics = MechanicStates()
    if kind == "mine":
        mechanics = mechanics.with_state(MINES, MineState(((cell, MineCell(5, 1)),)))
    else:
        mechanics = mechanics.with_state(ITEMS, ItemState(sights=(marker,)))
    match = game(miner, mechanics=mechanics)
    board = cast(match)
    assert board[4].stunned_through_turn == 0
    assert all(e.kind != "STUN" for e in match.snapshot().events)
    if kind == "mine" and cell == sq("f4"):
        assert board[4].position is None
        assert match.snapshot().mechanics.get(MINES).triggers[-1].victim_id == 4
    else:
        assert board[4].position == sq("f4")


def test_hostile_mud_still_triggers_on_entry_before_a_solid_obstacle():
    owner = Piece(5, W, Body.KNIGHT, sq("b3"), "BOLOTNIK")
    mechanics = (
        MechanicStates()
        .with_state(TERRAIN, TerrainState(((sq("e4"), MudCell(5, "MUD", 5)),)))
        .with_state(ITEMS, ItemState(branches=(BoardItem(W, sq("f4"), 5),)))
    )
    match = game(owner, mechanics=mechanics)
    board = cast(match)
    assert board[4].position is None and board[5].position == sq("e4")
    assert all(e.kind != "STUN" for e in match.snapshot().events)


@pytest.mark.parametrize(
    ("start", "enemy", "direction", "landing"),
    [("c4", "d4", "d4", "f4"), ("f4", "g4", "g4", "h4"), ("d4", "e5", "e5", "f6")],
)
def test_edge_and_maximum_range_do_not_count_as_collisions(start, enemy, direction, landing):
    match = game(start=start, enemy=enemy)
    board = cast(match, direction)
    assert (board[4].position, board[4].stunned_through_turn) == (sq(landing), 0)


def test_second_immune_enemy_pins_the_carried_enemy_and_resists_stun():
    blocker = Piece(5, B, Body.ROOK, sq("f4"))
    match = game(
        blocker, mechanics=MechanicStates().with_state(ITEMS, ItemState(immunities=((5, 5),)))
    )
    board = cast(match)
    assert (board[4].position, board[4].stunned_through_turn) == (sq("e4"), 2)
    assert board[5].stunned_through_turn == 0


def test_second_king_pins_carried_enemy_but_remains_unstunned():
    match = game(start="e8", enemy="f8")
    board = cast(match, "h8")
    assert (board[4].position, board[4].stunned_through_turn) == (sq("g8"), 2)
    assert (board[2].position, board[2].stunned_through_turn) == (sq("h8"), 0)


def test_first_king_stops_spear_before_enemy():
    match = game(black_king="e4", enemy="f4")
    board = cast(match)
    assert (board[2].position, board[2].stunned_through_turn) == (sq("e4"), 0)
    assert (board[4].position, board[4].stunned_through_turn) == (sq("f4"), 0)


def test_four_own_turns_to_recast_spear():
    match = game()
    assert cast(match)[3].cooldown == 4
    for remaining in (3, 2, 1, 0):
        for side, identity, target in (
            (W, 1, "b1" if remaining % 2 else "a1"),
            (B, 2, "h7" if remaining % 2 else "h8"),
        ):
            assert match.move(side, identity, sq(target)).accepted
            assert match.end_turn(side).accepted
        assert next(p for p in match.snapshot().pieces if p.id == 3).cooldown == remaining
        assert match.ability_availability(W, 3, "SPEAR").code == (
            "ABILITY_COOLDOWN" if remaining else "SUCCESS"
        )


@pytest.mark.parametrize("kind", ["branch", "pot", "king"])
def test_archived_profile_keeps_old_cooldown_and_collision(kind):
    rules = AresRules(spear_cooldown=3, stun_on_ground_collision=False)
    archived = encode_value(rules)
    assert "stun_on_ground_collision" not in archived["value"]["fields"]
    assert decode_value(archived) == rules
    assert StateEncoder().encode(rules) == archived
    registry = HeroRegistry(
        tuple(definition(rules) if d.id == "ARES" else d for d in default_registry().definitions)
    )
    mechanics = MechanicStates()
    pieces = []
    if kind == "branch":
        mechanics = mechanics.with_state(ITEMS, ItemState(branches=(BoardItem(W, sq("f4"), 5),)))
    elif kind == "pot":
        pieces.append(Piece(5, B, Body.PAWN, sq("f4"), potted=True))
    match = game(
        *pieces, black_king="f4" if kind == "king" else "h8", mechanics=mechanics, registry=registry
    )
    board = cast(match)
    assert board[3].cooldown == 3
    assert (board[4].position, board[4].stunned_through_turn) == (sq("e4"), 0)
