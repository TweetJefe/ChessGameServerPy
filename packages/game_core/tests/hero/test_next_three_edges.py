"""Boundary cases shared with the frozen Java next-three-hero mechanics."""

from dataclasses import replace

import pytest
from mobachess_core.core.action_engine import ActionEngine, Context
from mobachess_core.core.game import Game
from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.zeus.lightning import (
    LIGHTNING,
    LightningCharge,
    LightningPulse,
    LightningState,
)
from mobachess_core.hero.zeus.rules import ZeusRules
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonState
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side
from support.legacy_heroes import legacy_ebisu_registry

W, B = Side.WHITE, Side.BLACK


def cell(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - 97)


def piece(i: int, side: Side, body: Body, name: str, **kwargs: object) -> Piece:
    return Piece(i, side, body, cell(name), **kwargs)  # type: ignore[arg-type]


def game(*pieces: Piece, mechanics: MechanicStates | None = None) -> Game:
    return Game.from_pieces(
        (piece(1, W, Body.KING, "a1"), piece(2, B, Body.KING, "h8"), *pieces),
        mechanics=mechanics,
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )


def states(g: Game) -> dict[int, Piece]:
    return {p.id: p for p in g.snapshot().pieces}


def test_saved_splitmix64_signed_overflow_matches_java_unsigned_remainder() -> None:
    state = SummonState(True, 0)
    choice = state.choose(17)
    assert choice.index == 0xE220A8397B1DCDAF % 17
    assert choice.next_state == -7046029254386353131
    assert state == SummonState(True, 0)
    with pytest.raises(ValueError):
        SummonState(False).choose(2)
    with pytest.raises(ValueError):
        state.choose(0)


def test_lightning_pools_refresh_expire_and_reset_only_the_caster() -> None:
    s = LightningState()
    r = ZeusRules(lightning_cooldown=1, permanent_charges=False)
    s = s.pulse(LightningPulse(3, 5, 1, cell("d4"), "HIT"), r)
    s = s.pulse(LightningPulse(4, 5, 1, cell("d4"), "HIT"), r)
    s = s.pulse(LightningPulse(3, 5, 3, cell("d4"), "HIT"), r)
    assert s.count(3, 5) == 2
    assert s.expire(5).charges == (LightningCharge(3, 5, 2, 7),)
    reset = s.pulse(LightningPulse(3, 3, 3, cell("d4"), "RESET"), r)
    assert reset.charges == (LightningCharge(4, 5, 1, 5),)
    assert len(reset.pulses) == 4
    assert reset.expire(5).charges == ()


def test_zeus_tied_targets_preview_and_rejection_preserve_rng() -> None:
    g = game(
        piece(3, W, Body.ROOK, "d4", hero_id="ZEUS"),
        piece(4, B, Body.PAWN, "d6"),
        piece(5, B, Body.PAWN, "c7"),
        piece(6, B, Body.PAWN, "e7"),
        mechanics=MechanicStates().with_state(SUMMONS, SummonState(True, 1234567)),
    )
    before = g.snapshot()
    assert cell("d6") in g.ability_targets(W, 3, "CHAIN_LIGHTNING")
    assert g.snapshot() == before
    assert g.cast(W, 3, "CHAIN_LIGHTNING", cell("d6")).accepted
    after = g.snapshot()
    assert len(after.mechanics.get(LIGHTNING).pulses) == 3
    assert after.mechanics.get(SUMMONS).random_state != 1234567
    frozen = g.snapshot()
    assert g.cast(W, 3, "CHAIN_LIGHTNING", cell("d6")).code == "ABILITY_ALREADY_USED"
    assert g.snapshot() == frozen


