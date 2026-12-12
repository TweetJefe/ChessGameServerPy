from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldState
from mobachess_core.items.state import ITEMS, BoardItem, EquippedItem, ItemState
from mobachess_core.items.views import item_view
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.state.models import Body, GameMode, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def sq(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - ord("a"))


def game(wallet: int = 100, mode: GameMode = GameMode.MOBA, items: ItemState = ItemState()) -> Game:
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, sq("a1")),
            Piece(2, B, Body.KING, sq("h8")),
            Piece(3, W, Body.ROOK, sq("c3"), "PUDGE"),
            Piece(4, B, Body.ROOK, sq("f6"), "PUDGE"),
        ),
        mechanics=MechanicStates()
        .with_state(GOLD, GoldState(white_halves=wallet, black_halves=wallet))
        .with_state(ITEMS, items),
        clock=lambda: 0,
        mode=mode,
        castling_rights=frozenset(),
    )


def advance(match: Game, actor: int, square: str) -> None:
    side = match.snapshot().active
    assert match.move(side, actor, sq(square)).accepted
    assert match.end_turn(side).accepted


@pytest.mark.parametrize(
    ("item_id", "price"),
    [
        ("WITHERED_BRANCH", 2),
        ("GINSENGS_ROOT", 7),
        ("PIRATES_SIGHT", 3),
        ("LOST_TELESCOPE", 5),
        ("KINGS_IMMUNITY", 9),
        ("POCKET_WARRIOR", 5),
    ],
)
def test_shop_spends_exact_price_once_and_rejects_insufficient_funds(
    item_id: str, price: int
) -> None:
    match = game(price * 2 + 1)
    assert match.buy_item(W, 3, item_id).accepted
    state = match.snapshot()
    assert state.economy.white_halves == 1
    assert state.economy.black_halves == price * 2 + 1
    assert state.economy.history[-1].kind == "PURCHASE"
    assert state.mechanics.get(ITEMS).inventory == (EquippedItem(3, 0, item_id),)
    assert not match.buy_item(W, 3, item_id).accepted
    assert match.snapshot() == state


def test_slots_are_per_holder_copies_do_not_stack_and_side_stock_does_not_refill() -> None:
    match = game()
    for index in range(3):
        assert match.buy_item(W, 3, "WITHERED_BRANCH").accepted
        advance(match, 1, "b1" if index % 2 == 0 else "a1")
        advance(match, 2, "g8" if index % 2 == 0 else "h8")
    initial = match.snapshot()
    assert match.buy_item(W, 3, "PIRATES_SIGHT").code == "INVENTORY_FULL"
    assert match.buy_item(W, 1, "WITHERED_BRANCH").code == "OUT_OF_STOCK"
    assert match.snapshot() == initial
    assert match.use_item(W, 3, 1, sq("d3")).accepted
    assert match.buy_item(W, 3, "POCKET_WARRIOR").accepted
    me = item_view(match.snapshot(), W)
    assert next(i for i in me["inventories"] if i["piece_id"] == 3)["slots"] == [
        "WITHERED_BRANCH",
        "POCKET_WARRIOR",
        "WITHERED_BRANCH",
    ]
    assert item_view(match.snapshot(), B)["branch_stock"] == 3
    assert me["branch_stock"] == 0
    advance(match, 1, "a1")
    assert match.buy_item(B, 4, "WITHERED_BRANCH").accepted
    assert match.snapshot().mechanics.get(ITEMS).branches
    advance(match, 2, "h8")
    assert not match.snapshot().mechanics.get(ITEMS).branches
    assert match.buy_item(W, 1, "WITHERED_BRANCH").code == "OUT_OF_STOCK"


def test_items_respect_turn_owner_and_mode() -> None:
    match = game()
    before = match.snapshot()
    for side, owner, item in [
        (W, 4, "PIRATES_SIGHT"),
        (B, 4, "PIRATES_SIGHT"),
        (W, True, "PIRATES_SIGHT"),
        (W, 1, "UNKNOWN"),
        (W, 99, "WITHERED_BRANCH"),
    ]:
        assert not match.buy_item(side, owner, item).accepted
    assert match.snapshot() == before
    classic = game(mode=GameMode.CLASSIC)
    assert classic.buy_item(W, 1, "POCKET_WARRIOR").code == "UNSUPPORTED_ACTION"


