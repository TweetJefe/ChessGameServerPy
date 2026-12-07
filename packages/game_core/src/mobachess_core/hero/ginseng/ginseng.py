from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.ginseng.rules import GinsengRules
from mobachess_core.mechanic.spells import SPELLS
from mobachess_core.state.models import Body, Piece, Position


@dataclass(frozen=True, init=False)
class GinsengHero(ResourceHero):
    rules: GinsengRules = GinsengRules()

    def __init__(self, rules: GinsengRules = GinsengRules()) -> None:
        super().__init__(
            "GINSENG",
            Body.BISHOP,
            "DISPLACE",
            rules.displacement_cooldown,
            rules.ultimate_captures,
            "COPY_SPELL",
            frozenset((Body.BISHOP, Body.KNIGHT, Body.ROOK, Body.EGG)),
        )
        object.__setattr__(self, "rules", rules)

    def initialize(self, actor: Piece) -> Piece:
        if actor.starting_color is None and actor.position is not None:
            return replace(
                actor,
                starting_color=(actor.position.row + actor.position.column) % 2,
                cooldown=actor.cooldown
                or (self.rules.displacement_cooldown if self.rules.starts_on_cooldown else 0),
            )
        return actor

    def requests(
        self, context: HeroActionContext, actor: Piece, ability_id: str, borrowed: bool = False
    ) -> tuple[AbilityRequest, ...]:
        if ability_id != "DISPLACE":
            return tuple(
                AbilityRequest(actor.id, ability_id, p.position, borrowed=borrowed)
                for p in context.pieces.values()
                if p.position is not None
                and (
                    p.id in dict(context.mechanics.get(SPELLS).last_used) or p.hero_id == "ILLUSION"
                )
            )
        assert actor.position is not None
        occupied = {p.position for p in context.pieces.values() if p.position is not None}
        return tuple(
            AbilityRequest(
                actor.id,
                ability_id,
                p.position,
                Position(p.position.row + dr, p.position.column + dc),
                borrowed,
            )
            for p in context.pieces.values()
            if p.position is not None
            and p.body is not Body.KING
            and distance(actor.position, p.position) <= context.spell_range(actor, 3)
            for dr in (-1, 0, 1)
            for dc in (-1, 0, 1)
            if (dr or dc)
            and 0 <= p.position.row + dr < 8
            and 0 <= p.position.column + dc < 8
            and Position(p.position.row + dr, p.position.column + dc) not in occupied
        )

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        target = next(
            (
                p
                for p in context.pieces.values()
                if p.position == request.target and p.position is not None
            ),
            None,
        )
        if target is not None and context.magic_immune(target, actor):
            return HeroEffect("MAGIC_IMMUNE")
        if request.ability_id == "COPY_SPELL":
            if (
                target is None
                or target.side is actor.side
                or target.hero_id is None
                or target.body is Body.KING
            ):
                return HeroEffect("INVALID_ABILITY_TARGET")
            if target.hero_id != "ILLUSION" and target.id not in dict(
                context.mechanics.get(SPELLS).last_used
            ):
                return HeroEffect("NO_USED_ABILITY")
            return HeroEffect(cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures))
        if target is None:
            return HeroEffect("INVALID_ABILITY_TARGET")
        if target.body is Body.KING:
            return HeroEffect("KING_IMMUNE")
        assert actor.position is not None and target.position is not None
        if distance(actor.position, target.position) > context.spell_range(actor, 3):
            return HeroEffect("ABILITY_OUT_OF_RANGE")
        destination = request.destination
        if destination is None or not 0 <= destination.row < 8 or not 0 <= destination.column < 8:
            return HeroEffect("OUT_OF_BOUNDS")
        if distance(target.position, destination) != 1 or any(
            p.position == destination for p in context.pieces.values()
        ):
            return HeroEffect("INVALID_ABILITY_TARGET")
        return HeroEffect(
            updates=(replace(target, position=destination),),
            cost=AbilityCost(cooldown=self.rules.displacement_cooldown),
        )

    def validate(self, actor: Piece) -> None:
        super().validate(actor)
        if actor.body is Body.KING or actor.body is Body.WARD:
            raise ValueError("Invalid Ginseng body")


def distance(a: Position, b: Position) -> int:
    return max(abs(a.row - b.row), abs(a.column - b.column))
