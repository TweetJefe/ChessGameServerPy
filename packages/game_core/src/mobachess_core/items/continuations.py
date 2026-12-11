"""Item actions that can make an otherwise blocked MOBA turn playable."""

from collections.abc import Iterator
from dataclasses import replace

from mobachess_core.core.action_engine import ActionEngine, Context
from mobachess_core.economy.gold import GOLD
from mobachess_core.economy.rules import ECONOMY_RULES
from mobachess_core.hero.faun.mechanic import FAUN
from mobachess_core.hero.moleminer.mines import MINES
from mobachess_core.items.actions import nearby, prepare_purchase, prepare_use
from mobachess_core.items.catalog import CATALOG, SLOTS
from mobachess_core.items.state import ITEMS
from mobachess_core.items.terrain import prepare_destroy
from mobachess_core.rules import chess as rules
from mobachess_core.state.models import REMOVED, Body, Piece, Position, Side


def item_continuations(
    context: Context, engine: ActionEngine, side: Side, move_used: bool, ability_remaining: bool
) -> Iterator[tuple[Context, bool]]:
    items = context.mechanics.get(ITEMS)
    balance = context.mechanics.get(GOLD).balance(side)
    if not (items.sights or items.inventory or balance >= 2):
        return
    for actor in context.board.values():
        if actor.side is not side or actor.position is None:
            continue
        if not move_used:
            for sight in items.sights:
                if sight.owner is side:
                    continue
                hit = prepare_destroy(context, engine, side, actor.id, sight.position)
                if hit.context is not None:
                    yield hit.context, True

        inventory = {i.item_id: i.slot for i in items.inventory if i.piece_id == actor.id}
        for item_id, item in CATALOG.items():
            owned = item_id in inventory
            source = context
            if owned:
                slot = inventory[item_id]
                if item_id == "LOST_TELESCOPE":
                    continue
            else:
                if context.mechanics.get(ECONOMY_RULES).item_price(item_id) * 2 > balance:
                    continue
                if item_id in ("LOST_TELESCOPE", "GINSENGS_ROOT") and (
                    not ability_remaining or actor.hero_id is None
                ):
                    continue
                if (
                    item_id == "PIRATES_SIGHT"
                    and not items.sights
                    and not context.mechanics.get(FAUN).invisible
                    and not context.mechanics.get(MINES).cells
                ):
                    continue
                if item_id == "KINGS_IMMUNITY" and not any(
                    p.side is not side and p.hero_id for p in context.pieces
                ):
                    continue
                buy = prepare_purchase(context, side, actor.id, item_id)
                if buy.context is None:
                    continue
                source = buy.context
                if item_id == "LOST_TELESCOPE":
                    yield source, move_used
                    continue
                slot = next(s for s in range(SLOTS) if items.get_slot(actor.id, s) is None)

            targets = nearby(actor.position) if item.targeted else (None,)
            for target in targets:
                use = prepare_use(source, engine, side, actor.id, slot, target)
                if use.context is not None:
                    yield use.context, move_used


def continuation_key(context: Context, move_used: bool, ability_remaining: bool) -> object | None:
    """Deduplicate legality-equivalent paths, without retaining purchase audit order.

    The ledger is an output-only audit trail; wallets and bounty marks remain in
    the key. Item tuple order affects neither blockers, slots nor active effects.
    Custom unhashable mechanic states fall back to exhaustive search.
    """
    items = context.mechanics.get(ITEMS)
    ordered = replace(
        items,
        inventory=tuple(sorted(items.inventory, key=lambda i: (i.piece_id, i.slot))),
        branches=tuple(
            sorted(items.branches, key=lambda b: (b.owner, b.position, b.expires_on_turn))
        ),
        sights=tuple(sorted(items.sights, key=lambda s: (s.owner, s.position, s.expires_on_turn))),
        immunities=tuple(sorted(items.immunities)),
    )
    mechanics = context.mechanics.with_state(ITEMS, ordered).with_state(
        GOLD, replace(context.mechanics.get(GOLD), history=())
    )
    key = (replace(context, mechanics=mechanics), move_used, ability_remaining)
    try:
        hash(key)
    except TypeError:
        return None
    return key


def hopeless_king_contact(context: Context, side: Side, move_used: bool) -> bool:
    """Exact impossibility certificate for a lone orthodox king, not a depth cut.

    With no heroes or reactive mechanics, items only add blockers/pawns. They
    cannot stop adjacent slider checks, knights, pawns or kings. After the move
    budget is spent no enemy can be removed; before it, a summoned pawn can
    remove at most one checker. King landings are checked after their capture.
    All other positions keep the complete item/move/ability search.
    """
    if any(p.hero_id is not None and p.status not in REMOVED for p in context.pieces) or any(
        key.name
        not in {
            "economy",
            "items",
            "positionHistory",
            "turnIncome",
            "economyRules",
            "itemTurnLimits",
            "ebisuLuck",
            "bolotnikVolley",
        }
        and value != key.default
        for key, value in context.mechanics.entries
    ):
        return False
    board = context.board
    friendly = [p for p in board.values() if p.side is side]
    if len(friendly) != 1 or friendly[0].body is not Body.KING:
        return False
    king = friendly[0]
    if king.boxed_through_turn or king.position is None:
        return False

    def fixed_attackers(square: Position, captured: int | None = None) -> list[Piece]:
        result = []
        for enemy in board.values():
            if enemy.side is side or enemy.id == captured or enemy.position is None:
                continue
            dr, dc = (
                abs(enemy.position.row - square.row),
                abs(enemy.position.column - square.column),
            )
            if max(dr, dc) > 1 and not (
                enemy.body in (Body.KNIGHT, Body.ARCHBISHOP) and (dr, dc) in ((1, 2), (2, 1))
            ):
                continue
            if rules.attacked({enemy.position: enemy}, square, side.opponent):
                result.append(enemy)
        return result

    checkers = fixed_attackers(king.position)
    if move_used:
        return bool(checkers)
    if len(checkers) < 2:
        return False
    for square in nearby(king.position, include_center=False):
        victim = board.get(square)
        if victim is not None and victim.body is Body.KING:
            continue
        if not fixed_attackers(square, victim.id if victim else None):
            return False
    return True
