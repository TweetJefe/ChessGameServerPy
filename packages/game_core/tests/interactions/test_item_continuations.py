from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldChange, GoldState
from mobachess_core.items.continuations import continuation_key, hopeless_king_contact
from mobachess_core.items.state import ITEMS, BoardItem, EquippedItem, ItemState
from mobachess_core.items.turn_limits import ITEM_TURN_LIMITS, ItemTurnLimits
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, Position, Side


def position(kind: str, side: Side, gold: int = 0, hand: bool = False, limits: bool = True) -> Game:
    pieces = [
        Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
        Piece(2, Side.BLACK, Body.KING, Position(2, 2)),
    ]
    if kind == "double":
        pieces += [
            Piece(3, Side.BLACK, Body.QUEEN, Position(1, 0)),
            Piece(4, Side.BLACK, Body.QUEEN, Position(0, 1)),
        ]
    else:
        pieces += [Piece(3, Side.BLACK, Body.QUEEN, Position(1, 1 if kind == "queen" else 2))]
    if side is Side.BLACK:
        pieces = [
            replace(
                p, side=p.side.opponent, position=Position(7 - p.position.row, p.position.column)
            )
            for p in pieces
            if p.position is not None
        ]
    items = ItemState(inventory=(EquippedItem(1, 0, "WITHERED_BRANCH"),)) if hand else ItemState()
    wallet = GoldState(
        white_halves=gold if side is Side.WHITE else 0,
        black_halves=gold if side is Side.BLACK else 0,
    )
    return Game.from_pieces(
        tuple(pieces),
        active=side,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates()
        .with_state(GOLD, wallet)
        .with_state(ITEMS, items)
        .with_state(ITEM_TURN_LIMITS, ItemTurnLimits(enabled=limits)),
    )


@pytest.mark.parametrize("side", list(Side))
@pytest.mark.parametrize("gold", [0, 2, 6, 10, 12, 20, 40])
def test_one_item_use_cannot_rescue_queen_mate_regardless_of_gold(side: Side, gold: int) -> None:
    game = position("queen", side, gold)
    before = game.export_state()
    assert not game._finishable(game._context(), side, False, True)
    assert game.export_state() == before
    game._evaluate()
    assert game.snapshot().outcome.finished
    assert game.snapshot().outcome.reason == "CHECKMATE"


@pytest.mark.parametrize("side", list(Side))
def test_legacy_unlimited_rules_keep_two_pocket_warrior_rescue_executable(side: Side) -> None:
    game = position("queen", side, 12, limits=False)
    row = 0 if side is Side.WHITE else 7
    assert game.buy_item(side, 1, "POCKET_WARRIOR").accepted
    assert game.use_item(side, 1, 0, Position(row, 1)).accepted
    assert game.buy_item(side, 4, "POCKET_WARRIOR").accepted
    assert game.use_item(side, 4, 0, Position(row, 2)).accepted
    assert game.move(side, 5, Position(1 if side is Side.WHITE else 6, 1)).accepted
    assert not game._in_check(game._context(), side)
    assert game.snapshot().move_used


@pytest.mark.parametrize("side", list(Side))
def test_rich_double_contact_mate_is_certified_before_exhaustive_item_tree(
    side: Side, monkeypatch: pytest.MonkeyPatch
) -> None:
    import mobachess_core.core.game as module

    game = position("double", side, 200)
    assert hopeless_king_contact(game._context(), side, False)

    def unexpected_items(*args: object, **kwargs: object) -> object:
        raise AssertionError("Certified mate entered combinatorial item search")

    monkeypatch.setattr(module, "item_continuations", unexpected_items)
    game._evaluate()
    assert game.snapshot().outcome.reason == "CHECKMATE"


@pytest.mark.parametrize("side", list(Side))
@pytest.mark.parametrize("hand", [False, True])
def test_only_branch_in_hand_or_shop_prevents_stalemate_and_remains_usable(
    side: Side, hand: bool
) -> None:
    empty = position("stalemate", side)
    empty._evaluate()
    assert empty.snapshot().outcome.reason == "STALEMATE"
    game = position("stalemate", side, 0 if hand else 2, hand=hand)
    assert not hopeless_king_contact(game._context(), side, False)
    game._evaluate()
    assert not game.snapshot().outcome.finished
    if not hand:
        assert game.buy_item(side, 1, "WITHERED_BRANCH").accepted
    assert game.use_item(side, 1, 0, Position(1 if side is Side.WHITE else 6, 1)).accepted
    assert game.move(side, 1, Position(1 if side is Side.WHITE else 6, 0)).accepted


def test_transposition_key_ignores_only_ledger_and_item_tuple_order() -> None:
    game = position("queen", Side.WHITE, 20)
    base = game._context()
    items = ItemState(
        branches=(
            BoardItem(Side.WHITE, Position(3, 3), 3),
            BoardItem(Side.BLACK, Position(4, 4), 3),
        )
    )
    first = replace(base, mechanics=base.mechanics.with_state(ITEMS, items))
    second = replace(
        first,
        mechanics=first.mechanics.with_state(
            ITEMS, replace(items, branches=items.branches[::-1])
        ).with_state(
            GOLD,
            replace(
                base.mechanics.get(GOLD),
                history=(GoldChange(1, "PURCHASE", Side.WHITE, 1, None, 2),),
            ),
        ),
    )
    assert continuation_key(first, False, True) == continuation_key(second, False, True)
    paid = replace(second, mechanics=second.mechanics.with_state(GOLD, GoldState(white_halves=18)))
    assert continuation_key(first, False, True) != continuation_key(paid, False, True)
    assert continuation_key(first, False, True) != continuation_key(first, True, True)
    assert continuation_key(first, False, True) != continuation_key(first, False, False)


def test_continuation_key_preserves_purchase_and_use_budgets() -> None:
    game = position("queen", Side.WHITE, 20)
    base = game._context()
    for limits in (ItemTurnLimits(purchase_turn=1), ItemTurnLimits(use_turn=1)):
        used = replace(base, mechanics=base.mechanics.with_state(ITEM_TURN_LIMITS, limits))
        assert continuation_key(base, False, True) != continuation_key(used, False, True)
