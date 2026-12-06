from dataclasses import replace

from mobachess_core.creation.state import RevivalPlan
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.hero.sunwukong.mechanic import CLASSIC, WUKONG
from mobachess_core.state.models import REMOVED, GameEvent, Piece, Side


def lifecycle(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    if phase not in (LifecyclePhase.CAN_END, LifecyclePhase.END_TURN):
        return HeroEffect()
    state = context.mechanics.get(WUKONG)
    forms = dict(state.forms)
    updates, events = [], []
    for identity, form in sorted(state.forms):
        if form.until > context.turn_number:
            continue
        piece = context.pieces[identity]
        after = (
            form.original if piece.status not in REMOVED and piece.body in CLASSIC else piece.body
        )
        updates.append(replace(piece, body=after))
        del forms[identity]
        if phase is LifecyclePhase.END_TURN:
            events.append(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    identity,
                    from_position=piece.position,
                    to_position=piece.position,
                    effect_type="sunwukong.revert",
                    effect_attributes=(("before", piece.body.value), ("after", after.value)),
                )
            )
    return HeroEffect(
        updates=tuple(updates),
        events=tuple(events),
        mechanics=context.mechanics.with_state(
            WUKONG, replace(state, forms=tuple(sorted(forms.items())))
        ),
    )


def revival(context: HeroActionContext, corpse: Piece) -> RevivalPlan | None:
    if corpse.hero_id != "SUN_WUKONG":
        return None
    cooldown = max(
        (
            p.cooldown
            for p in context.pieces.values()
            if p.hero_id == corpse.hero_id and p.side is corpse.side and p.status not in REMOVED
        ),
        default=0,
    )
    return RevivalPlan(corpse.body, corpse.starting_color, cooldown)
