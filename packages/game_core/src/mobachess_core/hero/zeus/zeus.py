from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import CaptureEffect, HeroEffect
from mobachess_core.hero.zeus.lightning import LIGHTNING, LightningPulse
from mobachess_core.hero.zeus.rules import ZeusRules
from mobachess_core.mechanic.summoning import SUMMONS
from mobachess_core.state.models import Body, GameEvent, Piece, Position


@dataclass(frozen=True, init=False)
class ZeusHero(ResourceHero):
    rules: ZeusRules = ZeusRules()

    def __init__(self, rules: ZeusRules = ZeusRules()) -> None:
        super().__init__(
            "ZEUS",
            Body.ROOK,
            "CHAIN_LIGHTNING",
            rules.lightning_cooldown,
            rules.ultimate_captures,
            "THUNDERSTORM",
        )
        object.__setattr__(self, "rules", rules)

    @staticmethod
    def eligible(piece: Piece, actor: Piece) -> bool:
        return (
            piece.position is not None
            and piece.side is not actor.side
            and piece.body is not Body.KING
            and not piece.potted
            and not piece.boxed_through_turn
        )

    def charged(self, context: HeroActionContext, actor: Piece) -> tuple[Piece, ...]:
        lightning = context.mechanics.get(LIGHTNING)
        return tuple(
            sorted(
                (
                    p
                    for p in context.pieces.values()
                    if self.eligible(p, actor)
                    and not context.blocks(p, "CAPTURE")
                    and not context.magic_immune(p, actor)
                    and lightning.count(actor.id, p.id) > 0
                ),
                key=lambda p: p.id,
            )
        )

    def guard(self, context: HeroActionContext, actor: Piece, ability_id: str) -> str:
        if ability_id == "THUNDERSTORM" and not self.charged(context, actor):
            return "NO_CHARGED_TARGETS"
        return "SUCCESS"

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        lightning = context.mechanics.get(LIGHTNING)
        summons = context.mechanics.get(SUMMONS)
        target: Piece | None
        if request.ability_id == "THUNDERSTORM":
            candidates = self.charged(context, actor)
            if not candidates:
                return HeroEffect("NO_CHARGED_TARGETS")
            pick = 0
            if len(candidates) > 1:
                choice = summons.choose(len(candidates))
                pick = choice.index
                summons = replace(summons, random_state=choice.next_state)
            target = candidates[pick]
        else:
            target = next(
                (p for p in context.pieces.values() if p.position == request.target), None
            )
            if target is not None and context.magic_immune(target, actor):
                return HeroEffect("MAGIC_IMMUNE")
            if target is not None and context.blocks(target, "CAPTURE"):
                return HeroEffect("PROTECTED_OBSTACLE")
            if target is not None and target.body is Body.KING:
                return HeroEffect("KING_IMMUNE")
            if target is not None and target.potted:
                return HeroEffect("POTTED")
            if target is None or not self.eligible(target, actor):
                return HeroEffect("INVALID_ABILITY_TARGET")
            assert actor.position is not None and target.position is not None
            if self.distance(actor.position, target.position) > context.spell_range(actor, 3):
                return HeroEffect("ABILITY_OUT_OF_RANGE")
        assert target is not None
        seen: set[int] = set()
        captures: list[CaptureEffect] = []
        events: list[GameEvent] = []
        illusion_events: list[GameEvent] = []
        mechanics = context.mechanics

        def pulse(target_id: int, square: Position, kind: str) -> None:
            nonlocal lightning
            lightning = lightning.pulse(
                LightningPulse(actor.id, target_id, context.turn_number, square, kind), self.rules
            )
            assert actor.position is not None

            def cell(p: Position) -> str:
                return chr(97 + p.column) + str(p.row + 1)

            event_kind = "LIGHTNING_" + kind
            events.append(
                GameEvent(
                    0,
                    event_kind,
                    0,
                    actor.id,
                    target_id,
                    actor.position,
                    square,
                    effect_type="legacy." + event_kind.lower(),
                    effect_attributes=(
                        ("source", str(actor.id)),
                        ("target", str(target_id)),
                        ("from", cell(actor.position)),
                        ("to", cell(square)),
                    ),
                )
            )

        for jump in range(3 if request.ability_id == "CHAIN_LIGHTNING" else 1):
            seen.add(target.id)
            assert target.position is not None
            square = target.position
            if request.ability_id == "CHAIN_LIGHTNING":
                pulse(target.id, square, "HIT")
            if request.ability_id == "THUNDERSTORM" or lightning.count(actor.id, target.id) >= 3:
                intercepted = (
                    context.registry.capture_intercept(
                        replace(context, mechanics=mechanics), target, actor.id, square
                    )
                    if context.registry is not None
                    else None
                )
                if intercepted is not None:
                    if intercepted.code != "SUCCESS":
                        return intercepted
                    mechanics = intercepted.mechanics or mechanics
                    illusion_events.extend(
                        replace(
                            e,
                            from_position=square,
                            effect_attributes=tuple(
                                (
                                    k,
                                    chr(97 + square.column) + str(square.row + 1)
                                    if k == "from"
                                    else v,
                                )
                                for k, v in e.effect_attributes
                            ),
                        )
                        for e in intercepted.events
                    )
                    pulse(target.id, square, "DISCHARGE")
                else:
                    captures.append(
                        CaptureEffect(target.id, actor.id, square, "LIGHTNING", "LIGHTNING_CAPTURE")
                    )
                    pulse(actor.id, square, "RESET")
                    break
            if request.ability_id == "THUNDERSTORM" or jump == 2:
                break
            chain_candidates = [
                p
                for p in context.pieces.values()
                if self.eligible(p, actor)
                and not context.blocks(p, "CAPTURE")
                and not context.magic_immune(p, actor)
                and p.id not in seen
                and p.position is not None
                and self.distance(square, p.position) <= 2
            ]
            if not chain_candidates:
                break
            nearest = min(
                self.distance(square, p.position)
                for p in chain_candidates
                if p.position is not None
            )
            tied = sorted(
                (
                    p
                    for p in chain_candidates
                    if p.position is not None and self.distance(square, p.position) == nearest
                ),
                key=lambda p: p.id,
            )
            pick = 0
            if len(tied) > 1:
                choice = summons.choose(len(tied))
                pick = choice.index
                summons = replace(summons, random_state=choice.next_state)
            target = tied[pick]
        return HeroEffect(
            cost=AbilityCost(cooldown=self.rules.lightning_cooldown)
            if request.ability_id == "CHAIN_LIGHTNING"
            else AbilityCost(ultimate_charge=self.rules.ultimate_captures),
            captures=tuple(captures),
            mechanics=mechanics.with_state(LIGHTNING, lightning).with_state(SUMMONS, summons),
            events=tuple(events + illusion_events),
        )

    @staticmethod
    def distance(a: Position, b: Position) -> int:
        return max(abs(a.row - b.row), abs(a.column - b.column))
