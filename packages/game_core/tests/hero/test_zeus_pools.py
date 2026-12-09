"""Current permanent Q stacks, independent ultimate grants and mass capture semantics."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.clownganger.mechanic import CLOWN, ClownState, Illusion
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.zeus.lightning import (
    LIGHTNING,
    LightningCharge,
    LightningPulse,
    LightningState,
    PermanentLightningCharge,
)
from mobachess_core.hero.zeus.rules import ZeusRules
from mobachess_core.hero.zeus.zeus import ZeusHero
from mobachess_core.items.state import ITEMS, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonState
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side

W, B = Side.WHITE, Side.BLACK


def sq(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - 97)


def enemy(identity: int, square: str, hero: str | None = None, body: Body = Body.PAWN) -> Piece:
    return Piece(identity, B, body, sq(square), hero)


def game(
    *targets: Piece,
    lightning: LightningState = LightningState(),
    items: ItemState = ItemState(),
    active: Side = W,
) -> Game:
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, sq("a1")),
            Piece(2, B, Body.KING, sq("h8")),
            Piece(3, W, Body.ROOK, sq("d4"), "ZEUS", ultimate_charge=2),
            *targets,
        ),
        mechanics=(
            MechanicStates()
            .with_state(LIGHTNING, lightning)
            .with_state(SUMMONS, SummonState(True, 1234567))
            .with_state(ITEMS, items)
        ),
        clock=lambda: 0,
        active=active,
        castling_rights=frozenset(),
    )


def units(match: Game) -> dict[int, Piece]:
    return {p.id: p for p in match.snapshot().pieces}


def test_chain_stacks_are_permanent_and_cooldown_is_four() -> None:
    match = game(enemy(4, "d6"))
    assert match.cast(W, 3, "CHAIN_LIGHTNING", sq("d6")).accepted
    state = match.snapshot().mechanics.get(LIGHTNING)
    assert state.permanent == (PermanentLightningCharge(3, 4, 1),)
    assert not state.charges and not state.temporary
    assert state.expire(100).count(3, 4) == 1
    assert units(match)[3].cooldown == 4
    assert state.aggregate_charges() == (LightningCharge(3, 4, 1, 0),)


def test_chain_threshold_cleans_only_victim_and_keeps_other_targets() -> None:
    state = LightningState(
        permanent=(PermanentLightningCharge(3, 4, 2), PermanentLightningCharge(3, 5, 1))
    )
    match = game(enemy(4, "d6"), enemy(5, "e6"), lightning=state)
    assert match.cast(W, 3, "CHAIN_LIGHTNING", sq("d6")).accepted
    assert units(match)[4].status is PieceStatus.CAPTURED
    assert units(match)[5].status is PieceStatus.BOARD
    after = match.snapshot().mechanics.get(LIGHTNING)
    assert after.count(3, 4) == 0 and after.count(3, 5) == 1
    assert [p.kind for p in after.pulses] == ["HIT", "DISCHARGE"]
    assert [p.target_id for p in after.pulses] == [4, 4]


def test_mass_ultimate_hits_every_eligible_enemy_even_uncharged_once() -> None:
    state = LightningState(permanent=(PermanentLightningCharge(3, 4, 1),))
    match = game(enemy(4, "d6"), enemy(5, "e6"), enemy(6, "a8"), lightning=state)
    original_random = match.snapshot().mechanics.get(SUMMONS)
    assert match.cast(W, 3, "THUNDERSTORM").accepted
    after = match.snapshot().mechanics.get(LIGHTNING)
    assert units(match)[4].status is PieceStatus.CAPTURED
    assert [after.count(3, i) for i in (4, 5, 6)] == [0, 2, 2]
    assert after.temporary == (LightningCharge(3, 5, 2, 5), LightningCharge(3, 6, 2, 5))
    assert units(match)[3].ultimate_charge == 1
    assert match.snapshot().mechanics.get(SUMMONS) == original_random
    recognized = [
        e
        for e in match.snapshot().events
        if e.effect_type in ("legacy.lightning_capture", "legacy.lightning_discharge")
    ]
    assert len(recognized) == 3 and {e.target_id for e in recognized} == {4, 5, 6}
    assert all(
        e.actor_id == 3 and e.ability_id is None and e.to_position is not None for e in recognized
    )
    assert sum(e.kind == "ABILITY_USED" for e in match.snapshot().events) == 1


def test_ares_revenge_does_not_cancel_other_prepared_mass_hits() -> None:
    state = LightningState(
        permanent=(PermanentLightningCharge(3, 4, 1), PermanentLightningCharge(3, 5, 1))
    )
    ares = replace(enemy(4, "d6", "ARES", Body.BISHOP), ultimate_charge=1)
    match = game(ares, enemy(5, "e6"), enemy(6, "a8"), lightning=state)
    assert match.cast(W, 3, "THUNDERSTORM").accepted
    assert all(units(match)[i].status is PieceStatus.CAPTURED for i in (3, 4, 5))
    assert match.snapshot().mechanics.get(LIGHTNING).count(3, 6) == 2
    assert (
        Game.restore_state(match.export_state(), clock=lambda: 0).export_state()
        == match.export_state()
    )


def test_temp_grants_expire_independently_and_never_renew_older_stacks() -> None:
    state = LightningState(permanent=(PermanentLightningCharge(3, 4, 1),))
    rules = ZeusRules()
    state = state.grant_temporary(LightningPulse(3, 4, 1, sq("d6"), "HIT"), rules)
    state = state.grant_temporary(LightningPulse(3, 4, 3, sq("d6"), "HIT"), rules)
    assert [c.expires_after_turn for c in state.temporary] == [5, 7]
    assert state.aggregate_charges()[0].expires_after_turn == 5
    assert state.expire(4).count(3, 4) == 5
    assert state.expire(5).count(3, 4) == 3
    assert state.expire(7).count(3, 4) == 1
    duplicate = state.grant_temporary(LightningPulse(3, 4, 3, sq("d6"), "HIT"), rules)
    assert len(duplicate.temporary) == 3  # Grants with the same expiry remain distinct.


def test_per_caster_pools_are_independent_and_target_cleanse_clears_all() -> None:
    state = LightningState(
        permanent=(
            PermanentLightningCharge(3, 4, 1),
            PermanentLightningCharge(8, 4, 1),
            PermanentLightningCharge(3, 5, 1),
        )
    )
    state = state.grant_temporary(LightningPulse(8, 4, 1, sq("d6"), "HIT"), ZeusRules())
    discharged = state.pulse(LightningPulse(3, 4, 1, sq("d6"), "DISCHARGE"), ZeusRules())
    assert discharged.count(3, 4) == 0 and discharged.count(8, 4) == 3
    cleaned = state.remove_target(4)
    assert cleaned.count(3, 4) == cleaned.count(8, 4) == 0
    assert cleaned.count(3, 5) == 1


@pytest.mark.parametrize("protection", ["immune", "potted", "boxed"])
def test_ultimate_skips_protected_enemies_without_changing_their_pool(protection: str) -> None:
    target = enemy(4, "d6")
    if protection == "potted":
        target = replace(target, potted=True)
    if protection == "boxed":
        target = replace(target, boxed_through_turn=5)
    items = ItemState(immunities=((4, 5),)) if protection == "immune" else ItemState()
    match = game(target, enemy(5, "e6"), items=items)
    assert match.cast(W, 3, "THUNDERSTORM").accepted
    state = match.snapshot().mechanics.get(LIGHTNING)
    assert state.count(3, 4) == 0 and state.count(3, 5) == 2
    assert units(match)[4].status is PieceStatus.BOARD
    assert all(e.target_id != 4 for e in match.snapshot().events)


def test_preview_and_rejection_are_pure_and_ultimate_needs_no_charged_target() -> None:
    match = game(enemy(4, "d6"))
    before = match.export_state()
    assert match.ability_availability(W, 3, "THUNDERSTORM").accepted
    assert match.visible_ability_availability(W, 3, "THUNDERSTORM").accepted
    assert match.export_state() == before
    assert not match.cast(W, 3, "CHAIN_LIGHTNING", sq("h7")).accepted
    assert match.export_state() == before
    unsafe = game(enemy(4, "d6"), enemy(5, "a8", body=Body.ROOK))
    original = unsafe.export_state()
    assert unsafe.cast(W, 3, "THUNDERSTORM").code == "KING_IN_CHECK"
    assert unsafe.export_state() == original


def test_chain_bounce_order_and_saved_random_match_legacy_algorithm() -> None:
    match = game(enemy(4, "d6"), enemy(5, "c7"), enemy(6, "e7"))
    state = match.snapshot()
    context = default_registry().context({p.id: p for p in state.pieces}, 1, state.mechanics)
    request = AbilityRequest(3, "CHAIN_LIGHTNING", sq("d6"))
    new = ZeusHero().preview(context, request)
    old = ZeusHero(ZeusRules(lightning_cooldown=1, permanent_charges=False)).preview(
        context, request
    )
    assert [e.target_id for e in new.events if e.kind == "LIGHTNING_HIT"] == [
        e.target_id for e in old.events if e.kind == "LIGHTNING_HIT"
    ]
    assert new.mechanics is not None and old.mechanics is not None
    assert new.mechanics.get(SUMMONS) == old.mechanics.get(SUMMONS)
    assert context.mechanics == state.mechanics


def test_current_replay_checkpoint_and_incremental_encoding_are_exact() -> None:
    match = game(
        enemy(4, "d6"),
        enemy(5, "e6"),
        lightning=LightningState(permanent=(PermanentLightningCharge(3, 4, 1),)),
    )
    recorder = ReplayRecorder.begin(match)
    assert recorder.record(match, ReplayCommand("CAST", W, 3, ability_id="THUNDERSTORM")).accepted
    state = match.export_state()
    assert StateEncoder().encode(state) == encode_value(state)
    assert (
        Game.restore_state(decode_value(encode_value(state)), clock=lambda: 0).export_state()
        == state
    )
    assert replay(recorder.export_state()).export_state() == state


def test_legacy_codec_omits_new_fields_and_missing_flag_means_old_rules() -> None:
    old_rules = ZeusRules(lightning_cooldown=1, permanent_charges=False)
    encoded = encode_value(old_rules)
    assert "permanent_charges" not in encoded["value"]["fields"]
    assert decode_value(encoded) == old_rules
    state = LightningState((LightningCharge(3, 4, 1, 5),))
    encoded = encode_value(state)
    assert set(encoded["value"]["fields"]) == {"charges", "pulses"}
    assert decode_value(encoded) == state
    assert StateEncoder().encode(state) == encoded


def test_shiva_dispel_clears_permanent_and_temp_from_all_casters_only_on_target() -> None:
    lightning = LightningState(
        permanent=(
            PermanentLightningCharge(3, 4, 1),
            PermanentLightningCharge(7, 4, 1),
            PermanentLightningCharge(3, 6, 1),
        ),
        temporary=(LightningCharge(3, 4, 1, 5), LightningCharge(7, 4, 1, 7)),
    )
    shiva = enemy(5, "d8", "SHIVA", Body.ROOK)
    ginseng = replace(enemy(7, "b3", "GINSENG", Body.BISHOP), side=W)
    match = game(enemy(4, "d6"), shiva, enemy(6, "e6"), ginseng, lightning=lightning, active=B)
    assert match.cast(B, 5, "shiva.lotus", sq("d6")).accepted
    after = match.snapshot().mechanics.get(LIGHTNING)
    assert after.count(3, 4) == after.count(7, 4) == 0
    assert after.count(3, 6) == 1
    assert after.pulses == lightning.pulses


@pytest.mark.parametrize("side,turn", [(W, 1), (B, 2)])
def test_temporary_charges_expire_on_second_own_turn_boundary(side: Side, turn: int) -> None:
    match = Game.from_pieces(
        (
            Piece(1, W, Body.KING, sq("a1")),
            Piece(2, B, Body.KING, sq("h8")),
            Piece(3, side, Body.ROOK, sq("d4"), "ZEUS", ultimate_charge=2),
            Piece(4, side.opponent, Body.PAWN, sq("e6")),
        ),
        active=side,
        turn_number=turn,
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    assert match.cast(side, 3, "THUNDERSTORM").accepted
    assert match.snapshot().mechanics.get(LIGHTNING).temporary[0].expires_after_turn == turn + 4
    for index in range(5):
        active = match.snapshot().active
        identity = 1 if active is W else 2
        position = units(match)[identity].position
        destination = (
            sq("b1" if position == sq("a1") else "a1")
            if active is W
            else (sq("g8") if position == sq("h8") else sq("h8"))
        )
        assert match.move(active, identity, destination).accepted
        assert match.snapshot().mechanics.get(LIGHTNING).count(3, 4) == 2
        assert match.end_turn(active).accepted
        assert match.snapshot().mechanics.get(LIGHTNING).count(3, 4) == (0 if index == 4 else 2)


def test_mass_illusion_interception_has_no_false_death_or_capture_reward() -> None:
    source = enemy(4, "d6", "CLOWNGANGER", Body.KNIGHT)
    fake = enemy(5, "e6", "ILLUSION", Body.KNIGHT)
    # The illusion provenance must be installed before Game validates the pieces.
    pieces = (
        Piece(1, W, Body.KING, sq("a1")),
        Piece(2, B, Body.KING, sq("h8")),
        Piece(3, W, Body.ROOK, sq("d4"), "ZEUS", ultimate_charge=2),
        source,
        fake,
        enemy(6, "a8"),
    )
    mechanics = (
        MechanicStates()
        .with_state(CLOWN, ClownState((Illusion(5, 4, sq("e6"), 1, 5),)))
        .with_state(
            LIGHTNING,
            LightningState(
                permanent=(PermanentLightningCharge(3, 5, 1), PermanentLightningCharge(3, 6, 1))
            ),
        )
    )
    match = Game.from_pieces(
        pieces, mechanics=mechanics, clock=lambda: 0, castling_rights=frozenset()
    )
    assert match.cast(W, 3, "THUNDERSTORM").accepted
    assert units(match)[5].status is PieceStatus.BOARD
    assert units(match)[6].status is PieceStatus.CAPTURED
    assert match.snapshot().mechanics.get(CLOWN).illusions[0].extended
    assert match.snapshot().mechanics.get(LIGHTNING).count(3, 5) == 0
    assert units(match)[3].ultimate_charge == 1
    captures = [e.target_id for e in match.snapshot().events if e.kind == "LIGHTNING_CAPTURE"]
    assert captures == [6]
    beams = [
        e.target_id
        for e in match.snapshot().events
        if e.effect_type in ("legacy.lightning_capture", "legacy.lightning_discharge")
    ]
    assert len(beams) == 3 and set(beams) == {4, 5, 6}


def test_mass_pudge_release_does_not_cancel_other_prepared_captures() -> None:
    pudge = replace(enemy(4, "d6", "PUDGE", Body.ROOK), stored_piece_id=7)
    ally = replace(enemy(7, "a8"), position=None, status=PieceStatus.SWALLOWED)
    state = LightningState(
        permanent=(PermanentLightningCharge(3, 4, 1), PermanentLightningCharge(3, 5, 1))
    )
    match = game(pudge, enemy(5, "e6"), enemy(6, "a8"), ally, lightning=state)
    assert match.cast(W, 3, "THUNDERSTORM").accepted
    assert all(units(match)[i].status is PieceStatus.CAPTURED for i in (3, 4, 5))
    assert units(match)[7].position == sq("d6")
    assert match.snapshot().mechanics.get(LIGHTNING).count(3, 6) == 2
