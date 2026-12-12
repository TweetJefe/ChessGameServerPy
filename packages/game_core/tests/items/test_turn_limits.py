import json
from dataclasses import replace

from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldState
from mobachess_core.items.state import ITEMS, EquippedItem, ItemState
from mobachess_core.items.turn_limits import ITEM_TURN_LIMITS
from mobachess_core.items.views import item_view
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.state.models import Position, Side


def match() -> Game:
    return Game.from_pieces(
        tuple(
            replace(p, hero_id="STRIX") if p.id in (9, 10, 11, 24) else p
            for p in Game(clock=lambda: 0).snapshot().pieces
        ),
        mechanics=MechanicStates()
        .with_state(GOLD, GoldState(white_halves=100, black_halves=100))
        .with_state(ITEMS, ItemState(inventory=(EquippedItem(10, 0, "KINGS_IMMUNITY"),))),
        clock=lambda: 0,
    )


def test_one_purchase_and_use_are_shared_across_all_pieces_but_independent_budgets() -> None:
    game = match()
    w = Side.WHITE
    assert game.buy_item(w, 9, "WITHERED_BRANCH").accepted
    before = game.snapshot()
    assert game.buy_item(w, 10, "LOST_TELESCOPE").code == "PURCHASE_LIMIT_REACHED"
    assert game.snapshot() == before
    assert game.use_item(w, 9, 0, Position(2, 0)).accepted
    before = game.snapshot()
    assert game.use_item(w, 10, 0).code == "ITEM_USE_LIMIT_REACHED"
    assert game.snapshot() == before
    assert not game.visible_item_targets(w, 10, 0)
    assert not before.move_used and not before.ability_used
    assert item_view(before, w)["purchase_used"]
    assert item_view(before, w)["item_use_used"]
    assert not item_view(before, Side.BLACK)["purchase_used"]


def test_rejected_actions_preserve_budgets_and_passive_item_cannot_spend_use() -> None:
    game = match()
    w = Side.WHITE
    assert not game.buy_item(w, 99, "WITHERED_BRANCH").accepted
    assert game.buy_item(w, 9, "LOST_TELESCOPE").accepted
    assert game.use_item(w, 9, 0).code == "PASSIVE_ITEM"
    assert not game.snapshot().mechanics.get(ITEM_TURN_LIMITS).use_turn
    assert game.use_item(w, 10, 0).accepted


def test_limits_survive_checkpoint_and_reset_for_each_players_next_turn() -> None:
    game = match()
    assert game.buy_item(Side.WHITE, 9, "WITHERED_BRANCH").accepted
    assert game.use_item(Side.WHITE, 10, 0).accepted
    restored = Game.restore_state(
        decode_value(json.loads(json.dumps(encode_value(game.export_state())))), clock=lambda: 0
    )
    assert restored.buy_item(Side.WHITE, 11, "WITHERED_BRANCH").code == "PURCHASE_LIMIT_REACHED"
    assert restored.move(Side.WHITE, 10, Position(2, 1)).accepted
    assert restored.end_turn(Side.WHITE).accepted
    assert restored.buy_item(Side.BLACK, 24, "POCKET_WARRIOR").accepted
    assert restored.use_item(Side.BLACK, 24, 0, Position(5, 7)).accepted
    assert restored.snapshot().mechanics.get(ITEM_TURN_LIMITS).use_turn == 2
    assert restored.move(Side.BLACK, 23, Position(5, 6)).accepted
    assert restored.end_turn(Side.BLACK).accepted
    assert restored.buy_item(Side.WHITE, 11, "WITHERED_BRANCH").accepted
    assert restored.use_item(Side.WHITE, 9, 0, Position(2, 0)).accepted


def test_failed_use_does_not_spend_limit_and_previews_do_not_mutate_it() -> None:
    game = match()
    assert game.buy_item(Side.WHITE, 9, "WITHERED_BRANCH").accepted
    before = game.snapshot()
    assert not game.use_item(Side.WHITE, 9, 0, Position(7, 7)).accepted
    assert game.visible_item_targets(Side.WHITE, 9, 0)
    assert game.snapshot() == before
    assert game.use_item(Side.WHITE, 9, 0, Position(2, 0)).accepted
