"""Ebisu cases grounded in PudgeHeroTest, PudgePreviewTest and MobaGameTest."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.ebisu.definition import definition
from mobachess_core.hero.ebisu.rules import EbisuRules
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side
from support.legacy_heroes import legacy_ebisu_registry

W, B = Side.WHITE, Side.BLACK


def p(i: int, side: Side, body: Body, square: str, **kwargs: object) -> Piece:
    return Piece(i, side, body, Position(int(square[1]) - 1, ord(square[0]) - 97), **kwargs)  # type: ignore[arg-type]


def square(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - 97)


def game(*pieces: Piece, active: Side = W) -> Game:
    return Game.from_pieces(
        (p(100, W, Body.KING, "a1"), p(101, B, Body.KING, "h8"), *pieces),
        active=active,
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )


def actor(g: Game, i: int = 1) -> Piece:
    return next(p for p in g.snapshot().pieces if p.id == i)


def test_hook_cost_queries_and_one_ability_budget() -> None:
    g = game(p(1, W, Body.ROOK, "d4", hero_id="PUDGE"), p(2, B, Body.BISHOP, "g7"))
    before = g.snapshot()
    assert square("g7") in g.ability_targets(W, 1, "HOOK")
    assert g.ability_availability(W, 1, "HOOK").accepted
    assert g.snapshot() == before
    assert g.cast(W, 1, "HOOK", square("g7")).accepted
    assert actor(g, 2).position == square("e5")
    assert actor(g).cooldown == 2
    assert not g.snapshot().move_used and g.snapshot().ability_used
    assert g.end_turn(W).code == "MOVE_REQUIRED"
    assert g.cast(W, 1, "HOOK", square("e5")).code == "ABILITY_ALREADY_USED"
    assert before.pieces != g.snapshot().pieces


@pytest.mark.parametrize(
    ("target", "code"),
    [
        ("h4", "ABILITY_OUT_OF_RANGE"),
        ("f5", "ABILITY_OUT_OF_RANGE"),
        ("h8", "KING_IMMUNE"),
        ("d4", "INVALID_ABILITY_TARGET"),
    ],
)
def test_hook_rejections_rollback(target: str, code: str) -> None:
    g = game(
        p(1, W, Body.ROOK, "d4", hero_id="PUDGE"),
        p(2, B, Body.BISHOP, "h4"),
        p(3, B, Body.PAWN, "f5"),
    )
    before = g.snapshot()
    assert g.cast(W, 1, "HOOK", square(target)).code == code
    assert g.snapshot() == before


def test_swallow_preserves_cooldown_and_priority() -> None:
    g = game(
        p(1, W, Body.ROOK, "d4", hero_id="PUDGE", ultimate_charge=2, cooldown=2),
        p(2, W, Body.PAWN, "e5"),
    )
    assert g.cast(W, 1, "SWALLOW", square("e5")).accepted
    assert actor(g).cooldown == 2 and actor(g).ultimate_charge == 0
    assert actor(g).stored_piece_id == 2
    assert actor(g, 2).position is None and actor(g, 2).status is PieceStatus.SWALLOWED
    states = g.snapshot().pieces
    g = Game.from_pieces(states, clock=lambda: 0, registry=legacy_ebisu_registry())
    assert g.ability_availability(W, 1, "SWALLOW").code == "ALREADY_SWALLOWED"
    assert g.ability_availability(W, 1, "HOOK").code == "ABILITY_COOLDOWN"


def test_swallow_release_rewards_both_sides_and_clears_storage() -> None:
    passenger = p(2, B, Body.ROOK, "d5", hero_id="PUDGE")
    passenger = replace(passenger, position=None, status=PieceStatus.SWALLOWED)
    g = game(
        p(1, B, Body.ROOK, "d4", hero_id="PUDGE", stored_piece_id=2),
        passenger,
        p(3, W, Body.ROOK, "d1", hero_id="PUDGE"),
    )
    assert g.move(W, 3, square("d4")).accepted
    assert actor(g).status is PieceStatus.CAPTURED and actor(g).stored_piece_id is None
    assert actor(g, 2).position == square("d4") and actor(g, 2).ultimate_charge == 1
    assert actor(g, 3).status is PieceStatus.CAPTURED and actor(g, 3).ultimate_charge == 1
    assert g.snapshot().white_halves == 10 and g.snapshot().black_halves == 10
    assert any(e.kind == "COUNTER_CAPTURE" for e in g.snapshot().events)


def test_king_cannot_capture_loaded_hero_and_rollback() -> None:
    hidden = replace(p(2, B, Body.PAWN, "b2"), position=None, status=PieceStatus.SWALLOWED)
    g = game(p(1, B, Body.ROOK, "b2", hero_id="PUDGE", stored_piece_id=2), hidden)
    before = g.snapshot()
    assert g.move(W, 100, square("b2")).code == "KING_IN_CHECK"
    assert g.snapshot() == before


def test_nested_release_chain_is_atomic() -> None:
    x = p(2, B, Body.ROOK, "d4", hero_id="PUDGE", stored_piece_id=4)
    x = replace(x, position=None, status=PieceStatus.SWALLOWED)
    z = replace(p(4, B, Body.PAWN, "d4"), position=None, status=PieceStatus.SWALLOWED)
    y = replace(p(5, W, Body.PAWN, "d1"), position=None, status=PieceStatus.SWALLOWED)
    g = game(
        p(1, B, Body.ROOK, "d4", hero_id="PUDGE", stored_piece_id=2),
        x,
        z,
        p(3, W, Body.ROOK, "d1", hero_id="PUDGE", stored_piece_id=5),
        y,
    )
    assert g.move(W, 3, square("d4")).accepted
    assert actor(g, 5).status is PieceStatus.CAPTURED
    assert actor(g, 4).status is PieceStatus.BOARD
    assert g.snapshot().white_halves == 20 and g.snapshot().black_halves == 12


def test_cooldown_decrements_swallowed_on_own_begin_turn() -> None:
    hidden = replace(
        p(2, W, Body.ROOK, "d4", hero_id="PUDGE", cooldown=2),
        position=None,
        status=PieceStatus.SWALLOWED,
    )
    g = game(
        p(1, W, Body.ROOK, "d4", hero_id="PUDGE", stored_piece_id=2),
        hidden,
        p(3, B, Body.PAWN, "a7"),
        active=B,
    )
    assert g.move(B, 3, square("a6")).accepted
    assert g.end_turn(B).accepted
    assert actor(g, 2).cooldown == 1


def test_custom_rules_are_used_and_invalid_assignment_rejected() -> None:
    registry = HeroRegistry((definition(EbisuRules(0, 0, False, False)),))
    g = Game.from_pieces(
        (
            p(1, W, Body.ROOK, "d4", hero_id="PUDGE"),
            p(2, W, Body.PAWN, "e5"),
            p(100, W, Body.KING, "a1"),
            p(101, B, Body.KING, "h8"),
        ),
        registry=registry,
        clock=lambda: 0,
    )
    assert g.cast(W, 1, "SWALLOW", square("e5")).code == "ABILITY_OUT_OF_RANGE"
    with pytest.raises(ValueError):
        Game(hero_assignments={square("e1"): "PUDGE"}, clock=lambda: 0)


def test_blocked_hook_and_invalid_destination_are_atomic() -> None:
    g = game(
        p(1, W, Body.ROOK, "d4", hero_id="PUDGE"),
        p(2, B, Body.BISHOP, "g7"),
        p(3, W, Body.PAWN, "e5"),
    )
    before = g.snapshot()
    assert g.cast(W, 1, "HOOK", square("g7")).code == "ABILITY_BLOCKED"
    assert g.cast(W, 1, "HOOK", square("e5"), square("f6")).code == "INVALID_ABILITY_TARGET"
    assert g.snapshot() == before


def test_adjacent_hook_spends_cost_without_capture_and_prioritizes_availability() -> None:
    g = game(p(1, W, Body.ROOK, "d4", hero_id="PUDGE"), p(2, B, Body.PAWN, "e5"))
    assert g.cast(W, 1, "HOOK", square("e5")).accepted
    assert actor(g, 2).position == square("e5")
    assert actor(g).cooldown == 2
    assert g.snapshot().white_halves == 0
    g = Game.from_pieces(g.snapshot().pieces, clock=lambda: 0, registry=legacy_ebisu_registry())
    before = g.snapshot()
    assert g.cast(W, 1, "HOOK", Position(-1, -1)).code == "ABILITY_COOLDOWN"
    assert g.snapshot() == before


def test_hero_contracts_defensively_copy_collections() -> None:
    from mobachess_core.hero.definition import HeroDefinition
    from mobachess_core.hero.ebisu.definition import DEFINITION
    from mobachess_core.hero.effect import HeroEffect

    abilities = list(DEFINITION.abilities)
    bodies = set(DEFINITION.supported_bodies)
    callbacks = list(DEFINITION.capture_reactions)
    copied = HeroDefinition("PUDGE", "Ebisu", bodies, abilities, DEFINITION.behavior, callbacks)  # type: ignore[arg-type]
    registry = HeroRegistry((copied,))
    abilities.clear()
    bodies.clear()
    callbacks.clear()
    assert copied.abilities == DEFINITION.abilities
    assert copied.supported_bodies == DEFINITION.supported_bodies
    assert registry.capture_reactions == DEFINITION.capture_reactions
    updates = [p(1, W, Body.ROOK, "d4")]
    effect = HeroEffect(updates=updates)  # type: ignore[arg-type]
    updates.clear()
    assert len(effect.updates) == 1


@pytest.mark.parametrize(
    "invalid",
    [
        p(0, W, Body.ROOK, "d4"),
        Piece(1, W, Body.ROOK, Position(-1, 0)),
        Piece(1, W, Body.ROOK, Position(0, 8)),
        p(1, W, Body.ROOK, "d4", cooldown=-1),
        p(1, W, Body.ROOK, "d4", ultimate_charge=-1),
        p(1, W, Body.ROOK, "a1"),
        p(1, W, Body.KING, "d4"),
    ],
)
def test_from_pieces_rejects_invalid_structure(invalid: Piece) -> None:
    with pytest.raises(ValueError):
        game(invalid)


def test_from_pieces_requires_kings_unique_ids_and_valid_active_side() -> None:
    kings = (p(100, W, Body.KING, "a1"), p(101, B, Body.KING, "h8"))
    with pytest.raises(ValueError):
        Game.from_pieces(kings[:1], clock=lambda: 0, registry=legacy_ebisu_registry())
    with pytest.raises(ValueError):
        Game.from_pieces(
            (*kings, p(100, W, Body.ROOK, "d4")), clock=lambda: 0, registry=legacy_ebisu_registry()
        )
    with pytest.raises(ValueError):
        Game.from_pieces(kings, active="WHITE", clock=lambda: 0, registry=legacy_ebisu_registry())  # type: ignore[arg-type]


def test_direct_hero_preview_does_not_require_game_kings() -> None:
    from mobachess_core.hero.ability import AbilityRequest
    from mobachess_core.hero.ebisu.definition import DEFINITION

    pieces = {1: p(1, W, Body.ROOK, "d4", hero_id="PUDGE"), 2: p(2, B, Body.PAWN, "f4")}
    from mobachess_core.hero.context import HeroActionContext

    effect = DEFINITION.behavior.preview(
        HeroActionContext(pieces), AbilityRequest(1, "HOOK", square("f4"))
    )
    assert effect.code == "SUCCESS"
    assert effect.updates[0].position == square("e4")


def test_from_pieces_snapshot_exposes_explicit_rights_and_ep() -> None:
    pieces = (
        p(1, W, Body.KING, "e1"),
        p(2, W, Body.ROOK, "h1"),
        p(3, B, Body.KING, "e8"),
        p(4, B, Body.PAWN, "d5"),
    )
    rights = frozenset(((W, True),))
    g = Game.from_pieces(
        pieces,
        castling_rights=rights,
        en_passant_target=square("d6"),
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )
    before = g.snapshot()
    assert before.castling_rights == rights
    assert before.en_passant_target == square("d6")
    assert g.snapshot() == before
    assert (
        Game.from_pieces(
            pieces, castling_rights=frozenset(), clock=lambda: 0, registry=legacy_ebisu_registry()
        )
        .snapshot()
        .castling_rights
        == frozenset()
    )


@pytest.mark.parametrize("ep", [Position(-1, 0), Position(3, 3), square("c6"), square("d3")])
def test_from_pieces_rejects_invalid_en_passant_metadata(ep: Position) -> None:
    pieces = (p(100, W, Body.KING, "a1"), p(101, B, Body.KING, "h8"), p(1, B, Body.PAWN, "d5"))
    with pytest.raises(ValueError):
        Game.from_pieces(
            pieces, en_passant_target=ep, clock=lambda: 0, registry=legacy_ebisu_registry()
        )


@pytest.mark.parametrize(
    "rights",
    [frozenset(((W, True),)), frozenset((("WHITE", True),)), frozenset(((W, 1),)), {(W, True)}],
)
def test_from_pieces_rejects_invalid_castling_metadata(rights: object) -> None:
    pieces = (p(100, W, Body.KING, "a1"), p(101, B, Body.KING, "h8"))
    with pytest.raises(ValueError):
        Game.from_pieces(
            pieces, castling_rights=rights, clock=lambda: 0, registry=legacy_ebisu_registry()
        )  # type: ignore[arg-type]
