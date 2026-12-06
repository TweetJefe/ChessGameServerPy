"""Life-cycle edge cases beside the independent Java replay suite."""

from dataclasses import FrozenInstanceError, replace

import pytest
from mobachess_core.core.action_engine import ActionEngine, Context
from mobachess_core.core.game import Game
from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.izba.definition import definition as izba_definition
from mobachess_core.hero.izba.rules import IzbaRules
from mobachess_core.hero.leshy.mechanic import LESHY, LeshyState, Tree, Vine
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.hero.phoenix.mechanic import PHOENIX, Incubation, PhoenixState
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.supernova.mechanic import SUPERNOVA, SupernovaState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonRecord, SummonState
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side

W, B = Side.WHITE, Side.BLACK


def square(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - 97)


def piece(identity: int, side: Side, body: Body, name: str, hero: str | None = None) -> Piece:
    return Piece(identity, side, body, square(name), hero)


def context(*pieces: Piece, mechanics: MechanicStates = MechanicStates(), turn: int = 1) -> Context:
    return Context(
        (piece(1, W, Body.KING, "a1"), piece(2, B, Body.KING, "h8"), *pieces),
        frozenset(),
        None,
        mechanics,
        turn,
    )


def test_summon_preview_is_pure_and_deadline_uses_actual_active_side() -> None:
    engine = ActionEngine(default_registry())
    source = piece(3, W, Body.ROOK, "d4", "IZBA")
    attacker = piece(4, B, Body.ROOK, "d8")
    before = context(source, attacker)
    first = engine.move(before, B, 4, square("d4"))
    again = engine.move(before, B, 4, square("d4"))
    assert first == again and first.context is not None
    assert before.mechanics.get(SUMMONS).random_state == 0
    assert before.mechanics.get(SUMMONS).records == ()
    record = first.context.mechanics.get(SUMMONS).records[0]
    assert record.id == 5 and record.source_id == 3
    assert record.transforms_after_turn == 6
    assert first.context.pieces[2].status is PieceStatus.CAPTURED


def test_old_summon_ledger_survives_zeus_tied_random_choice() -> None:
    record = SummonRecord(6, 3, 1, 7, square("a2"), "ULTIMATE")
    state = MechanicStates().with_state(SUMMONS, SummonState(True, 0, (record,)))
    board = context(
        piece(3, W, Body.ROOK, "a4", "IZBA"),
        piece(4, W, Body.ROOK, "d4", "ZEUS"),
        piece(5, B, Body.PAWN, "d5"),
        piece(6, W, Body.PAWN, "a2", "BABA_YAGA"),
        piece(7, B, Body.PAWN, "c6"),
        piece(8, B, Body.PAWN, "e6"),
        mechanics=state,
    )
    result = ActionEngine(default_registry()).ability(
        board, W, AbilityRequest(4, "CHAIN_LIGHTNING", square("d5"))
    )
    assert result.context is not None
    assert result.context.mechanics.get(SUMMONS).records == (record,)
    assert result.context.mechanics.get(SUMMONS).random_state != 0


def test_promoted_yaga_matures_without_reusing_identity_or_resources() -> None:
    record = SummonRecord(4, 3, 1, 7, square("a2"), "ULTIMATE")
    state = MechanicStates().with_state(SUMMONS, SummonState(True, 0, (record,)))
    registry = default_registry()
    before = registry.context(
        {3: piece(3, W, Body.ROOK, "d4", "IZBA"), 4: piece(4, W, Body.QUEEN, "b7", "BABA_YAGA")},
        7,
        state,
    )
    effect = registry.lifecycle_effect(before, W, LifecyclePhase.END_TURN)
    changed = next(p for p in effect.updates if p.id == 4)
    assert changed.body is Body.ROOK and changed.hero_id == "IZBA"
    assert changed.ultimate_charge == 0 and changed.position == square("b7")
    assert effect.events[-1].kind == "YAGA_MATURE"
    assert effect.mechanics is not None and effect.mechanics.get(SUMMONS).records[0].transformed


