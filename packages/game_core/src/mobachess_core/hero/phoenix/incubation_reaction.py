from dataclasses import replace

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.hero.phoenix.mechanic import PHOENIX, attributes
from mobachess_core.state.models import REMOVED, Body, GameEvent, PieceStatus, Side


def lifecycle(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    if phase not in (LifecyclePhase.CAN_END, LifecyclePhase.END_TURN):
        return HeroEffect()
    state = context.mechanics.get(PHOENIX)
    eggs, origins = dict(state.eggs), dict(state.origins)
    updates, events = [], []
    for identity, record in sorted(state.eggs):
        egg = context.pieces[identity]
        kind = None
        if egg.status in REMOVED:
            del eggs[identity]
            kind = "phoenix.lost"
        elif (
            egg.status is PieceStatus.BOARD
            and egg.side is side
            and not egg.potted
            and record.until <= context.turn_number
        ):
            egg = replace(
                egg,
                body=Body.ARCHBISHOP,
                hero_id="SUPERNOVA",
                cooldown=0,
                ultimate_charge=0,
                potted=False,
            )
            updates.append(egg)
            del eggs[identity]
            origins[identity] = record.hero
            kind = "phoenix.hatch"
        if kind is not None and phase is LifecyclePhase.END_TURN:
            events.append(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    identity,
                    from_position=egg.position,
                    to_position=egg.position,
                    effect_type=kind,
                    effect_attributes=attributes(record),
                )
            )
    return HeroEffect(
        updates=tuple(updates),
        mechanics=context.mechanics.with_state(
            PHOENIX,
            replace(
                state, eggs=tuple(sorted(eggs.items())), origins=tuple(sorted(origins.items()))
            ),
        ),
        events=tuple(events),
    )