def test_third_hit_stops_chain_resets_pool_and_revenge_order() -> None:
    lightning = LightningState((LightningCharge(3, 4, 2, 5), LightningCharge(3, 5, 1, 5)))
    g = game(
        piece(3, W, Body.ROOK, "d4", hero_id="ZEUS"),
        piece(4, B, Body.BISHOP, "d6", hero_id="ARES", ultimate_charge=1),
        piece(5, B, Body.PAWN, "e6"),
        mechanics=MechanicStates().with_state(LIGHTNING, lightning),
    )
    assert g.cast(W, 3, "CHAIN_LIGHTNING", cell("d6")).accepted
    assert states(g)[3].status is PieceStatus.CAPTURED
    assert states(g)[4].status is PieceStatus.CAPTURED
    assert states(g)[5].status is PieceStatus.BOARD
    assert g.snapshot().mechanics.get(LIGHTNING).charges == ()
    assert [e.kind for e in g.snapshot().events] == [
        "ABILITY_USED",
        "LIGHTNING_HIT",
        "LIGHTNING_RESET",
        "LIGHTNING_CAPTURE",
        "ARES_REVENGE",
    ]
    assert states(g)[3].ultimate_charge == 1
    assert states(g)[4].ultimate_charge == 0


def test_thunderstorm_cost_then_capture_reward_and_no_new_hit() -> None:
    g = game(
        piece(3, W, Body.ROOK, "d4", hero_id="ZEUS", ultimate_charge=2),
        piece(4, B, Body.PAWN, "g7"),
        mechanics=MechanicStates().with_state(
            LIGHTNING, LightningState((LightningCharge(3, 4, 1, 5),))
        ),
    )
    assert g.cast(W, 3, "THUNDERSTORM").accepted
    assert states(g)[3].ultimate_charge == 1
    assert [e.kind for e in g.snapshot().events] == [
        "ABILITY_USED",
        "LIGHTNING_RESET",
        "LIGHTNING_CAPTURE",
    ]
    assert g.snapshot().events[0].target_id is None
    assert g.snapshot().mechanics.get(SUMMONS).random_state == 0


def test_clay_pot_preserves_identity_resources_and_cleans_lightning() -> None:
    pot = piece(
        4,
        B,
        Body.ROOK,
        "e5",
        hero_id="ZEUS",
        cooldown=1,
        ultimate_charge=2,
        blind_turns=2,
        stunned_through_turn=3,
    )
    g = game(
        piece(3, W, Body.BISHOP, "d4", hero_id="KIKIMORA", ultimate_charge=2),
        pot,
        mechanics=MechanicStates().with_state(
            LIGHTNING, LightningState((LightningCharge(4, 3, 1, 5),))
        ),
    )
    assert g.cast(W, 3, "CLAY_POT", cell("e5")).accepted
    assert states(g)[4] == replace(pot, potted=True)
    assert g.snapshot().mechanics.get(LIGHTNING).charges == (LightningCharge(4, 3, 1, 5),)
    assert g.move(W, 1, cell("a2")).accepted
    assert g.end_turn(W).accepted
    assert states(g)[4].cooldown == 0
    assert g.move(B, 4, cell("e6")).code == "POTTED"
    assert g.ability_availability(B, 4, "THUNDERSTORM").code == "POTTED"
    assert states(g)[4].blind_turns == 2


def test_yarn_slanted_ray_can_extend_to_ally_with_distinct_deadline() -> None:
    g = game(
        piece(3, W, Body.BISHOP, "b2", hero_id="KIKIMORA"),
        piece(4, B, Body.PAWN, "d3"),
        piece(5, W, Body.KNIGHT, "f4"),
    )
    before = g.snapshot()
    assert cell("d3") in g.ability_targets(W, 3, "YARN")
    assert g.snapshot() == before
    assert g.cast(W, 3, "YARN", cell("d3")).accepted
    assert states(g)[4].stunned_through_turn == 4
    assert states(g)[5].stunned_through_turn == 5
    assert [(e.kind, e.target_id) for e in g.snapshot().events] == [
        ("ABILITY_USED", 4),
        ("YARN_STUN", 4),
        ("YARN_STUN", 5),
    ]


