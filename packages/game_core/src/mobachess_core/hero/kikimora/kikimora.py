from dataclasses import dataclass, replace
from math import gcd

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.kikimora.rules import KikimoraRules
from mobachess_core.state.models import Body, GameEvent, Piece, Position


@dataclass(frozen=True, init=False)
class KikimoraHero(ResourceHero):
    rules: KikimoraRules = KikimoraRules()

    def __init__(self, rules: KikimoraRules = KikimoraRules()) -> None:
        super().__init__(
            "KIKIMORA",
            Body.BISHOP,
            "YARN",
            rules.yarn_cooldown,
            rules.ultimate_captures,
            "CLAY_POT",
        )
        object.__setattr__(self, "rules", rules)

    def _can_link(self, context: HeroActionContext, actor: Piece, target: Piece) -> bool:
        if target.body is Body.KING or target.potted or context.magic_immune(target, actor):
            return False
        return not self.rules.adjacent_yarn or (
            target.body not in (Body.WARD, Body.EGG)
            and not target.boxed_through_turn
            and not context.blocks(target, "CAPTURE")
        )

    def yarn_targets(
        self, context: HeroActionContext, actor: Piece, first: Piece
    ) -> tuple[Piece, ...]:
        assert actor.position is not None and first.position is not None
        if not self._can_link(context, actor, first):
            return (first,)
        dr, dc = (
            first.position.row - actor.position.row,
            first.position.column - actor.position.column,
        )
        divisor = gcd(abs(dr), abs(dc))
        dr, dc = dr // divisor, dc // divisor
        reach = 1 if self.rules.adjacent_yarn else 2
        for n in range(1, reach // max(abs(dr), abs(dc)) + 1):
            square = Position(first.position.row + dr * n, first.position.column + dc * n)
            if not 0 <= square.row < 8 or not 0 <= square.column < 8:
                break
            next_piece = next((p for p in context.pieces.values() if p.position == square), None)
            if next_piece is None:
                continue
            if not self._can_link(context, actor, next_piece):
                break
            return first, next_piece
        return (first,)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        target = next((p for p in context.pieces.values() if p.position == request.target), None)
        if target is None or target.id == actor.id:
            return HeroEffect("INVALID_ABILITY_TARGET")
        if target is not None and context.magic_immune(target, actor):
            return HeroEffect("MAGIC_IMMUNE")
        if target.body is Body.KING:
            return HeroEffect("KING_IMMUNE")
        if target.potted:
            return HeroEffect("POTTED")
        assert actor.position is not None and target.position is not None
        distance = max(
            abs(target.position.row - actor.position.row),
            abs(target.position.column - actor.position.column),
        )
        if distance > context.spell_range(actor, 2 if request.ability_id == "YARN" else 1):
            return HeroEffect("ABILITY_OUT_OF_RANGE")
        if request.ability_id == "CLAY_POT":
            return HeroEffect(
                updates=(replace(target, potted=True),),
                cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
            )
        if target.side is actor.side:
            return HeroEffect("INVALID_ABILITY_TARGET")
        targets = self.yarn_targets(context, actor, target)
        duration = 2 if len(targets) == 2 else 1

        def cell(p: Position) -> str:
            return chr(97 + p.column) + str(p.row + 1)

        events = tuple(
            GameEvent(
                0,
                "YARN_STUN",
                0,
                actor.id,
                p.id,
                actor.position,
                p.position,
                effect_type="legacy.yarn_stun",
                effect_attributes=(
                    ("source", str(actor.id)),
                    ("target", str(p.id)),
                    ("from", cell(actor.position)),
                    ("to", cell(p.position)),
                ),
            )
            for p in targets
            if p.position is not None
        )
        return HeroEffect(
            updates=tuple(
                replace(
                    p,
                    stunned_through_turn=max(
                        p.stunned_through_turn,
                        context.turn_number + 2 * duration - (actor.side is not p.side),
                    ),
                )
                for p in targets
            ),
            cost=AbilityCost(cooldown=self.rules.yarn_cooldown),
            events=events,
        )
