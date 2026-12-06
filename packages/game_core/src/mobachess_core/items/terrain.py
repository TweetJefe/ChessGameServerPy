"""A stationary ordinary attack on a visible enemy Pirate's Sight."""

from dataclasses import replace

from mobachess_core.core.action_engine import ActionEngine, Context, Prepared
from mobachess_core.items.state import ITEMS
from mobachess_core.rules import chess
from mobachess_core.state.models import Position, Side


def prepare_destroy(
    context: Context, engine: ActionEngine, side: Side, piece_id: int, target: Position
) -> Prepared:
    if (
        type(piece_id) is not int
        or not isinstance(target, Position)
        or (
            type(target.row) is not int
            or type(target.column) is not int
            or not chess.inside(target)
        )
    ):
        return Prepared("SIGHT_UNAVAILABLE")
    pieces = {p.id: p for p in context.pieces}
    actor = pieces.get(piece_id)
    if actor is None or actor.side is not side or actor.position is None:
        return Prepared("INVALID_ITEM_OWNER")
    if actor.blind_turns:
        return Prepared("BLINDED_CANNOT_CAPTURE")
    if actor.stunned_through_turn:
        return Prepared("STUNNED")
    if actor.potted or actor.boxed_through_turn:
        return Prepared("ITEM_OWNER_DISABLED")
    effects = engine.registry.context(pieces, context.turn_number, context.mechanics, side)
    if effects.blocks(actor, "ORDINARY_MOVE") or effects.blocks(actor, "ATTACK"):
        return Prepared("ROOTED")
    items = context.mechanics.get(ITEMS)
    if not any(s.owner is side.opponent and s.position == target for s in items.sights) or not (
        engine.registry.reveals(effects, side, target, "SIGHT")
    ):
        return Prepared("SIGHT_UNAVAILABLE")
    board = context.board
    other_attackers = frozenset(
        p.id for p in pieces.values() if p.side is side and p.id != piece_id
    )
    if not chess.attacked(
        board, target, side, effects.movement_obstacles(side), other_attackers, effects.passage
    ):
        return Prepared("ILLEGAL_MOVEMENT")
    if chess.in_check(
        board,
        side,
        effects.movement_obstacles(side.opponent),
        effects.attack_disabled,
        effects.passage,
    ):
        return Prepared("KING_IN_CHECK")
    following = replace(
        context,
        ep=None,
        mechanics=context.mechanics.with_state(ITEMS, items.remove_sight(side.opponent, target)),
    )
    return Prepared("SUCCESS", following, capture=True)
