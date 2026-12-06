from dataclasses import replace

from mobachess_core.creation.state import CREATION
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.hero.shiva.mechanic import SHIVA
from mobachess_core.state.models import REMOVED, GameEvent, PieceStatus, Side


def lifecycle(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    if phase not in (LifecyclePhase.CAN_END, LifecyclePhase.END_TURN):
        return HeroEffect()
    state = context.mechanics.get(SHIVA)
    creation = context.mechanics.get(CREATION)
    keep, updates, events, dismissed = [], [], [], set(creation.dismissed)
    for lotus in state.lotuses:
        piece = context.pieces.get(lotus.id)
        if (
            lotus.until > context.turn_number
            or piece is not None
            and piece.status not in REMOVED
            and (piece.potted or context.blocks(piece, "CAPTURE"))
        ):
            keep.append(lotus)
            continue
        if piece is not None and piece.status not in REMOVED:
            updates.append(replace(piece, position=None, status=PieceStatus.REPLACED))
            dismissed.add(piece.id)
            if phase is LifecyclePhase.END_TURN:
                events.append(
                    GameEvent(
                        0,
                        "MECHANIC_EFFECT",
                        0,
                        piece.id,
                        from_position=lotus.square,
                        to_position=lotus.square,
                        effect_type="creation.removed",
                        effect_attributes=(("id", str(piece.id)),),
                    )
                )
        if phase is LifecyclePhase.END_TURN:
            events.append(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    lotus.id,
                    from_position=lotus.square,
                    to_position=lotus.square,
                    effect_type="shiva.expired",
                    effect_attributes=(("id", str(lotus.id)),),
                )
            )
    mechanics = context.mechanics.with_state(SHIVA, replace(state, lotuses=tuple(keep)))
    mechanics = mechanics.with_state(CREATION, replace(creation, dismissed=frozenset(dismissed)))
    return HeroEffect(updates=tuple(updates), events=tuple(events), mechanics=mechanics)
