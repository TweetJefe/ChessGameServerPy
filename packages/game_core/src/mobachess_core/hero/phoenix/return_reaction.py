from dataclasses import replace

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.state.models import Body, GameEvent, PieceStatus


def returned(
    before: HeroActionContext, context: HeroActionContext, events: tuple[GameEvent, ...]
) -> HeroEffect:
    move = next((e for e in events if e.kind == "MOVE"), None)
    if move is None or move.actor_id is None or move.target_id is None:
        return HeroEffect()
    original = before.pieces.get(move.actor_id)
    victim = before.pieces.get(move.target_id)
    actor = context.pieces.get(move.actor_id)
    if (
        original is None
        or original.hero_id != "PHOENIX"
        or original.body is not Body.KNIGHT
        or original.potted
        or context.blocks(original, "PASSIVES")
        or victim is None
        or victim.body is not Body.PAWN
        or actor is None
        or actor.status is not PieceStatus.BOARD
        or any(
            p.position == move.from_position
            for p in context.pieces.values()
            if p.position is not None
        )
    ):
        return HeroEffect()
    return HeroEffect(
        updates=(replace(actor, position=move.from_position),),
        events=(
            GameEvent(
                0,
                "MECHANIC_EFFECT",
                0,
                actor.id,
                victim.id,
                move.to_position,
                move.from_position,
                effect_type="phoenix.return",
                effect_attributes=(("victim", str(victim.id)),),
            ),
        ),
    )
