from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.izba.rules import IzbaRules
from mobachess_core.hero.izba.summon_reaction import spawn
from mobachess_core.state.models import Body, Position


@dataclass(frozen=True, init=False)
class IzbaHero(ResourceHero):
    rules: IzbaRules = IzbaRules()

    def __init__(self, rules: IzbaRules = IzbaRules()) -> None:
        super().__init__(
            "IZBA", Body.ROOK, "SUMMON_YAGA", 0, rules.ultimate_captures, "SUMMON_YAGA"
        )
        object.__setattr__(self, "rules", rules)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        assert actor.position is not None
        board = {p.position: p for p in context.pieces.values() if p.position is not None}
        first = 0 if actor.side.value == "WHITE" else 6
        home = tuple(Position(r, c) for r in range(first, first + 2) for c in range(8))
        cells = tuple(s for s in home if s not in board)
        if not cells:
            cells = tuple(
                s
                for s in home
                if board[s].body is not Body.KING
                and not board[s].potted
                and not context.blocks(board[s], "CAPTURE")
                and not context.magic_immune(board[s], actor)
            )
        effect = spawn(context, actor, cells, "ULTIMATE", self.rules, actor.position)
        return replace(
            effect, cost=AbilityCost(cooldown=0, ultimate_charge=self.rules.ultimate_captures)
        )