def test_tree_suppresses_attacks_but_keeps_physical_blocker() -> None:
    tree = Tree(3, 4, 1, 0, square("a4"))
    state = MechanicStates().with_state(LESHY, LeshyState(trees=(tree,)))
    board = context(
        piece(3, B, Body.PAWN, "b4", "LESHY"), piece(4, B, Body.ROOK, "a4"), mechanics=state
    )
    engine = ActionEngine(default_registry())
    assert engine.move(board, W, 1, square("b1")).context is not None
    assert engine.move(board, B, 4, square("a3")).code == "PROTECTED_OBSTACLE"
    assert engine.move(board, B, 3, square("b3")).context is not None


def test_rooted_zeus_can_cast_and_failed_cast_preserves_vines() -> None:
    vine = Vine(3, 1, 7, (square("d4"),))
    state = MechanicStates().with_state(LESHY, LeshyState(vines=(vine,)))
    board = context(
        piece(3, B, Body.PAWN, "d5", "LESHY"), piece(4, W, Body.ROOK, "d4", "ZEUS"), mechanics=state
    )
    engine = ActionEngine(default_registry())
    assert engine.move(board, W, 4, square("c4")).code == "ROOTED"
    assert (
        engine.ability(board, W, AbilityRequest(4, "CHAIN_LIGHTNING", square("d5"))).context
        is not None
    )
    rejected = engine.ability(board, W, AbilityRequest(4, "CHAIN_LIGHTNING", square("h1")))
    assert rejected.context is None and board.mechanics.get(LESHY).vines == (vine,)


def test_egg_immobility_precedes_pot_and_hatches_with_published_event() -> None:
    record = Incubation("PHOENIX", Body.KNIGHT, 5)
    state = MechanicStates().with_state(PHOENIX, PhoenixState(((3, record),), (), ((3, record),)))
    egg = replace(piece(3, W, Body.EGG, "b1", "PHOENIX"), potted=True)
    engine = ActionEngine(default_registry())
    assert engine.availability(context(egg, mechanics=state), W, 3, "phoenix.rebirth") == "IMMOBILE"
    registry = default_registry()
    potted = registry.lifecycle_effect(
        registry.context({3: egg}, 5, state), W, LifecyclePhase.END_TURN
    )
    assert not potted.events
    hatched = registry.lifecycle_effect(
        registry.context({3: replace(egg, potted=False)}, 7, state), W, LifecyclePhase.END_TURN
    )
    assert hatched.updates[0].body is Body.ARCHBISHOP
    assert hatched.events[-1].effect_type == "phoenix.hatch"
    assert dict(hatched.events[-1].effect_attributes)["body"] == "KNIGHT"


def test_shuffle_preview_does_not_consume_saved_randomness() -> None:
    state = MechanicStates().with_state(SUPERNOVA, SupernovaState(12, 12))
    nova = replace(piece(3, W, Body.ARCHBISHOP, "d4", "SUPERNOVA"), ultimate_charge=1)
    board = context(nova, piece(4, B, Body.PAWN, "e5"), mechanics=state)
    engine = ActionEngine(default_registry())
    first = engine.ability(board, W, AbilityRequest(3, "supernova.shuffle", square("d4")))
    assert first.context is not None
    assert first == engine.ability(board, W, AbilityRequest(3, "supernova.shuffle", square("d4")))
    assert state.get(SUPERNOVA).random == 12
    assert first.context.mechanics.get(SUPERNOVA).random != 12


def test_mechanic_records_detach_input_collections() -> None:
    cells = [square("a2")]
    vine = Vine(3, 1, 7, cells)  # type: ignore[arg-type]
    vines = [vine]
    state = LeshyState(vines)  # type: ignore[arg-type]
    cells.clear()
    vines.clear()
    assert state.vines[0].cells == (square("a2"),)
    with pytest.raises(FrozenInstanceError):
        state.vines = ()  # type: ignore[misc]


def test_custom_izba_cost_uses_registered_rules() -> None:
    registry = HeroRegistry(
        (
            izba_definition(IzbaRules(0, 1)),
            *[d for d in default_registry().definitions if d.id != "IZBA"],
        )
    )
    g = Game.from_pieces(
        context(piece(3, W, Body.ROOK, "d4", "IZBA")).pieces, registry=registry, clock=lambda: 0
    )
    assert g.cast(W, 3, "SUMMON_YAGA").accepted
    assert g.snapshot().mechanics.get(SUMMONS).records[0].transforms_after_turn == 3