def test_pocket_warrior_uses_empty_neighbour_and_preserves_move_and_spell_budget() -> None:
    match = game()
    assert match.buy_item(W, 3, "POCKET_WARRIOR").accepted
    before = match.snapshot()
    for position in ("c3", "a7", "a1"):
        assert not match.use_item(W, 3, 0, sq(position)).accepted
    assert not match.use_item(W, 3, True, sq("d4")).accepted
    assert match.snapshot() == before
    targets = match.visible_item_targets(W, 3, 0)
    assert len(targets) == 8 and sq("d4") in targets
    assert match.use_item(W, 3, 0, sq("d4")).accepted
    spawned = next(p for p in match.snapshot().pieces if p.position == sq("d4"))
    assert (spawned.side, spawned.body, spawned.hero_id) == (W, Body.PAWN, None)
    assert not match.snapshot().ability_used and not match.snapshot().move_used
    assert match.end_turn(W).code == "MOVE_REQUIRED"
    assert not match.legal_moves(W, spawned.id)
    assert match.move(W, spawned.id, sq("d5")).code == "ROOTED"
    assert match.move(W, 3, sq("c4")).accepted
    assert match.buy_item(W, 3, "PIRATES_SIGHT").code == "PURCHASE_LIMIT_REACHED"
    assert match.end_turn(W).accepted
    advance(match, 2, "g8")
    assert match.buy_item(W, 3, "PIRATES_SIGHT").accepted
    assert match.use_item(W, 3, 0, sq("c3")).accepted


def test_timed_items_survive_recovery_and_expire_on_owner_turn_boundaries() -> None:
    match = game(
        items=ItemState(
            inventory=(
                EquippedItem(3, 0, "PIRATES_SIGHT"),
                EquippedItem(3, 1, "KINGS_IMMUNITY"),
            )
        )
    )
    assert match.use_item(W, 3, 0, sq("c3")).accepted
    assert match.use_item(W, 3, 1).code == "ITEM_USE_LIMIT_REACHED"
    advance(match, 1, "b1")
    advance(match, 2, "g8")
    assert match.use_item(W, 3, 1).accepted
    assert item_view(match.snapshot(), B)["sights"] == []
    state = match.export_state()
    match = Game.restore_state(decode_value(encode_value(state)), clock=lambda: 0)
    for actor, dest in ((1, "a1"), (2, "h8"), (1, "b1"), (2, "g8"), (1, "a1"), (2, "h8")):
        advance(match, actor, dest)
        snapshot = match.snapshot()
        items = snapshot.mechanics.get(ITEMS)
        assert items.immune(3) == (snapshot.turn_number < 7)
        assert bool(items.sights) == (snapshot.turn_number < 9)


def test_removing_holder_clears_its_inventory_effects_but_placed_sight_survives() -> None:
    match = game(
        items=ItemState(
            inventory=(EquippedItem(3, 1, "PIRATES_SIGHT"), EquippedItem(3, 2, "LOST_TELESCOPE")),
            immunities=((3, 5),),
        )
    )
    assert match.use_item(W, 3, 1, sq("c3")).accepted
    advance(match, 3, "c6")
    assert match.move(B, 4, sq("c6")).accepted
    items = match.snapshot().mechanics.get(ITEMS)
    assert not items.inventory and not items.immune(3)
    assert items.sights[0].position == sq("c3")
    assert Game.restore_state(match.export_state(), clock=lambda: 0).snapshot() == match.snapshot()


@pytest.mark.parametrize(
    "bad",
    [
        ItemState(inventory=(EquippedItem(105, 0, "WITHERED_BRANCH"),)),
        ItemState(immunities=((3, 1),)),
        ItemState(sights=(BoardItem(W, sq("a1"), 1),)),
        ItemState(branches=(BoardItem(W, sq("h8"), 3),)),
    ],
)
def test_checkpoint_rejects_dangling_or_expired_item_state(bad: ItemState) -> None:
    saved = game().export_state()
    snapshot = replace(saved.snapshot, mechanics=saved.snapshot.mechanics.with_state(ITEMS, bad))
    with pytest.raises(ValueError):
        Game.restore_state(replace(saved, snapshot=snapshot), clock=lambda: 0)
