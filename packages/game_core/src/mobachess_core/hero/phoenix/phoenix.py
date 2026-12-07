from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.phoenix.mechanic import PHOENIX, Incubation, attributes
from mobachess_core.hero.phoenix.rules import PhoenixRules
from mobachess_core.state.models import Body, GameEvent


@dataclass(frozen=True, init=False)
class PhoenixHero(ResourceHero):
    rules: PhoenixRules = PhoenixRules()

    def __init__(self, rules: PhoenixRules = PhoenixRules()) -> None:
        super().__init__(
            "PHOENIX",
            Body.KNIGHT,
            "phoenix.rebirth",
            rules.return_cooldown,
            rules.ultimate_captures,
            "phoenix.rebirth",
            frozenset((Body.KNIGHT, Body.EGG)),
        )
        object.__setattr__(self, "rules", rules)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        state = context.mechanics.get(PHOENIX)
        if actor.id in dict(state.eggs):
            return HeroEffect("INVALID_ABILITY_TARGET")
        assert actor.hero_id is not None
        record = Incubation(
            actor.hero_id, actor.body, context.turn_number + 2 * self.rules.egg_turns
        )
        state = replace(
            state,
            eggs=state.eggs + ((actor.id, record),),
            shells=tuple((i, r) for i, r in state.shells if i != actor.id) + ((actor.id, record),),
        )
        return HeroEffect(
            updates=(replace(actor, body=Body.EGG),),
            cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
            mechanics=context.mechanics.with_state(PHOENIX, state),
            events=(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    from_position=actor.position,
                    to_position=actor.position,
                    effect_type="phoenix.egg",
                    effect_attributes=attributes(record),
                ),
            ),
        )
