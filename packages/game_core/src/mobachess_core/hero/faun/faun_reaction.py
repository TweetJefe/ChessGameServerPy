from dataclasses import replace

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.faun.mechanic import FAUN
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.state.models import Piece, PieceStatus, Position, Side


def project(context: HeroActionContext, viewer: Side) -> HeroEffect:
    state = context.mechanics.get(FAUN)
    hidden = {
        piece_id
        for piece_id, _ in state.invisible
        if context.pieces[piece_id].side is not viewer
        and (
            context.registry is None
            or context.registry.hidden(context, context.pieces[piece_id], viewer)
        )
    }
    return HeroEffect(
        updates=tuple(
            replace(
                context.pieces[i],
                position=None,
                status=PieceStatus.CAPTURED,
                blind_turns=0,
                stunned_through_turn=0,
                stored_piece_id=None,
            )
            for i in hidden
        ),
        mechanics=context.mechanics.with_state(
            FAUN,
            replace(state, invisible=tuple((i, e) for i, e in state.invisible if i not in hidden)),
        ),
    )


def silence(context: HeroActionContext, actor: Piece, ability_id: str) -> str:
    return "SILENCED" if context.mechanics.get(FAUN).silenced(actor, context) else "SUCCESS"


def action(context: HeroActionContext, actor: Piece, ability_id: str | None) -> HeroEffect:
    if ability_id is None:
        return HeroEffect()
    state = context.mechanics.get(FAUN)
    return HeroEffect(
        mechanics=context.mechanics.with_state(
            FAUN,
            replace(
                state,
                invisible=tuple((i, e) for i, e in state.invisible if i != actor.id),
            ),
        )
    )


def capture(
    context: HeroActionContext, victim: Piece, killer_id: int, square: Position
) -> HeroEffect:
    state = context.mechanics.get(FAUN)
    return HeroEffect(
        mechanics=context.mechanics.with_state(
            FAUN,
            replace(
                state,
                invisible=tuple(
                    (i, e) for i, e in state.invisible if i not in (victim.id, killer_id)
                ),
            ),
        )
    )


def lifecycle(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    state = context.mechanics.get(FAUN)
    if phase is LifecyclePhase.END_TURN:
        state = replace(
            state,
            clouds=tuple(c for c in state.clouds if c.expires_after_turn > context.turn_number),
            invisible=tuple(
                (i, e) for i, e in state.invisible if e.expires_after_turn > context.turn_number
            ),
        )
    if phase is LifecyclePhase.SETTLED:
        state = replace(
            state,
            invisible=tuple(
                (i, e)
                for i, e in state.invisible
                if context.pieces[i].status
                not in (PieceStatus.CAPTURED, PieceStatus.DESTROYED, PieceStatus.REPLACED)
                and not context.pieces[i].potted
            ),
        )
    return HeroEffect(mechanics=context.mechanics.with_state(FAUN, state))
