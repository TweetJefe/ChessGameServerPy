"""Cross-mechanic boundary and atomicity cases grounded in the Java lifecycle."""

from collections.abc import Callable
from dataclasses import FrozenInstanceError, replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, BountyMark, GoldChange, GoldState
from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.ebisu.definition import DEFINITION as EBISU
from mobachess_core.hero.lumeshard.definition import definition as lumeshard_definition
from mobachess_core.hero.lumeshard.lumeshard import LumeshardHero
from mobachess_core.hero.lumeshard.rules import LumeshardRules
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side
from support.legacy_heroes import legacy_ebisu_registry

W, B = Side.WHITE, Side.BLACK


def square(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - 97)


def piece(i: int, side: Side, body: Body, name: str, **kwargs: object) -> Piece:
    return Piece(i, side, body, square(name), **kwargs)  # type: ignore[arg-type]


def states(game: Game) -> dict[int, Piece]:
    return {p.id: p for p in game.snapshot().pieces}


def test_swallowed_blindness_ticks_on_owners_end_and_cooldown_on_begin() -> None:
    hidden = Piece(
        4,
        W,
        Body.BISHOP,
        None,
        "LUMESHARD",
        cooldown=3,
        status=PieceStatus.SWALLOWED,
        blind_turns=2,
        starting_color=0,
    )
    game = Game.from_pieces(
        (
            piece(1, W, Body.KING, "a1"),
            piece(2, B, Body.KING, "h8"),
            piece(3, W, Body.ROOK, "d4", hero_id="PUDGE", stored_piece_id=4),
            hidden,
        ),
        clock=lambda: 0,
        registry=HeroRegistry((EBISU, lumeshard_definition(LumeshardRules(blindness_turns=2)))),
    )
    assert game.move(W, 3, square("d5")).accepted
    assert game.end_turn(W).accepted
    assert (states(game)[4].blind_turns, states(game)[4].cooldown) == (1, 3)
    assert game.move(B, 2, square("g8")).accepted
    assert game.end_turn(B).accepted
    assert (states(game)[4].blind_turns, states(game)[4].cooldown) == (1, 2)
    assert hidden.blind_turns == 2


def test_failed_targetless_steal_preserves_ledger_charge_and_budget() -> None:
    mechanics = MechanicStates().with_state(GOLD, GoldState(black_halves=3))
    game = Game.from_pieces(
        (
            piece(1, W, Body.KING, "h8"),
            piece(2, B, Body.KING, "f7"),
            piece(3, B, Body.BISHOP, "g6"),
            piece(4, W, Body.PAWN, "h7", hero_id="BOUNTY_CROW", ultimate_charge=2),
        ),
        mechanics=mechanics,
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )
    before = game.snapshot()
    assert game.cast(W, 4, "STEAL").code == "NO_MOVE_AFTER_ABILITY"
    assert game.snapshot() == before
    assert game.snapshot().economy is mechanics.get(GOLD)


def test_stun_expiry_requires_remaining_laser_before_end_turn() -> None:
    game = Game.from_pieces(
        (
            piece(1, W, Body.KING, "a1"),
            piece(2, B, Body.KING, "h8"),
            piece(3, B, Body.ROOK, "a8", stunned_through_turn=1),
            piece(4, W, Body.BISHOP, "b5", hero_id="LUMESHARD"),
            piece(5, W, Body.PAWN, "h2"),
        ),
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )
    assert game.move(W, 5, square("h3")).accepted
    frozen = game.snapshot()
    assert game.end_turn(W).code == "KING_IN_CHECK"
    assert game.snapshot() == frozen
    assert game.cast(W, 4, "LASER", square("a8")).accepted
    assert game.end_turn(W).accepted
    assert states(game)[3].stunned_through_turn == 0
    assert states(game)[3].blind_turns == 1


def test_steal_uses_single_immutable_wallet_and_old_snapshots_remain_stable() -> None:
    mechanics = MechanicStates().with_state(GOLD, GoldState(black_halves=3))
    game = Game.from_pieces(
        (
            piece(1, W, Body.KING, "a1"),
            piece(2, B, Body.KING, "h8"),
            piece(3, W, Body.PAWN, "b2", hero_id="BOUNTY_CROW", ultimate_charge=2),
        ),
        mechanics=mechanics,
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )
    before = game.snapshot()
    assert game.cast(W, 3, "STEAL").accepted
    after = game.snapshot()
    assert (after.white_halves, after.black_halves) == (3, 0)
    assert (after.economy.white_halves, after.economy.black_halves) == (3, 0)
    assert after.economy.history[-1] == GoldChange(1, "STEAL", W, 3, None, 3)
    assert (before.white_halves, before.black_halves) == (0, 3)
    assert before.economy.history == ()