@pytest.mark.parametrize("obstacle", [Body.KING, Body.PAWN])
def test_yarn_first_obstacle_prevents_further_second_target(obstacle: Body) -> None:
    # Use the pure engine for a second king solely as an unselectable ray obstacle.
    pieces = (
        piece(3, W, Body.BISHOP, "b2", hero_id="KIKIMORA"),
        piece(4, B, Body.PAWN, "c2"),
        piece(5, B, obstacle, "d2", potted=obstacle is Body.PAWN),
        piece(6, B, Body.PAWN, "e2"),
    )
    result = ActionEngine(default_registry()).ability(
        Context(pieces, frozenset(), None), W, AbilityRequest(3, "YARN", cell("c2"))
    )
    assert result.context is not None
    assert [p.stunned_through_turn for p in result.context.pieces if p.id in (4, 5, 6)] == [2, 0, 0]


def test_evolution_keeps_cooldown_status_and_uses_max_before_charge() -> None:
    g = game(
        piece(
            3,
            W,
            Body.PAWN,
            "b2",
            hero_id="CHRONOMLIN",
            cooldown=2,
            ultimate_charge=1,
            blind_turns=2,
        )
    )
    assert g.cast(W, 3, "EVOLVE").accepted
    evolved = states(g)[3]
    assert (evolved.body, evolved.cooldown, evolved.ultimate_charge, evolved.blind_turns) == (
        Body.BISHOP,
        2,
        0,
        2,
    )
    maxed = game(piece(3, W, Body.ROOK, "b2", hero_id="CHRONOMLIN"))
    assert maxed.ability_availability(W, 3, "EVOLVE").code == "MAX_EVOLUTION"


def test_grapple_uses_pot_or_king_anchor_but_not_adjacent_anchor() -> None:
    g = game(
        piece(3, W, Body.PAWN, "b2", hero_id="CHRONOMLIN"),
        piece(4, B, Body.ROOK, "b5", potted=True),
    )
    assert g.cast(W, 3, "GRAPPLE", cell("b5")).accepted
    assert states(g)[3].position == cell("b4")
    assert states(g)[4].potted
    blocked = game(
        piece(3, W, Body.PAWN, "b2", hero_id="CHRONOMLIN"),
        piece(4, B, Body.PAWN, "b3", potted=True),
        piece(5, B, Body.ROOK, "b5"),
    )
    assert blocked.cast(W, 3, "GRAPPLE", cell("b5")).code == "ABILITY_BLOCKED"
    assert blocked.cast(W, 3, "GRAPPLE", cell("b3")).code == "NO_GRAPPLE_MOVEMENT"


def test_pot_cannot_attack_be_captured_or_retain_rook_castling_rights() -> None:
    g = Game.from_pieces(
        (
            piece(1, W, Body.KING, "e1"),
            piece(2, B, Body.KING, "h8"),
            piece(3, W, Body.ROOK, "a1"),
            piece(4, W, Body.BISHOP, "b2", hero_id="KIKIMORA", ultimate_charge=2),
            piece(5, B, Body.ROOK, "a2"),
        ),
        castling_rights=frozenset(((W, False),)),
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )
    assert g.cast(W, 4, "CLAY_POT", cell("a1")).accepted
    assert (W, False) not in g.snapshot().castling_rights
    assert cell("c1") not in g.legal_moves(W, 1)
    ctx = Context(g.snapshot().pieces, g.snapshot().castling_rights, None)
    assert ActionEngine(default_registry()).move(ctx, B, 5, cell("a1")).code == "POTTED"


def test_pot_conversion_clears_en_passant_target() -> None:
    g = Game.from_pieces(
        (
            piece(1, W, Body.KING, "a1"),
            piece(2, B, Body.KING, "h8"),
            piece(3, W, Body.BISHOP, "d5", hero_id="KIKIMORA", ultimate_charge=2),
            piece(4, B, Body.PAWN, "e5"),
        ),
        en_passant_target=cell("e6"),
        clock=lambda: 0,
        registry=legacy_ebisu_registry(),
    )
    assert g.cast(W, 3, "CLAY_POT", cell("e5")).accepted
    assert g.snapshot().en_passant_target is None


