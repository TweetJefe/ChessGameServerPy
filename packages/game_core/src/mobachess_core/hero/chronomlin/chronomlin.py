from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.chronomlin.rules import ChronomlinRules
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.state.models import Body, Piece, Position


@dataclass(frozen=True, init=False)
class ChronomlinHero(ResourceHero):
    rules: ChronomlinRules = ChronomlinRules()

    def __init__(self, rules: ChronomlinRules = ChronomlinRules()) -> None:
        super().__init__(
            "CHRONOMLIN",
            Body.PAWN,
            "GRAPPLE",
            rules.grapple_cooldown,
            rules.ultimate_captures,
            "EVOLVE",
            frozenset((Body.PAWN, Body.BISHOP, Body.KNIGHT, Body.ROOK, Body.QUEEN)),
        )
        object.__setattr__(self, "rules", rules)

    def availability(self, actor: Piece, ability_id: str) -> str:
        ready = super().availability(actor, ability_id)
        if (
            ready in ("SUCCESS", "ULTIMATE_NOT_READY")
            and ability_id == "EVOLVE"
            and self.next_body(actor.body) is None
        ):
            return "MAX_EVOLUTION"
        return ready

    @staticmethod
    def next_body(body: Body) -> Body | None:
        return {
            Body.PAWN: Body.BISHOP,
            Body.BISHOP: Body.KNIGHT,
            Body.KNIGHT: Body.ROOK,
        }.get(body)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        if request.ability_id == "EVOLVE":
            body = self.next_body(actor.body)
            if body is None:
                return HeroEffect("MAX_EVOLUTION")
            return HeroEffect(
                updates=(replace(actor, body=body),),
                cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
            )
        target = next((p for p in context.pieces.values() if p.position == request.target), None)
        if target is None or target.id == actor.id:
            return HeroEffect("INVALID_ABILITY_TARGET")
        assert actor.position is not None and target.position is not None
        dr = target.position.row - actor.position.row
        dc = target.position.column - actor.position.column
        if dr and dc and abs(dr) != abs(dc):
            return HeroEffect("ABILITY_OUT_OF_RANGE")
        distance = max(abs(dr), abs(dc))
        if distance <= 1:
            return HeroEffect("NO_GRAPPLE_MOVEMENT")
        dr, dc = (dr > 0) - (dr < 0), (dc > 0) - (dc < 0)
        occupied = {p.position for p in context.pieces.values() if p.position is not None}
        if any(
            Position(actor.position.row + dr * n, actor.position.column + dc * n) in occupied
            for n in range(1, distance)
        ):
            return HeroEffect("ABILITY_BLOCKED")
        landing = Position(target.position.row - dr, target.position.column - dc)
        from mobachess_core.rules.chess import blocks_path

        if blocks_path(actor.position, landing, Body.ROOK, context.hostile_squares(actor.side)):
            return HeroEffect("MUD_BLOCKED")
        return HeroEffect(
            updates=(
                replace(
                    actor,
                    position=Position(target.position.row - dr, target.position.column - dc),
                ),
            ),
            cost=AbilityCost(cooldown=self.rules.grapple_cooldown),
        )
