"""Shared resource accounting for ordinary native hero abilities."""

from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.state.models import Body, Piece, PieceStatus


@dataclass(frozen=True)
class ResourceHero:
    hero_id: str
    body: Body
    active_id: str
    cooldown_cap: int
    charge_cap: int
    ultimate_id: str | None = None
    current_bodies: frozenset[Body] = frozenset()

    def validate(self, actor: Piece) -> None:
        if (
            actor.body not in (self.current_bodies or frozenset((self.body,)))
            or not 0 <= actor.cooldown <= self.cooldown_cap
            or not 0 <= actor.ultimate_charge <= self.charge_cap
        ):
            raise ValueError("Invalid hero state")

    def availability(self, actor: Piece, ability_id: str) -> str:
        if actor.potted:
            return "POTTED"
        if not ability_id:
            return "INVALID_ABILITY"
        if actor.status is not PieceStatus.BOARD:
            return "EMPTY_SOURCE"
        if actor.hero_id != self.hero_id or ability_id not in (self.active_id, self.ultimate_id):
            return "NO_ABILITY"
        if ability_id != self.ultimate_id and actor.cooldown:
            return "ABILITY_COOLDOWN"
        if ability_id == self.ultimate_id and actor.ultimate_charge < self.charge_cap:
            return "ULTIMATE_NOT_READY"
        return "SUCCESS"

    def replenish(self, actor: Piece) -> Piece:
        return replace(actor, cooldown=0, ultimate_charge=self.charge_cap)

    def after_capture(self, actor: Piece) -> Piece:
        if actor.potted:
            return actor
        return replace(actor, ultimate_charge=min(self.charge_cap, actor.ultimate_charge + 1))

    def preview(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        ready = (
            "SUCCESS"
            if request.borrowed
            else context.resource_ready(actor, self.availability(actor, request.ability_id))
        )
        if ready != "SUCCESS":
            return HeroEffect(ready)
        return self.preview_available(context, request)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        raise NotImplementedError
