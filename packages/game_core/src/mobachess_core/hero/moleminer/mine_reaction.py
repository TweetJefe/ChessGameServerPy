from dataclasses import replace

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import CaptureEffect, HeroEffect
from mobachess_core.hero.moleminer.mines import MINES, Blast, Trigger
from mobachess_core.state.models import Body, GameEvent, Piece, Position, Side


def attributes(actor: int, target: int, square: Position) -> tuple[tuple[str, str], ...]:
    cell = chr(97 + square.column) + str(square.row + 1)
    return (("source", str(actor)), ("target", str(target)), ("from", cell), ("to", cell))


def project(context: HeroActionContext, viewer: Side) -> HeroEffect:
    state = context.mechanics.get(MINES)
    return HeroEffect(
        mechanics=context.mechanics.with_state(
            MINES,
            replace(
                state,
                cells=tuple(
                    (s, c)
                    for s, c in state.cells
                    if context.pieces[c.owner_id].side is viewer
                    or context.registry is not None
                    and context.registry.reveals(context, viewer, s, "MINE")
                ),
            ),
        )
    )


def king_path(context: HeroActionContext, actor: Piece, target: Position) -> str:
    if actor.body is not Body.KING or actor.position is None:
        return "SUCCESS"
    squares = [target]
    if abs(target.column - actor.position.column) == 2:
        squares.append(
            Position(
                actor.position.row,
                actor.position.column + (1 if target.column > actor.position.column else -1),
            )
        )
    cells = dict(context.mechanics.get(MINES).cells)
    return (
        "KING_IMMUNE"
        if any(
            s in cells
            and context.pieces[cells[s].owner_id].side is not actor.side
            and not context.magic_immune(actor, context.pieces[cells[s].owner_id])
            for s in squares
        )
        else "SUCCESS"
    )


def entry(
    before: HeroActionContext, context: HeroActionContext, immediate: tuple[int, ...]
) -> HeroEffect:
    state = context.mechanics.get(MINES)
    cells = dict(state.cells)
    for piece in sorted(context.pieces.values(), key=lambda p: p.id):
        if (
            piece.position is None
            or piece.potted
            or piece.boxed_through_turn
            or piece.id in before.pieces
            and before.pieces[piece.id].position == piece.position
        ):
            continue
        mine = cells.get(piece.position)
        if (
            mine is None
            or context.pieces[mine.owner_id].side is piece.side
            or context.blocks(context.pieces[mine.owner_id], "PASSIVES")
            or context.blocks(piece, "CAPTURE")
        ):
            continue
        if piece.body is Body.KING and not context.magic_immune(
            piece, context.pieces[mine.owner_id]
        ):
            return HeroEffect("KING_IMMUNE")
        del cells[piece.position]
        state = replace(
            state,
            cells=tuple(sorted(cells.items())),
            triggers=state.triggers
            + (Trigger(mine.owner_id, piece.id, piece.position, context.turn_number),),
        )
        mechanics = context.mechanics.with_state(MINES, state)
        intercepted = (
            context.registry.capture_intercept(
                replace(context, mechanics=mechanics), piece, mine.owner_id, piece.position
            )
            if context.registry is not None
            and not context.magic_immune(piece, context.pieces[mine.owner_id])
            else None
        )
        if intercepted is not None and intercepted.code != "SUCCESS":
            return intercepted
        return HeroEffect(
            mechanics=(intercepted.mechanics if intercepted is not None else None) or mechanics,
            events=(
                GameEvent(
                    0,
                    "MINE_TRIGGER",
                    0,
                    mine.owner_id,
                    piece.id,
                    piece.position,
                    piece.position,
                    effect_type="legacy.mine_trigger",
                    effect_attributes=attributes(mine.owner_id, piece.id, piece.position),
                ),
            )
            + (
                tuple(
                    replace(
                        e,
                        from_position=piece.position,
                        effect_attributes=tuple(
                            (
                                k,
                                chr(97 + piece.position.column) + str(piece.position.row + 1)
                                if k == "from"
                                else v,
                            )
                            for k, v in e.effect_attributes
                        ),
                    )
                    for e in intercepted.events
                )
                if intercepted is not None
                else ()
            ),
            captures=()
            if intercepted is not None or context.magic_immune(piece, context.pieces[mine.owner_id])
            else (CaptureEffect(piece.id, mine.owner_id, piece.position, "MINE", "MINE_CAPTURE"),),
        )
    return HeroEffect()


def blast(context: HeroActionContext, actor_id: int, landing: Position) -> HeroEffect:
    state = context.mechanics.get(MINES)
    area = Blast(actor_id, context.turn_number, landing, landing)
    actor = context.pieces[actor_id]
    victims = tuple(
        p
        for p in sorted(context.pieces.values(), key=lambda p: p.id)
        if p.position is not None
        and area.contains(p.position)
        and p.body is not Body.KING
        and not p.potted
        and not p.boxed_through_turn
        and not context.blocks(p, "CAPTURE")
        and not context.magic_immune(p, actor)
    )
    mechanics = context.mechanics.with_state(MINES, replace(state, blasts=state.blasts + (area,)))
    captures: list[CaptureEffect] = []
    illusion_events: list[GameEvent] = []
    for victim in victims:
        assert victim.position is not None
        intercepted = (
            context.registry.capture_intercept(
                replace(context, mechanics=mechanics), victim, actor_id, victim.position
            )
            if context.registry is not None
            else None
        )
        if intercepted is not None:
            if intercepted.code != "SUCCESS":
                return intercepted
            mechanics = intercepted.mechanics or mechanics
            illusion_events.extend(
                replace(
                    e,
                    from_position=victim.position,
                    effect_attributes=tuple(
                        (
                            k,
                            chr(97 + victim.position.column) + str(victim.position.row + 1)
                            if k == "from"
                            else v,
                        )
                        for k, v in e.effect_attributes
                    ),
                )
                for e in intercepted.events
            )
        else:
            captures.append(
                CaptureEffect(
                    victim.id,
                    actor_id,
                    victim.position,
                    "BLAST",
                    "BLAST_CAPTURE" if victim.side is not actor.side else "BLAST_DEATH",
                )
            )
    return HeroEffect(
        mechanics=mechanics,
        events=(
            GameEvent(
                0,
                "BLAST_AREA",
                0,
                actor_id,
                actor_id,
                from_position=landing,
                to_position=landing,
                effect_type="legacy.blast_area",
                effect_attributes=attributes(actor_id, actor_id, landing),
            ),
        )
        + tuple(illusion_events),
        captures=tuple(captures),
        simultaneous=True,
    )
