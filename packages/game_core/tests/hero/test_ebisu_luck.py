"""Серверный розыгрыш шести предметов и пустого исхода, без повторного приза."""

import json
from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.ebisu.luck import EBISU_LUCK, OUTCOMES, EbisuLuckState
from mobachess_core.hero.ebisu.rules import EbisuRules
from mobachess_core.items.catalog import CATALOG
from mobachess_core.items.state import ITEMS, EquippedItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.state.models import Body, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def game(seed=0, items=ItemState(), charge=1):
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, W, Body.ROOK, Position(3, 3), "PUDGE", ultimate_charge=charge),
            Piece(4, B, Body.PAWN, Position(6, 3)),
        ),
        mechanics=MechanicStates()
        .with_state(EBISU_LUCK, EbisuLuckState(seed))
        .with_state(ITEMS, items),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )


SEEDS = {}
for seed in range(1000):
    index, _ = EbisuLuckState(seed).draw(7)
    SEEDS.setdefault(OUTCOMES[index], seed)
    if len(SEEDS) == 7:
        break


@pytest.mark.parametrize("winner", (*CATALOG, None))
def test_each_outcome_has_consistent_reels_one_award_and_normal_cost(winner):
    existing = EquippedItem(3, 1, "LOST_TELESCOPE")
    match = game(SEEDS[winner], ItemState(inventory=(existing,)))
    before = match.export_state()
    assert match.ability_availability(W, 3, "EBISU_LUCK").accepted
    assert match.ability_availability(W, 3, "EBISU_LUCK").accepted
    assert match.export_state() == before
    assert match.cast(W, 3, "EBISU_LUCK").accepted
    after = match.snapshot()
    assert after.ability_used and not after.move_used
    actor = next(p for p in after.pieces if p.id == 3)
    assert actor.ultimate_charge == 0 and actor.stored_piece_id is None
    assert actor.position == Position(3, 3)
    assert after.white_halves == 0 and after.black_halves == 0
    items = after.mechanics.get(ITEMS)
    assert existing in items.inventory
    assert items.white_branches_bought == 0
    event = next(e for e in after.events if e.effect_type == "ebisu.luck")
    attrs = dict(event.effect_attributes)
    reels = [attrs[f"reel_{i}"] for i in range(3)]
    assert set(reels) <= CATALOG.keys()
    assert attrs["item"] == (winner or "")
    assert attrs["slot"] == "0"
    if winner:
        assert reels == [winner] * 3
        assert items.get_slot(3, 0) == EquippedItem(3, 0, winner)
        assert len(items.inventory) == 2
    else:
        assert len(set(reels)) == 3
        assert items.inventory == (existing,)
    committed = match.export_state()
    assert match.cast(W, 3, "EBISU_LUCK").code == "ABILITY_ALREADY_USED"
    assert match.export_state() == committed


def test_full_inventory_and_invalid_requests_do_not_spend_or_reroll():
    full = ItemState(
        inventory=tuple(EquippedItem(3, i, item) for i, item in enumerate(tuple(CATALOG)[:3]))
    )
    match = game(items=full)
    before = match.export_state()
    assert match.ability_availability(W, 3, "EBISU_LUCK").code == "INVENTORY_FULL"
    assert match.cast(W, 3, "EBISU_LUCK").code == "INVENTORY_FULL"
    assert match.export_state() == before
    match = game()
    before = match.export_state()
    assert not match.cast(W, 3, "EBISU_LUCK", Position(3, 4)).accepted
    assert not match.cast(W, 3, "EBISU_LUCK", destination=Position(3, 4)).accepted
    assert match.export_state() == before


def test_one_capture_charges_luck():
    match = game(charge=0)
    before = match.export_state()
    assert match.ability_availability(W, 3, "EBISU_LUCK").code == "ULTIMATE_NOT_READY"
    assert match.cast(W, 3, "EBISU_LUCK").code == "ULTIMATE_NOT_READY"
    assert match.export_state() == before
    assert match.move(W, 3, Position(6, 3)).accepted
    assert match.ability_availability(W, 3, "EBISU_LUCK").accepted
    assert next(p for p in match.snapshot().pieces if p.id == 3).ultimate_charge == 1
    assert match.cast(W, 3, "EBISU_LUCK").accepted
    assert next(p for p in match.snapshot().pieces if p.id == 3).ultimate_charge == 0


def test_ginseng_root_charges_luck_from_zero():
    match = game(charge=0, items=ItemState(inventory=(EquippedItem(3, 0, "GINSENGS_ROOT"),)))
    assert match.use_item(W, 3, 0).accepted
    assert next(p for p in match.snapshot().pieces if p.id == 3).ultimate_charge == 1
    assert match.cast(W, 3, "EBISU_LUCK").accepted
    assert next(p for p in match.snapshot().pieces if p.id == 3).ultimate_charge == 0


def test_saved_two_capture_luck_profile_keeps_its_threshold_and_cost():
    state = game(charge=1).export_state()
    old_rules = EbisuRules(ultimate_captures=2, luck_ultimate=True)
    profile = tuple(
        (hero, old_rules if hero == "PUDGE" else rules) for hero, rules in state.hero_rules
    )
    saved = encode_value(replace(state, hero_rules=profile))
    restored = Game.restore_state(decode_value(saved), clock=lambda: 0)
    assert restored.cast(W, 3, "EBISU_LUCK").code == "ULTIMATE_NOT_READY"
    assert restored.move(W, 3, Position(6, 3)).accepted
    assert restored.cast(W, 3, "EBISU_LUCK").accepted
    assert next(p for p in restored.snapshot().pieces if p.id == 3).ultimate_charge == 0


@pytest.mark.parametrize("winner", (*CATALOG, None))
def test_root_and_recovery_keep_exactly_the_same_draw(winner):
    match = game(SEEDS[winner], ItemState(roots=frozenset({3})), charge=0)
    saved = decode_value(json.loads(json.dumps(encode_value(match.export_state()))))
    restored = Game.restore_state(saved, clock=lambda: 0)
    assert match.cast(W, 3, "EBISU_LUCK").accepted
    assert restored.cast(W, 3, "EBISU_LUCK").accepted
    assert restored.export_state() == match.export_state()
    assert not match.snapshot().mechanics.get(ITEMS).has_root(3)


def test_lottery_pool_is_six_items_and_one_empty_outcome():
    assert len(CATALOG) == 6 and len(OUTCOMES) == len(set(OUTCOMES)) == 7
    assert len(SEEDS) == 7 and set(OUTCOMES) == {*CATALOG, None}


@pytest.mark.parametrize("winner", (*CATALOG, None))
def test_recorded_luck_replays_without_a_new_roll(winner):
    from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay

    match = game(SEEDS[winner])
    recorder = ReplayRecorder.begin(match)
    assert recorder.record(match, ReplayCommand("CAST", W, 3, ability_id="EBISU_LUCK")).accepted
    document = json.loads(json.dumps(recorder.export_state()))
    assert replay(document).export_state() == match.export_state()


def test_uniform_draw_rejects_the_unbalanced_tail(monkeypatch):
    from mobachess_core.mechanic.summoning import Choice, SummonState

    states = []

    def choose(self, count):
        assert count == 1 << 64
        states.append(self.random_state)
        return Choice((1 << 64) - 1 if len(states) == 1 else 13, len(states))

    monkeypatch.setattr(SummonState, "choose", choose)
    index, after = EbisuLuckState().draw(7)
    assert states == [0, 1] and index == 6 and after.random_state == 2
