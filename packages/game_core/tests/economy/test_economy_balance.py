"""Награды, цены, прежний профиль экономики и неизменный пассивный доход."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, BountyMark, GoldState
from mobachess_core.economy.rules import ECONOMY_RULES, LEGACY_ECONOMY, EconomyRules
from mobachess_core.items.views import item_view
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def match(victim=None, rules=None, gold=GoldState(), active=W):
    mechanics = MechanicStates().with_state(GOLD, gold)
    if rules is not None:
        mechanics = mechanics.with_state(ECONOMY_RULES, rules)
    pieces = [
        Piece(1, W, Body.KING, Position(0, 7)),
        Piece(2, B, Body.KING, Position(7, 7)),
        Piece(3, W, Body.ROOK, Position(1, 0), "PUDGE"),
    ]
    if victim:
        pieces.append(victim)
    return Game.from_pieces(
        pieces, mechanics=mechanics, clock=lambda: 0, castling_rights=frozenset(), active=active
    )


@pytest.mark.parametrize(
    "body,hero,halves",
    [
        (Body.PAWN, None, 1),
        (Body.PAWN, "STRIX", 2),
        (Body.KNIGHT, None, 3),
        (Body.BISHOP, None, 3),
        (Body.ROOK, None, 5),
        (Body.QUEEN, None, 6),
        (Body.ARCHBISHOP, "SUPERNOVA", 6),
        (Body.WARD, None, 1),
    ],
)
def test_actual_capture_pays_current_reward_and_keeps_egg_supernova_at_three(body, hero, halves):
    game = match(Piece(4, B, body, Position(3, 0), hero))
    assert game.move(W, 3, Position(3, 0)).accepted
    gold = game.snapshot().economy
    assert gold.white_halves == halves
    assert gold.history[-1].base_halves == halves


@pytest.mark.parametrize(
    "item,price",
    [
        ("WITHERED_BRANCH", 2),
        ("PIRATES_SIGHT", 3),
        ("POCKET_WARRIOR", 5),
        ("GINSENGS_ROOT", 7),
        ("LOST_TELESCOPE", 5),
        ("KINGS_IMMUNITY", 9),
    ],
)
def test_shop_advertises_exact_price_and_purchase_checks_and_charges_it(item, price):
    game = match(gold=GoldState(white_halves=price * 2 - 1))
    catalog = item_view(game.snapshot(), W)["catalog"]
    assert next(i for i in catalog if i["item_id"] == item)["price"] == price
    before = game.export_state()
    assert not game.buy_item(W, 3, item).accepted
    assert game.export_state() == before
    game = match(gold=GoldState(white_halves=price * 2))
    assert game.buy_item(W, 3, item).accepted
    assert game.snapshot().economy.white_halves == 0
    assert game.snapshot().economy.history[-1].base_halves == price * 2


def test_bounty_bonus_is_not_halved_with_base_reward():
    gold = GoldState(marks=(BountyMark(3, 4, 5),))
    game = match(Piece(4, B, Body.PAWN, Position(3, 0)), gold=gold)
    assert game.move(W, 3, Position(3, 0)).accepted
    reward = game.snapshot().economy.history[-1]
    assert reward.base_halves == 1 and reward.bounty_halves == 3


@pytest.mark.parametrize("profile", [EconomyRules(), LEGACY_ECONOMY])
def test_current_and_old_profiles_survive_checkpoint_incremental_and_replay(profile):
    game = match(
        Piece(4, B, Body.PAWN, Position(3, 0)), rules=profile, gold=GoldState(white_halves=20)
    )
    state = game.export_state()
    assert StateEncoder().encode(state) == encode_value(state)
    restored = Game.restore_state(decode_value(encode_value(state)), clock=lambda: 0)
    recorder = ReplayRecorder.begin(restored)
    assert recorder.record(
        restored, ReplayCommand("BUY_ITEM", W, 3, item_id="WITHERED_BRANCH")
    ).accepted
    assert recorder.record(restored, ReplayCommand("MOVE", W, 3, Position(3, 0))).accepted
    assert (
        restored.snapshot().economy.white_halves
        == 20 - profile.branch_price * 2 + profile.pawn_halves
    )
    assert replay(recorder.export_state()).export_state() == restored.export_state()


def test_archive_without_economy_profile_keeps_old_rewards_and_shop():
    game = match(Piece(4, B, Body.PAWN, Position(3, 0)), gold=GoldState(white_halves=2))
    state = game.export_state()
    mechanics = MechanicStates(
        tuple((k, v) for k, v in state.snapshot.mechanics.entries if k != ECONOMY_RULES)
    )
    old = replace(state, snapshot=replace(state.snapshot, mechanics=mechanics))
    restored = Game.restore_state(decode_value(encode_value(old)), clock=lambda: 0)
    recorder = ReplayRecorder.begin(restored)
    assert recorder.record(
        restored, ReplayCommand("BUY_ITEM", W, 3, item_id="WITHERED_BRANCH")
    ).accepted
    assert recorder.record(restored, ReplayCommand("MOVE", W, 3, Position(3, 0))).accepted
    assert restored.snapshot().economy.white_halves == 2
    assert replay(recorder.export_state()).export_state() == restored.export_state()


def test_capturing_real_phoenix_egg_still_pays_three_gold():
    game = match(Piece(4, B, Body.KNIGHT, Position(3, 0), "PHOENIX", ultimate_charge=2), active=B)
    assert game.cast(B, 4, "phoenix.rebirth").accepted
    assert game.move(B, 2, Position(6, 7)).accepted
    assert game.end_turn(B).accepted
    assert game.move(W, 3, Position(3, 0)).accepted
    assert game.snapshot().economy.white_halves == 6


def test_crows_half_gold_passive_and_bounty_stay_additive_to_reduced_reward():
    game = Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 7)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, W, Body.PAWN, Position(1, 1), "BOUNTY_CROW"),
            Piece(4, B, Body.PAWN, Position(2, 2)),
        ),
        mechanics=MechanicStates().with_state(GOLD, GoldState(marks=(BountyMark(3, 4, 5),))),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    assert game.move(W, 3, Position(2, 2)).accepted
    reward = game.snapshot().economy.history[-1]
    assert (reward.base_halves, reward.bounty_halves, reward.passive_halves) == (1, 3, 1)
    assert game.snapshot().economy.white_halves == 5
