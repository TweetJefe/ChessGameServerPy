from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.leshy.mechanic import LESHY
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.state.models import GameEvent, Side


def lifecycle(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    if phase not in (LifecyclePhase.CAN_END, LifecyclePhase.END_TURN):
        return HeroEffect()
    previous = context.mechanics.get(LESHY)
    state = previous.expire(context.turn_number)
    events = (
        (
            GameEvent(
                0,
                "MECHANIC_EFFECT",
                0,
                effect_type="leshy.expired",
                effect_attributes=(("turn", str(context.turn_number)),),
            ),
        )
        if state != previous and phase is LifecyclePhase.END_TURN
        else ()
    )
    return HeroEffect(mechanics=context.mechanics.with_state(LESHY, state), events=events)
