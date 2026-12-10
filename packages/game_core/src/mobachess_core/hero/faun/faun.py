from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.faun.mechanic import FAUN, Cloud, Invisibility
from mobachess_core.hero.faun.rules import FaunRules
from mobachess_core.state.models import Body


@dataclass(frozen=True, init=False)
class FaunHero(ResourceHero):
    rules: FaunRules = FaunRules()

    def __init__(self, rules: FaunRules = FaunRules()) -> None:
        super().__init__(
            "FAUN",
            Body.KNIGHT,
            "CLOUD",
            rules.cloud_cooldown,
            rules.ultimate_captures,
            "INVISIBILITY",
        )
        object.__setattr__(self, "rules", rules)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        state = context.mechanics.get(FAUN)
        if request.ability_id == "CLOUD":
            assert request.target is not None and actor.position is not None
            dr, dc = (
                abs(request.target.row - actor.position.row),
                abs(request.target.column - actor.position.column),
            )
            radius = context.spell_range(actor, 2)
            if self.rules.diamond_cast:
                in_range = dr + dc <= radius
            else:
                in_range = max(dr, dc) <= radius and (dr == 0 or dc == 0 or dr == dc)
            if not in_range:
                return HeroEffect("ABILITY_OUT_OF_RANGE")
            state = replace(
                state,
                clouds=state.clouds
                + (
                    Cloud(
                        actor.id,
                        request.target,
                        context.turn_number,
                        context.turn_number + 2 * self.rules.cloud_turns,
                    ),
                ),
            )
            cost = AbilityCost(cooldown=self.rules.cloud_cooldown)
        else:
            state = replace(
                state,
                invisible=tuple((i, e) for i, e in state.invisible if i != actor.id)
                + (
                    (
                        actor.id,
                        Invisibility(
                            context.turn_number,
                            context.turn_number + 2 * self.rules.invisibility_turns,
                        ),
                    ),
                ),
            )
            cost = AbilityCost(ultimate_charge=self.rules.ultimate_captures)
        return HeroEffect(cost=cost, mechanics=context.mechanics.with_state(FAUN, state))
