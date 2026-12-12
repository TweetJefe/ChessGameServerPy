from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldState
from mobachess_core.economy.rules import ECONOMY_RULES, EconomyRules
from mobachess_core.hero.clownganger.mechanic import CLOWN, ClownState, Illusion
from mobachess_core.items.state import ITEMS, EquippedItem, ItemState
from mobachess_core.items.views import item_view
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def match(body=Body.ROOK, hero=None, profile=EconomyRules(), inventory=()):
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(6, 7)),
            Piece(3, W, body, Position(2, 2), hero),
        ),
        mechanics=MechanicStates()
        .with_state(GOLD, GoldState(white_halves=100))
        .with_state(ECONOMY_RULES, profile)
        .with_state(ITEMS, ItemState(inventory=inventory)),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )


@pytest.mark.parametrize("body", (Body.PAWN, Body.KNIGHT, Body.BISHOP, Body.ROOK, Body.QUEEN))
def test_ordinary_piece_cannot_buy_and_refusal_preserves_money_stock_and_budget(body):
    game = match(body)
    before = game.export_state()
    assert game.buy_item(W, 3, "WITHERED_BRANCH").code == "SHOP_REQUIRES_HERO_OR_KING"
    assert game.export_state() == before
    assert game.buy_item(W, 1, "WITHERED_BRANCH").accepted
    assert game.snapshot().economy.white_halves == 96


@pytest.mark.parametrize(
    "body,hero", ((Body.ROOK, "PUDGE"), (Body.PAWN, "STRIX"), (Body.QUEEN, "CHRONOMLIN"))
)
def test_hero_can_buy_including_a_promoted_hero(body, hero):
    game = match(body, hero)
    assert game.buy_item(W, 3, "POCKET_WARRIOR").accepted
    assert game.snapshot().economy.white_halves == 90
    assert game.snapshot().mechanics.get(ITEMS).inventory == (EquippedItem(3, 0, "POCKET_WARRIOR"),)


def test_illusion_is_not_a_hero_buyer():
    game = Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, W, Body.KNIGHT, Position(3, 3), "CLOWNGANGER"),
            Piece(4, W, Body.KNIGHT, Position(4, 3), "ILLUSION"),
        ),
        mechanics=MechanicStates()
        .with_state(GOLD, GoldState(white_halves=100))
        .with_state(CLOWN, ClownState(illusions=(Illusion(4, 3, Position(4, 3), 1, 5),))),
        clock=lambda: 0,
    )
    assert game.buy_item(W, 4, "WITHERED_BRANCH").code == "SHOP_REQUIRES_HERO_OR_KING"
    assert game.buy_item(W, 3, "WITHERED_BRANCH").accepted


def test_existing_item_on_ordinary_piece_can_still_be_used():
    game = match(inventory=(EquippedItem(3, 0, "WITHERED_BRANCH"),))
    assert game.use_item(W, 3, 0, Position(2, 3)).accepted
    assert not game.snapshot().mechanics.get(ITEMS).inventory


@pytest.mark.parametrize("restricted", (False, True))
def test_match_shop_policy_survives_both_codecs_and_replay(restricted):
    profile = replace(EconomyRules(), hero_shop_only=restricted)
    game = match(profile=profile)
    state = game.export_state()
    assert StateEncoder().encode(state) == encode_value(state)
    restored = Game.restore_state(decode_value(encode_value(state)), clock=lambda: 0)
    assert item_view(restored.snapshot(), W)["hero_shop_only"] is restricted
    recorder = ReplayRecorder.begin(restored)
    result = recorder.record(restored, ReplayCommand("BUY_ITEM", W, 3, item_id="WITHERED_BRANCH"))
    assert result.accepted is (not restricted)
    assert replay(recorder.export_state()).export_state() == restored.export_state()


def test_old_profile_without_flag_keeps_previous_shop_and_exact_encoding():
    old = replace(EconomyRules(), hero_shop_only=False)
    encoded = encode_value(old)
    assert "hero_shop_only" not in str(encoded)
    assert decode_value(encoded) == old
    assert StateEncoder().encode(old) == encoded
    game = match(profile=decode_value(encoded))
    assert game.buy_item(W, 3, "WITHERED_BRANCH").accepted
