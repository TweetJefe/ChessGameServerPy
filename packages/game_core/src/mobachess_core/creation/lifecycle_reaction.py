from dataclasses import replace

from mobachess_core.creation.state import CREATION
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.state.models import REMOVED, GameEvent, Side


def lifecycle(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    if phase not in (LifecyclePhase.CAN_END, LifecyclePhase.END_TURN):
        return HeroEffect()
    state = context.mechanics.get(CREATION)
    evolved, updates, events = set(state.evolved), [], []
    for birth in sorted(state.births, key=lambda b: b.id):
        plan = birth.evolution
        piece = context.pieces.get(birth.id)
        caster = context.pieces.get(birth.caster)
        if (
            plan is None
            or birth.id in evolved
            or piece is None
            or caster is None
            or piece.status in REMOVED
            or piece.position is None
            or piece.potted
            or piece.side is not side
        ):
            continue
        deadline = birth.turn + 2 * plan.own_turns - (piece.side is not caster.side)
        if deadline > context.turn_number:
            continue
        changed = replace(
            piece,
            body=plan.body,
            hero_id=plan.hero_id,
            cooldown=0,
            ultimate_charge=0,
            stored_piece_id=None,
            starting_color=None,
        )
        if context.registry is not None:
            changed = context.registry.initialize(changed)
        updates.append(changed)
        evolved.add(piece.id)
        if phase is LifecyclePhase.END_TURN:
            events.append(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    piece.id,
                    from_position=piece.position,
                    to_position=piece.position,
                    effect_type="creation.evolved",
                    effect_attributes=(
                        ("id", str(piece.id)),
                        ("beforeHero", piece.hero_id or "NONE"),
                        ("beforeBody", piece.body.value),
                        ("hero", changed.hero_id or "NONE"),
                        ("body", changed.body.value),
                    ),
                )
            )
    return HeroEffect(
        updates=tuple(updates),
        events=tuple(events),
        mechanics=context.mechanics.with_state(
            CREATION, replace(state, evolved=frozenset(evolved))
        ),
    )
