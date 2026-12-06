from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.strix.rules import StrixRules
from mobachess_core.history.positions import POSITION_HISTORY
from mobachess_core.state.models import Body, GameEvent
from mobachess_core.turn.state import TURN_FLOW, PendingSkip, TurnFlowState


@dataclass(frozen=True, init=False)
class StrixHero(ResourceHero):
    rules: StrixRules = StrixRules()

    def __init__(self, rules: StrixRules = StrixRules()) -> None:
        super().__init__(
            "STRIX",
            Body.PAWN,
            "strix.rewind",
            rules.rewind_cooldown,
            rules.ultimate_captures,
            "strix.timeSkip",
            frozenset((Body.PAWN, Body.KNIGHT, Body.BISHOP, Body.ROOK, Body.QUEEN)),
        )
        object.__setattr__(self, "rules", rules)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        if request.ability_id == "strix.timeSkip":
            if context.mechanics.get(TURN_FLOW).pending is not None:
                return HeroEffect("INVALID_ABILITY_TARGET")
            pending = PendingSkip(actor.id, context.turn_number + 1, actor.side.opponent)
            return HeroEffect(
                cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
                mechanics=context.mechanics.with_state(TURN_FLOW, TurnFlowState(pending)),
                events=(
                    GameEvent(
                        0,
                        "MECHANIC_EFFECT",
                        0,
                        actor.id,
                        from_position=actor.position,
                        to_position=actor.position,
                        effect_type="turnFlow.requested",
                        effect_attributes=(
                            ("source", str(actor.id)),
                            ("turn", str(pending.turn)),
                            ("side", pending.side.value),
                        ),
                    ),
                ),
            )
        target = next(
            (
                p
                for p in context.pieces.values()
                if p.position == request.target and p.position is not None
            ),
            None,
        )
        if target is None:
            return HeroEffect("INVALID_ABILITY_TARGET")
        if target is not None and context.magic_immune(target, actor):
            return HeroEffect("MAGIC_IMMUNE")
        assert actor.position is not None and target.position is not None
        if max(
            abs(actor.position.row - target.position.row),
            abs(actor.position.column - target.position.column),
        ) > context.spell_range(actor, 2):
            return HeroEffect("ABILITY_OUT_OF_RANGE")
        destination = context.mechanics.get(POSITION_HISTORY).two_completed_turns_ago(
            target, context.turn_number
        )
        if (
            destination is None
            or destination == target.position
            or any(p.position == destination for p in context.pieces.values())
        ):
            return HeroEffect("INVALID_ABILITY_TARGET")
        return HeroEffect(
            updates=(replace(target, position=destination),),
            ability_event_target=(target.id, destination),
            cost=AbilityCost(cooldown=self.rules.rewind_cooldown),
            events=(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    target.id,
                    target.position,
                    destination,
                    effect_type="strix.rewound",
                    effect_attributes=(
                        ("source", str(actor.id)),
                        ("target", str(target.id)),
                        ("fromRow", str(target.position.row)),
                        ("fromColumn", str(target.position.column)),
                        ("toRow", str(destination.row)),
                        ("toColumn", str(destination.column)),
                    ),
                ),
            ),
        )
