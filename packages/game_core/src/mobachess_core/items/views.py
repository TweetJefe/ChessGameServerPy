"""Recipient-specific shop and inventory projection."""

from dataclasses import replace
from typing import Any

from mobachess_core.economy.rules import ECONOMY_RULES
from mobachess_core.hero.clownganger.mechanic import CLOWN
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.faun.mechanic import FAUN
from mobachess_core.items.catalog import CATALOG, SLOTS
from mobachess_core.items.state import ITEMS, BoardItem
from mobachess_core.items.turn_limits import ITEM_TURN_LIMITS
from mobachess_core.state.models import REMOVED, GameSnapshot, PieceStatus, Side


def without_sight_reveal(context: HeroActionContext, side: Side) -> HeroActionContext:
    """Presentation probe: retain every reveal source except the viewer's Sight."""
    items = context.mechanics.get(ITEMS)
    remaining = tuple(s for s in items.sights if s.owner is not side)
    if remaining == items.sights:
        return context
    return replace(
        context, mechanics=context.mechanics.with_state(ITEMS, replace(items, sights=remaining))
    )


def visible_sights(context: HeroActionContext, side: Side) -> tuple[BoardItem, ...]:
    assert context.registry is not None
    return tuple(
        s
        for s in context.mechanics.get(ITEMS).sights
        if s.owner is side or context.registry.reveals(context, side, s.position, "SIGHT")
    )


def _board_item(item: BoardItem) -> dict[str, Any]:
    return {
        "owner": item.owner.value,
        "position": {"row": item.position.row, "column": item.position.column},
        "expires_on_turn": item.expires_on_turn,
    }


def item_view(
    snapshot: GameSnapshot, side: Side, context: HeroActionContext | None = None
) -> dict[str, Any]:
    items = snapshot.mechanics.get(ITEMS)
    invisible = dict(snapshot.mechanics.get(FAUN).invisible)
    if (items.sights or invisible) and context is None:
        context = default_registry().context(
            {p.id: p for p in snapshot.pieces},
            snapshot.turn_number,
            snapshot.mechanics,
            snapshot.active,
        )
    own = [p.id for p in snapshot.pieces if p.side is side and p.status not in REMOVED]
    visible = own + [
        p.id
        for p in snapshot.pieces
        if p.side is not side
        and p.status is PieceStatus.BOARD
        and p.position is not None
        and (
            p.id not in invisible
            or (
                context is not None
                and context.registry is not None
                and context.registry.reveals(context, side, p.position, "INVISIBILITY")
            )
        )
    ]
    opponents = {p.id for p in snapshot.pieces if p.side is not side}
    origins = {
        illusion.id: illusion.source_id
        for illusion in snapshot.mechanics.get(CLOWN).illusions
        if illusion.id in opponents
    }
    equipped = {(i.piece_id, i.slot): i.item_id for i in items.inventory}
    immunities = dict(items.immunities)
    limits = snapshot.mechanics.get(ITEM_TURN_LIMITS)
    active = snapshot.active is side
    unassisted = without_sight_reveal(context, side) if context else None
    return {
        "catalog": [
            {
                "item_id": key,
                "name": item.name,
                "price": snapshot.mechanics.get(ECONOMY_RULES).item_price(key),
                "targeted": item.targeted,
            }
            for key, item in CATALOG.items()
        ],
        "hero_shop_only": snapshot.mechanics.get(ECONOMY_RULES).hero_shop_only,
        "branch_stock": items.remaining_branches(side),
        "pocket_warrior_stock": items.remaining_warriors(side),
        "pirates_sight_stock": items.remaining_sights(side),
        "purchase_used": active and not limits.can_purchase(snapshot.turn_number),
        "item_use_used": active and not limits.can_use(snapshot.turn_number),
        "inventories": [
            {"piece_id": i, "slots": [equipped.get((origins.get(i, i), s)) for s in range(SLOTS)]}
            for i in visible
        ],
        "branches": [_board_item(b) for b in items.branches],
        "sights": [
            {
                **_board_item(s),
                "revealed_by_sight": s.owner is not side
                and unassisted is not None
                and unassisted.registry is not None
                and not unassisted.registry.reveals(unassisted, side, s.position, "SIGHT"),
            }
            for s in visible_sights(context, side)
        ]
        if context
        else [],
        "effects": [
            {"piece_id": i, "root_ready": items.has_root(i), "immune_until": immunities.get(i)}
            for i in own
            if items.has_root(i) or items.immune(i)
        ],
    }
