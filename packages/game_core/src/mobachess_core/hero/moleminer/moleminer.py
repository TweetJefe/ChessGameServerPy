from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.moleminer.mines import MINES, MineCell
from mobachess_core.hero.moleminer.rules import MoleminerRules
from mobachess_core.state.models import Body


@dataclass(frozen=True, init=False)
class MoleminerHero(ResourceHero):
    rules: MoleminerRules = MoleminerRules()

    def __init__(self, rules: MoleminerRules = MoleminerRules()) -> None:
        super().__init__(
            "MOLEMINER",
            Body.PAWN,
            "PLANT_MINE",
            rules.mine_cooldown,
            rules.ultimate_captures,
            "DETONATE",
            frozenset((Body.PAWN, Body.BISHOP, Body.KNIGHT, Body.ROOK, Body.QUEEN)),
        )
        object.__setattr__(self, "rules", rules)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        assert actor.position is not None
        if request.ability_id == "PLANT_MINE":
            state = context.mechanics.get(MINES)
            cells = dict(state.cells)
            if actor.position in cells:
                return HeroEffect("TERRAIN_OCCUPIED")
            cells[actor.position] = MineCell(actor.id, context.turn_number)
            return HeroEffect(
                cost=AbilityCost(cooldown=self.rules.mine_cooldown),
                mechanics=context.mechanics.with_state(
                    MINES, replace(state, cells=tuple(sorted(cells.items())))
                ),
            )
        assert request.target is not None
        dr, dc = (
            abs(actor.position.row - request.target.row),
            abs(actor.position.column - request.target.column),
        )
        if max(dr, dc) > context.spell_range(actor, 3) or dr and dc and dr != dc:
            return HeroEffect("ABILITY_OUT_OF_RANGE")
        return HeroEffect(
            updates=(replace(actor, position=request.target),),
            cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
            post_entry=(actor.id, request.target),
        )
