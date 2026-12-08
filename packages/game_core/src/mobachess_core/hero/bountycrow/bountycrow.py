from dataclasses import dataclass

from mobachess_core.economy.gold import GOLD, BountyMark, GoldChange
from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.bountycrow.rules import BountyCrowRules
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.state.models import Body, Piece, Position


@dataclass(frozen=True, init=False)
class BountyCrowHero(ResourceHero):
    def __init__(self, rules: BountyCrowRules = BountyCrowRules()) -> None:
        super().__init__(
            "BOUNTY_CROW",
            Body.PAWN,
            "BOUNTY",
            rules.bounty_cooldown,
            rules.ultimate_captures,
            "STEAL",
            frozenset((Body.PAWN, Body.QUEEN, Body.ROOK, Body.BISHOP, Body.KNIGHT)),
        )
        object.__setattr__(self, "rules", rules)

    rules: BountyCrowRules = BountyCrowRules()

    def capture_bonus(self, actor: Piece) -> int:
        return 1

    def guard(self, context: HeroActionContext, actor: Piece, ability_id: str) -> str:
        economy = context.mechanics.get(GOLD)
        if not economy.enabled:
            return "ECONOMY_DISABLED"
        if ability_id == "STEAL" and not economy.balance(actor.side.opponent):
            return "NO_GOLD_TO_STEAL"
        return "SUCCESS"

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        economy = context.mechanics.get(GOLD)
        if not economy.enabled:
            return HeroEffect("ECONOMY_DISABLED")
        if request.ability_id == "STEAL" and not economy.balance(actor.side.opponent):
            return HeroEffect("NO_GOLD_TO_STEAL")
        if request.destination is not None:
            return HeroEffect("INVALID_ABILITY_TARGET")
        if request.ability_id == "STEAL":
            if request.target is not None:
                return HeroEffect("INVALID_ABILITY_TARGET")
            economy = economy.apply(
                GoldChange(
                    context.turn_number,
                    "STEAL",
                    actor.side,
                    actor.id,
                    None,
                    min(self.rules.steal_halves, economy.balance(actor.side.opponent)),
                )
            )
            return HeroEffect(
                cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
                mechanics=context.mechanics.with_state(GOLD, economy),
            )
        if not isinstance(request.target, Position):
            return HeroEffect("OUT_OF_BOUNDS")
        if not 0 <= request.target.row < 8 or not 0 <= request.target.column < 8:
            return HeroEffect("OUT_OF_BOUNDS")
        target = next((p for p in context.pieces.values() if p.position == request.target), None)
        if target is None or target.side is actor.side:
            return HeroEffect("INVALID_ABILITY_TARGET")
        if target is not None and context.magic_immune(target, actor):
            return HeroEffect("MAGIC_IMMUNE")
        if target.body is Body.KING:
            return HeroEffect("KING_IMMUNE")
        if target.potted:
            return HeroEffect("POTTED")
        economy = economy.with_mark(
            BountyMark(actor.id, target.id, context.turn_number + 2 * self.rules.bounty_turns)
        )
        return HeroEffect(
            cost=AbilityCost(cooldown=self.rules.bounty_cooldown),
            mechanics=context.mechanics.with_state(GOLD, economy),
        )