def test_defensive_immutability_of_mechanic_values_and_strategy() -> None:
    marks = [BountyMark(1, 2, 5)]
    history = [GoldChange(1, "CAPTURE", W, 1, 2, 2)]
    gold = GoldState(marks=marks, history=history)  # type: ignore[arg-type]
    marks.clear()
    history.clear()
    assert len(gold.marks) == len(gold.history) == 1
    entries = [(GOLD, gold)]
    mechanics = MechanicStates(entries)  # type: ignore[arg-type]
    entries.clear()
    assert mechanics.get(GOLD) == gold
    pieces = {1: piece(1, W, Body.BISHOP, "c3", hero_id="LUMESHARD")}
    context = HeroActionContext(pieces)
    pieces.clear()
    assert len(context.pieces) == 1
    with pytest.raises(FrozenInstanceError):
        LumeshardHero().rules = replace(LumeshardHero().rules, blindness_turns=3)  # type: ignore[misc]


@pytest.mark.parametrize(
    "factory",
    [
        lambda: BountyMark(1, 1, 3),
        lambda: BountyMark(1, 2, 0),
        lambda: GoldChange(1, "STEAL", W, 1, None, 0),
        lambda: GoldChange(1, "CAPTURE", W, 1, None, 2),
        lambda: GoldState(enabled=False, white_halves=1),
    ],
)
def test_financial_value_bounds(factory: Callable[[], object]) -> None:
    with pytest.raises(ValueError):
        factory()


def test_castling_cannot_move_a_stunned_rook() -> None:
    game = Game.from_pieces(
        (
            piece(1, W, Body.KING, "e1"),
            piece(2, B, Body.KING, "a8"),
            piece(3, W, Body.ROOK, "h1", stunned_through_turn=1),
        ),
        castling_rights=frozenset(((W, True),)),
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )
    before = game.snapshot()
    assert game.move(W, 1, square("g1")).code == "STUNNED"
    assert square("g1") not in game.legal_moves(W, 1)
    assert game.snapshot() == before


@pytest.mark.parametrize(
    ("hero_id", "body", "ability_id"),
    [
        ("PUDGE", Body.ROOK, "HOOK"),
        ("PUDGE", Body.ROOK, "SWALLOW"),
        ("LUMESHARD", Body.BISHOP, "LASER"),
        ("LUMESHARD", Body.BISHOP, "TELEPORT"),
        ("BOUNTY_CROW", Body.PAWN, "BOUNTY"),
        ("ARES", Body.BISHOP, "SPEAR"),
    ],
)
def test_square_abilities_reject_null_after_availability_and_destination_guards(
    hero_id: str, body: Body, ability_id: str
) -> None:
    game = Game.from_pieces(
        (
            piece(1, W, Body.KING, "a1"),
            piece(2, B, Body.KING, "h8"),
            piece(3, W, body, "d4", hero_id=hero_id, ultimate_charge=1 if hero_id == "ARES" else 2),
        ),
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )
    before = game.snapshot()
    assert game.cast(W, 3, ability_id, None).code == "OUT_OF_BOUNDS"
    assert game.cast(W, 3, ability_id, None, square("e5")).code == "INVALID_ABILITY_TARGET"
    definition = game.hero_definition(hero_id)
    assert definition is not None
    context = HeroActionContext(states(game))
    assert (
        definition.behavior.preview(context, AbilityRequest(3, ability_id, None)).code
        == "OUT_OF_BOUNDS"
    )
    assert game.snapshot() == before
    unready = replace(states(game)[3], ultimate_charge=0, cooldown=1)
    unavailable = Game.from_pieces(
        (states(game)[1], states(game)[2], unready),
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )
    code = "ULTIMATE_NOT_READY" if ability_id in ("SWALLOW", "TELEPORT") else "ABILITY_COOLDOWN"
    assert unavailable.cast(W, 3, ability_id, None).code == code
