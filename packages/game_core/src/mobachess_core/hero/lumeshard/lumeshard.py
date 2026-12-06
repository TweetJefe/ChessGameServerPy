from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.lumeshard.rules import LumeshardRules
from mobachess_core.state.models import Body, Piece, Position


@dataclass(frozen=True, init=False)
class LumeshardHero(ResourceHero):
    def __init__(self, rules: LumeshardRules = LumeshardRules()) -> None:
        super().__init__(
            "LUMESHARD",
            Body.BISHOP,
            "LASER",
            rules.laser_cooldown,
            rules.ultimate_captures,
            "TELEPORT",
        )
        object.__setattr__(self, "rules", rules)

    rules: LumeshardRules = LumeshardRules()

    def initialize(self, actor: Piece) -> Piece:
        if actor.starting_color is None and actor.position is not None:
            return replace(actor, starting_color=(actor.position.row + actor.position.column) % 2)
        return actor

    def validate(self, actor: Piece) -> None:
        super().validate(actor)
        if actor.starting_color not in (0, 1):
            raise ValueError("Lumeshard needs starting color")

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        if request.destination is not None:
            return HeroEffect("INVALID_ABILITY_TARGET")
        if not isinstance(request.target, Position):
            return HeroEffect("OUT_OF_BOUNDS")
        if not 0 <= request.target.row < 8 or not 0 <= request.target.column < 8:
            return HeroEffect("OUT_OF_BOUNDS")
        target = next((p for p in context.pieces.values() if p.position == request.target), None)
        if request.ability_id == "TELEPORT":
            if target is not None:
                return HeroEffect("INVALID_ABILITY_TARGET")
            if (request.target.row + request.target.column) % 2 != actor.starting_color:
                return HeroEffect("WRONG_SQUARE_COLOR")
            return HeroEffect(
                updates=(replace(actor, position=request.target),),
                cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
            )
        if target is None or target.side is actor.side:
            return HeroEffect("INVALID_ABILITY_TARGET")
        if target is not None and context.magic_immune(target, actor):
            return HeroEffect("MAGIC_IMMUNE")
        if target.body is Body.KING:
            return HeroEffect("KING_IMMUNE")
        if target.potted:
            return HeroEffect("POTTED")
        assert actor.position is not None
        if max(
            abs(request.target.row - actor.position.row),
            abs(request.target.column - actor.position.column),
        ) > context.spell_range(actor, 3):
            return HeroEffect("ABILITY_OUT_OF_RANGE")
        return HeroEffect(
            updates=(
                replace(target, blind_turns=max(target.blind_turns, self.rules.blindness_turns)),
            ),
            cost=AbilityCost(cooldown=self.rules.laser_cooldown),
        )