@pytest.mark.parametrize(
    "hero,body,ability",
    [
        ("LUMESHARD", Body.BISHOP, "LASER"),
        ("BOUNTY_CROW", Body.PAWN, "BOUNTY"),
        ("PUDGE", Body.ROOK, "SWALLOW"),
    ],
)
def test_old_heroes_reject_friendly_pot_before_local_side_and_range(
    hero: str, body: Body, ability: str
) -> None:
    g = game(
        piece(3, W, body, "d4", hero_id=hero, ultimate_charge=2),
        piece(4, W, Body.PAWN, "g7", potted=True),
    )
    before = g.snapshot()
    assert g.cast(W, 3, ability, cell("g7")).code == "POTTED"
    assert g.snapshot() == before


def test_pot_cleans_charges_for_its_target_without_resetting_other_pool_entries() -> None:
    lightning = LightningState((LightningCharge(4, 5, 1, 5), LightningCharge(4, 6, 2, 5)))
    g = game(
        piece(3, W, Body.BISHOP, "d4", hero_id="KIKIMORA", ultimate_charge=2),
        piece(4, W, Body.ROOK, "g4", hero_id="ZEUS"),
        piece(5, B, Body.PAWN, "e5"),
        piece(6, B, Body.PAWN, "e6"),
        mechanics=MechanicStates().with_state(LIGHTNING, lightning),
    )
    assert g.cast(W, 3, "CLAY_POT", cell("e5")).accepted
    assert g.snapshot().mechanics.get(LIGHTNING).charges == (LightningCharge(4, 6, 2, 5),)


@pytest.mark.parametrize(
    "charge",
    [
        LightningCharge(3, 99, 1, 5),
        LightningCharge(3, 4, 3, 5),
        LightningCharge(3, 4, 1, 0 + 1),
        LightningCharge(4, 3, 1, 5),
    ],
)
def test_invalid_saved_lightning_is_rejected_at_boundary(charge: LightningCharge) -> None:
    with pytest.raises(ValueError):
        Game.from_pieces(
            (
                piece(1, W, Body.KING, "a1"),
                piece(2, B, Body.KING, "h8"),
                piece(3, W, Body.ROOK, "d4", hero_id="ZEUS"),
                piece(4, B, Body.PAWN, "e5"),
            ),
            turn_number=2,
            mechanics=MechanicStates().with_state(LIGHTNING, LightningState((charge,))),
            clock=lambda: 0,
            registry=legacy_ebisu_registry(),
        )


def test_zeus_rejects_disabled_saved_rng_before_publication() -> None:
    with pytest.raises(ValueError, match="saved random"):
        game(
            piece(3, W, Body.ROOK, "d4", hero_id="ZEUS"),
            mechanics=MechanicStates().with_state(SUMMONS, SummonState(False)),
        )


def test_failed_checked_cast_does_not_consume_tied_choice_or_emit_pulses() -> None:
    g = game(
        piece(3, W, Body.ROOK, "d4", hero_id="ZEUS"),
        piece(4, B, Body.PAWN, "d6"),
        piece(5, B, Body.PAWN, "c7"),
        piece(6, B, Body.PAWN, "e7"),
        piece(7, B, Body.ROOK, "a8"),
        mechanics=MechanicStates().with_state(SUMMONS, SummonState(True, 1234567)),
    )
    before = g.snapshot()
    assert g.ability_targets(W, 3, "CHAIN_LIGHTNING") == ()
    assert g.cast(W, 3, "CHAIN_LIGHTNING", cell("d6")).code == "KING_IN_CHECK"
    assert g.snapshot() == before
