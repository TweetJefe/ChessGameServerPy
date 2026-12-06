from dataclasses import replace

from mobachess_core.hero.bolotnik.terrain import TERRAIN, TerrainState
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import CaptureEffect, HeroEffect
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.items.state import ITEMS
from mobachess_core.state.models import REMOVED, Body, GameEvent, PieceStatus, Side


def entry(
    before: HeroActionContext, context: HeroActionContext, immediate: tuple[int, ...]
) -> HeroEffect:
    mechanics = context.mechanics
    events: list[GameEvent] = []
    cells = dict(mechanics.get(TERRAIN).cells)
    cells = {
        s: c
        for s, c in cells.items()
        if context.pieces[c.owner_id].status
        not in (PieceStatus.CAPTURED, PieceStatus.DESTROYED, PieceStatus.REPLACED)
    }
    items = mechanics.get(ITEMS)
    survivors = tuple(
        (identity, square)
        for identity, square in items.mud_survivors
        if identity in context.pieces
        and context.pieces[identity].position == square
        and square in cells
    )
    if survivors != items.mud_survivors:
        mechanics = mechanics.with_state(ITEMS, replace(items, mud_survivors=survivors))
    candidates = list(immediate) + [
        p.id
        for p in sorted(context.pieces.values(), key=lambda p: p.id)
        if p.position is not None
        and (p.id not in before.pieces or before.pieces[p.id].position != p.position)
    ]
    for piece_id in candidates:
        entrant = context.pieces[piece_id]
        trap = cells.get(entrant.position) if entrant.position is not None else None
        if (
            trap is None
            or entrant.status is not PieceStatus.BOARD
            or entrant.potted
            or entrant.boxed_through_turn
        ):
            continue
        owner = context.pieces[trap.owner_id]
        if (
            owner.status in REMOVED
            or owner.side is entrant.side
            or owner.potted
            or context.blocks(owner, "PASSIVES")
            or context.blocks(entrant, "CAPTURE")
        ):
            continue
        assert entrant.position is not None
        if context.magic_immune(entrant, owner):
            items = mechanics.get(ITEMS)
            mechanics = mechanics.with_state(
                ITEMS, items.mark_mud_survivor(entrant.id, entrant.position)
            )
            continue
        if entrant.body is Body.KING:
            return HeroEffect("KING_IMMUNE")
        assert entrant.position is not None
        intercepted = (
            context.registry.capture_intercept(
                replace(context, mechanics=mechanics), entrant, owner.id, entrant.position
            )
            if context.registry is not None
            else None
        )
        if intercepted is not None:
            if intercepted.code != "SUCCESS":
                return intercepted
            mechanics = intercepted.mechanics or mechanics
            events.extend(intercepted.events)
            continue
        del cells[entrant.position]
        if trap.kind == "AMBUSH" or owner.status is PieceStatus.HIDDEN_BOG:
            cells = {s: c for s, c in cells.items() if c.owner_id != owner.id or c.kind != "AMBUSH"}
        updates = [replace(owner, position=entrant.position, status=PieceStatus.BOARD)]
        updates.extend(
            replace(p, stored_piece_id=None)
            for p in context.pieces.values()
            if p.stored_piece_id == owner.id
        )
        return HeroEffect(
            updates=tuple(updates),
            events=tuple(events),
            mechanics=mechanics.with_state(TERRAIN, TerrainState(tuple(sorted(cells.items())))),
            captures=(CaptureEffect(entrant.id, owner.id, entrant.position, "BOG", "BOG_CAPTURE"),),
        )
    return HeroEffect(
        events=tuple(events),
        mechanics=mechanics.with_state(TERRAIN, TerrainState(tuple(sorted(cells.items())))),
    )


def lifecycle(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    cells = context.mechanics.get(TERRAIN).cells
    if phase in (LifecyclePhase.CAN_END, LifecyclePhase.END_TURN):
        cells = tuple(
            (s, c)
            for s, c in cells
            if c.kind != "MUD" or c.expires_after_turn > context.turn_number
        )
    if phase is LifecyclePhase.SETTLED:
        cells = tuple(
            (s, c)
            for s, c in cells
            if context.pieces[c.owner_id].status
            not in (PieceStatus.CAPTURED, PieceStatus.DESTROYED, PieceStatus.REPLACED)
        )
    mechanics = context.mechanics.with_state(TERRAIN, TerrainState(cells))
    items = mechanics.get(ITEMS)
    occupied = dict(cells)
    survivors = tuple(
        (identity, square)
        for identity, square in items.mud_survivors
        if identity in context.pieces
        and context.pieces[identity].position == square
        and square in occupied
    )
    if survivors != items.mud_survivors:
        mechanics = mechanics.with_state(ITEMS, replace(items, mud_survivors=survivors))
    return HeroEffect(mechanics=mechanics)
