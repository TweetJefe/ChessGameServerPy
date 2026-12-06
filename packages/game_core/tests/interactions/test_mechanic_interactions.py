"""Whole-game reactions: public command traces and explicit saved-state controls."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.bolotnik.terrain import TERRAIN, MudCell, TerrainState
from mobachess_core.hero.clownganger.mechanic import CLOWN, ClownState, Illusion
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.lifecycle import LifecycleDependency, LifecyclePhase, ordered_hooks
from mobachess_core.hero.moleminer.mines import MINES, MineCell, MineState
from mobachess_core.hero.zeus.lightning import LIGHTNING
from mobachess_core.mechanic.spells import SPELLS, BorrowedAbility, SpellState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side
from support.legacy_heroes import legacy_ebisu_registry

W, B = Side.WHITE, Side.BLACK


def sq(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - ord("a"))


def piece(identity: int, side: Side, body: Body, square: str, hero: str | None = None) -> Piece:
    return Piece(identity, side, body, sq(square), hero)


def game(*pieces: Piece, mechanics: MechanicStates = MechanicStates(), turn: int = 1) -> Game:
    return Game.from_pieces(
        (piece(1, W, Body.KING, "a2"), piece(2, B, Body.KING, "h7"), *pieces),
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=mechanics,
        turn_number=turn,
        registry=legacy_ebisu_registry(),
    )


def by_id(match: Game, identity: int) -> Piece:
    return next(p for p in match.snapshot().pieces if p.id == identity)


def end_after_move(match: Game, side: Side, identity: int, target: str) -> None:
    assert match.move(side, identity, sq(target)).code == "SUCCESS"
    assert match.end_turn(side).code == "SUCCESS"


@pytest.mark.parametrize("source_dies", (False, True), ids=("expiry", "source_capture"))
def test_public_charged_illusion_dissolution_cleans_lightning(source_dies: bool) -> None:
    pieces = [
        replace(piece(3, W, Body.KNIGHT, "d4", "CLOWNGANGER"), ultimate_charge=1),
        piece(4, B, Body.ROOK, "g4", "ZEUS"),
    ]
    if source_dies:
        pieces.append(piece(5, B, Body.ROOK, "d8"))
    match = game(*pieces)
    assert match.cast(W, 3, "ILLUSION", sq("e4")).accepted
    fake = next(p for p in match.snapshot().pieces if p.hero_id == "ILLUSION")
    end_after_move(match, W, 1, "a1")
    assert match.cast(B, 4, "CHAIN_LIGHTNING", sq("e4")).accepted
    assert match.snapshot().mechanics.get(LIGHTNING).count(4, fake.id) == 1
    if source_dies:
        end_after_move(match, B, 5, "d4")
        assert by_id(match, 3).status is PieceStatus.CAPTURED
    else:
        end_after_move(match, B, 2, "g6")
        end_after_move(match, W, 1, "b1")
        end_after_move(match, B, 2, "g5")
        assert by_id(match, fake.id).status is PieceStatus.BOARD
        end_after_move(match, W, 1, "a1")
    assert by_id(match, fake.id).status is PieceStatus.DISSOLVED
    assert match.snapshot().mechanics.get(LIGHTNING).count(4, fake.id) == 0
    assert all(change.victim_id != fake.id for change in match.snapshot().economy.history)


@pytest.mark.parametrize("kind", ("MUD", "AMBUSH"))
def test_public_illusion_moves_onto_hostile_terrain_without_consuming_it_or_reward(
    kind: str,
) -> None:
    match = game(
        replace(piece(3, W, Body.KNIGHT, "d4", "CLOWNGANGER"), ultimate_charge=1),
        replace(
            piece(4, B, Body.KNIGHT, "b7" if kind == "MUD" else "f5", "BOLOTNIK"),
            ultimate_charge=0 if kind == "MUD" else 2,
        ),
    )
    assert match.cast(W, 3, "ILLUSION", sq("e4")).accepted
    fake = next(p for p in match.snapshot().pieces if p.hero_id == "ILLUSION")
    end_after_move(match, W, 1, "a1")
    assert match.cast(B, 4, kind, sq("f6") if kind == "MUD" else None).accepted
    end_after_move(match, B, 2, "g6")
    before = match.snapshot()
    landing = sq("f6" if kind == "MUD" else "g5")
    assert match.move(W, fake.id, landing).accepted
    after = match.snapshot()
    assert by_id(match, fake.id).position == landing
    assert after.mechanics.get(TERRAIN) == before.mechanics.get(TERRAIN)
    assert after.economy == before.economy
    assert by_id(match, 4).ultimate_charge == 0
    assert after.mechanics.get(CLOWN).illusions[0].extended


@pytest.mark.parametrize("kind", ("MUD", "AMBUSH"))
@pytest.mark.parametrize("friendly", (False, True))
def test_saved_illusion_can_occupy_mud_and_ambush_without_rewards(
    kind: str, friendly: bool
) -> None:
    # Saved-state control also covers the AMBUSH boundary, with clear knight legs.
    owner = piece(5, W if friendly else B, Body.KNIGHT, "g6", "BOLOTNIK")
    squares = (sq("h6"),) if kind == "MUD" else tuple(sq(s) for s in ("f6", "g6", "h6"))
    if kind == "AMBUSH":
        owner = replace(owner, position=None, status=PieceStatus.HIDDEN_BOG)
    terrain = TerrainState(tuple((s, MudCell(5, kind, 7 if kind == "MUD" else 0)) for s in squares))
    mechanics = (
        MechanicStates()
        .with_state(TERRAIN, terrain)
        .with_state(CLOWN, ClownState((Illusion(4, 3, sq("f5"), 1, 5),)))
    )
    match = game(
        piece(3, W, Body.KNIGHT, "d4", "CLOWNGANGER"),
        piece(4, W, Body.KNIGHT, "f5", "ILLUSION"),
        owner,
        mechanics=mechanics,
    )
    assert match.move(W, 4, sq("h6")).accepted
    snapshot = match.snapshot()
    assert by_id(match, 4).status is PieceStatus.BOARD
    assert by_id(match, 4).position == sq("h6")
    assert snapshot.mechanics.get(TERRAIN) == terrain
    assert not snapshot.economy.history
    assert snapshot.mechanics.get(CLOWN).illusions[0].extended is (not friendly)
    assert by_id(match, 5) == owner


@pytest.mark.parametrize("kind", ("MUD", "AMBUSH"))
def test_hostile_terrain_still_captures_real_knight_once(kind: str) -> None:
    owner = piece(5, B, Body.KNIGHT, "g6", "BOLOTNIK")
    squares = (sq("h6"),) if kind == "MUD" else tuple(sq(s) for s in ("f6", "g6", "h6"))
    if kind == "AMBUSH":
        owner = replace(owner, position=None, status=PieceStatus.HIDDEN_BOG)
    terrain = TerrainState(tuple((s, MudCell(5, kind, 7 if kind == "MUD" else 0)) for s in squares))
    match = game(
        piece(4, W, Body.KNIGHT, "f5"),
        owner,
        mechanics=MechanicStates().with_state(TERRAIN, terrain),
    )
    assert match.move(W, 4, sq("h6")).accepted
    snapshot = match.snapshot()
    assert by_id(match, 4).status is PieceStatus.CAPTURED
    assert not snapshot.mechanics.get(TERRAIN).cells
    assert len(snapshot.economy.history) == 1
    assert snapshot.economy.black_halves == 6
    assert by_id(match, 5).ultimate_charge == 1
    if kind == "AMBUSH":
        assert by_id(match, 5).position == sq("h6")


def test_borrowed_swallow_releases_ally_after_ginseng_death_and_rewards_once() -> None:
    mechanics = MechanicStates().with_state(
        SPELLS, SpellState(borrowed=((3, BorrowedAbility("SWALLOW", 5, 1)),))
    )
    match = game(
        replace(piece(3, W, Body.BISHOP, "d4", "GINSENG"), cooldown=2, ultimate_charge=1),
        piece(4, W, Body.KNIGHT, "e4"),
        piece(5, B, Body.ROOK, "b7", "PUDGE"),
        piece(6, B, Body.ROOK, "d8"),
        mechanics=mechanics,
        turn=3,
    )
    assert match.cast(W, 3, "SWALLOW", sq("e4"), borrowed=True).accepted
    assert by_id(match, 3).cooldown == 2 and by_id(match, 3).ultimate_charge == 1
    assert by_id(match, 4).status is PieceStatus.SWALLOWED
    end_after_move(match, W, 1, "a1")
    assert match.move(B, 6, sq("d4")).accepted
    assert by_id(match, 3).status is PieceStatus.CAPTURED
    assert by_id(match, 3).stored_piece_id is None
    assert by_id(match, 4).position == sq("d4")
    assert by_id(match, 6).status is PieceStatus.CAPTURED
    assert [(g.actor_id, g.victim_id) for g in match.snapshot().economy.history] == [(6, 3), (4, 6)]


def test_phoenix_dies_entering_mine_before_return_passive() -> None:
    match = game(
        piece(3, W, Body.KNIGHT, "d4", "PHOENIX"),
        piece(4, B, Body.PAWN, "f5"),
        piece(5, B, Body.PAWN, "b7", "MOLEMINER"),
        mechanics=MechanicStates().with_state(MINES, MineState(((sq("f5"), MineCell(5, 1)),))),
    )
    assert match.move(W, 3, sq("f5")).accepted
    assert by_id(match, 3).status is PieceStatus.CAPTURED
    assert by_id(match, 4).status is PieceStatus.CAPTURED
    snapshot = match.snapshot()
    assert not snapshot.mechanics.get(MINES).cells
    assert len(snapshot.mechanics.get(MINES).triggers) == 1
    assert len(snapshot.economy.history) == 2
    assert not any(e.effect_type == "phoenix.return" for e in snapshot.events)
    assert not match.cast(W, 3, "phoenix.rebirth").accepted
    assert match.snapshot() == snapshot


def first(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    return HeroEffect()


def second(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    return HeroEffect()


def third(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    return HeroEffect()


def test_lifecycle_dependencies_are_phase_specific_and_optional() -> None:
    edges = (LifecycleDependency(first, second, frozenset((LifecyclePhase.SETTLED,))),)
    assert ordered_hooks((second, third, first), edges, LifecyclePhase.SETTLED) == (
        third,
        first,
        second,
    )
    assert ordered_hooks((second, third, first), edges, LifecyclePhase.BEGIN_TURN) == (
        second,
        third,
        first,
    )
    assert ordered_hooks((second, third), edges, LifecyclePhase.SETTLED) == (second, third)


def test_lifecycle_dependencies_reject_cycle() -> None:
    edges = tuple(
        LifecycleDependency(a, b, frozenset((LifecyclePhase.SETTLED,)))
        for a, b in ((first, second), (second, first))
    )
    with pytest.raises(ValueError, match="Cyclic lifecycle"):
        ordered_hooks((first, second), edges, LifecyclePhase.SETTLED)
