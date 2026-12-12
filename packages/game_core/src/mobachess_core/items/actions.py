"""Prepare purchases and item uses without mutating the live game or its clock."""

from dataclasses import replace

from mobachess_core.core.action_engine import ActionEngine, Context, Prepared
from mobachess_core.economy.gold import GOLD, GoldChange
from mobachess_core.economy.rules import ECONOMY_RULES
from mobachess_core.items.catalog import CATALOG, SIGHT_TURNS, SLOTS
from mobachess_core.items.state import ITEMS, BoardItem, EquippedItem, distance
from mobachess_core.items.turn_limits import ITEM_TURN_LIMITS
from mobachess_core.state.models import Body, GameEvent, Piece, Position, Side


def holder(context: Context, side: Side, piece_id: int) -> Piece | None:
    if type(piece_id) is not int:
        return None
    return next(
        (
            p
            for p in context.pieces
            if p.id == piece_id and p.side is side and p.position is not None
        ),
        None,
    )


def prepare_purchase(context: Context, side: Side, piece_id: int, item_id: str) -> Prepared:
    actor = holder(context, side, piece_id)
    if actor is None:
        return Prepared("INVALID_ITEM_OWNER")
    if not isinstance(item_id, str) or item_id not in CATALOG:
        return Prepared("UNKNOWN_ITEM")
    if not context.mechanics.get(ECONOMY_RULES).can_buy_items(actor):
        return Prepared("SHOP_REQUIRES_HERO_OR_KING")
    limits = context.mechanics.get(ITEM_TURN_LIMITS)
    if not limits.can_purchase(context.turn_number):
        return Prepared("PURCHASE_LIMIT_REACHED")
    items = context.mechanics.get(ITEMS)
    if item_id == "WITHERED_BRANCH" and not items.remaining_branches(side):
        return Prepared("OUT_OF_STOCK")
    if item_id == "POCKET_WARRIOR" and not items.remaining_warriors(side):
        return Prepared("OUT_OF_STOCK")
    if item_id == "PIRATES_SIGHT" and not items.remaining_sights(side):
        return Prepared("OUT_OF_STOCK")
    slot = next((s for s in range(SLOTS) if items.get_slot(piece_id, s) is None), None)
    if slot is None:
        return Prepared("INVENTORY_FULL")
    gold = context.mechanics.get(GOLD)
    price = context.mechanics.get(ECONOMY_RULES).item_price(item_id) * 2
    if not gold.enabled or gold.balance(side) < price:
        return Prepared("INSUFFICIENT_GOLD")
    paid = gold.apply(GoldChange(context.turn_number, "PURCHASE", side, piece_id, None, price))
    equipped = items.equip(EquippedItem(piece_id, slot, item_id), side)
    mechanics = context.mechanics.with_state(GOLD, paid).with_state(ITEMS, equipped)
    if limits.enabled:
        mechanics = mechanics.with_state(ITEM_TURN_LIMITS, limits.purchased(context.turn_number))
    return Prepared("SUCCESS", replace(context, mechanics=mechanics))


def nearby(square: Position, include_center: bool = True) -> tuple[Position, ...]:
    return tuple(
        Position(row, column)
        for row in range(max(0, square.row - 1), min(8, square.row + 2))
        for column in range(max(0, square.column - 1), min(8, square.column + 2))
        if include_center or (row, column) != (square.row, square.column)
    )


def prepare_use(
    context: Context,
    engine: ActionEngine,
    side: Side,
    piece_id: int,
    slot: int,
    target: Position | None = None,
) -> Prepared:
    actor = holder(context, side, piece_id)
    if actor is None or actor.position is None:
        return Prepared("INVALID_ITEM_OWNER")
    items = context.mechanics.get(ITEMS)
    equipped = items.get_slot(piece_id, slot) if type(slot) is int and 0 <= slot < SLOTS else None
    if equipped is None:
        return Prepared("EMPTY_ITEM_SLOT")
    item_id = equipped.item_id
    if item_id == "LOST_TELESCOPE":
        return Prepared("PASSIVE_ITEM")
    limits = context.mechanics.get(ITEM_TURN_LIMITS)
    if not limits.can_use(context.turn_number):
        return Prepared("ITEM_USE_LIMIT_REACHED")
    if CATALOG[item_id].targeted != (target is not None):
        return Prepared("INVALID_ITEM_TARGET")
    if target is not None and (
        not isinstance(target, Position)
        or type(target.row) is not int
        or type(target.column) is not int
        or not (0 <= target.row < 8 and 0 <= target.column < 8)
        or distance(actor.position, target) > 1
    ):
        return Prepared("INVALID_ITEM_TARGET")

    pieces = {p.id: p for p in context.pieces}
    effects = engine.registry.context(pieces, context.turn_number, context.mechanics, side)
    if (
        actor.potted
        or actor.boxed_through_turn
        or actor.stunned_through_turn
        or effects.blocks(actor, "ITEMS")
    ):
        return Prepared("ITEM_OWNER_DISABLED")

    if limits.enabled:
        context = replace(
            context,
            mechanics=context.mechanics.with_state(
                ITEM_TURN_LIMITS, limits.used(context.turn_number)
            ),
        )
    updated = items.consume(equipped)
    turn = context.turn_number
    events: tuple[GameEvent, ...] = ()
    if item_id == "GINSENGS_ROOT":
        charged = engine.registry.charge(actor)
        if charged.ultimate_charge == actor.ultimate_charge:
            return Prepared("ITEM_EFFECT_ACTIVE")
        context = replace(
            context,
            pieces=tuple(charged if p.id == piece_id else p for p in context.pieces),
        )
        events = (
            GameEvent(
                0,
                "MECHANIC_EFFECT",
                0,
                actor.id,
                from_position=actor.position,
                to_position=actor.position,
                effect_type="items.ginseng_root_used",
            ),
        )
    elif item_id == "KINGS_IMMUNITY":
        if items.immune(piece_id):
            return Prepared("ITEM_EFFECT_ACTIVE")
        updated = replace(updated, immunities=items.immunities + ((piece_id, turn + 4),))
    elif item_id == "PIRATES_SIGHT":
        assert target is not None
        if any(s.owner is side and s.position == target for s in items.sights):
            return Prepared("INVALID_ITEM_TARGET")
        updated = replace(
            updated, sights=items.sights + (BoardItem(side, target, turn + 2 * SIGHT_TURNS),)
        )
    else:
        assert target is not None
        if target in context.board or target in items.obstacles():
            return Prepared("INVALID_ITEM_TARGET")
        if item_id == "WITHERED_BRANCH":
            updated = replace(
                updated, branches=items.branches + (BoardItem(side, target, turn + 2),)
            )
        elif item_id == "POCKET_WARRIOR":
            new_id = max(pieces) + 1
            if len(pieces) >= 100_000 or new_id >= 1 << 63:
                return Prepared("PIECE_LIMIT")
            pieces[new_id] = Piece(new_id, side, Body.PAWN, target)
            updated = replace(updated, resting_pawns=updated.resting_pawns + ((new_id, turn + 2),))
            summoned = replace(context, mechanics=context.mechanics.with_state(ITEMS, updated))
            return engine.settle_item_summon(summoned, pieces, side, new_id)
    return Prepared(
        "SUCCESS",
        replace(context, mechanics=context.mechanics.with_state(ITEMS, updated)),
        events=events,
    )
