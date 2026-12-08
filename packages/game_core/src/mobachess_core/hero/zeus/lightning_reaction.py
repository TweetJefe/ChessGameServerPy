from mobachess_core.creation.state import CREATION
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.hero.zeus.lightning import LIGHTNING
from mobachess_core.mechanic.summoning import SUMMONS
from mobachess_core.state.models import Body, PieceStatus, Side


def lifecycle(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    if phase not in (LifecyclePhase.END_TURN, LifecyclePhase.SETTLED):
        return HeroEffect()
    state = context.mechanics.get(LIGHTNING)
    if phase is LifecyclePhase.END_TURN:
        state = state.expire(context.turn_number)
    state = state.clean(context.pieces)
    return HeroEffect(mechanics=context.mechanics.with_state(LIGHTNING, state))


def validate(context: HeroActionContext) -> None:
    born = {birth.id for birth in context.mechanics.get(CREATION).births}
    if sum(p.hero_id == "ZEUS" and p.id not in born for p in context.pieces.values()) > 1:
        raise ValueError("Only one Zeus per match")
    if (
        any(p.hero_id == "ZEUS" for p in context.pieces.values())
        and not context.mechanics.get(SUMMONS).enabled
    ):
        raise ValueError("Zeus requires saved random state")
    state = context.mechanics.get(LIGHTNING)
    if any(c.expires_after_turn < context.turn_number for c in (*state.charges, *state.temporary)):
        raise ValueError("Expired lightning grant")
    for c in state.aggregate_charges():
        actor, target = context.pieces.get(c.caster_id), context.pieces.get(c.target_id)
        if (
            actor is None
            or not context.owns_effect(actor, "ZEUS")
            or target is None
            or target.side is actor.side
            or target.body is Body.KING
            or target.potted
            or target.status
            in (
                PieceStatus.CAPTURED,
                PieceStatus.DESTROYED,
                PieceStatus.REPLACED,
                PieceStatus.DISSOLVED,
            )
            or not 1 <= c.count <= 2
        ):
            raise ValueError("Invalid lightning ownership, count or lifetime")
