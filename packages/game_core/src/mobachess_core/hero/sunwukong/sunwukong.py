from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.sunwukong.mechanic import CLASSIC, WUKONG, Form, Origin
from mobachess_core.hero.sunwukong.rules import SunWukongRules
from mobachess_core.mechanic.summoning import SummonState
from mobachess_core.state.models import REMOVED, Body, GameEvent


@dataclass(frozen=True, init=False)
class SunWukongHero(ResourceHero):
    rules: SunWukongRules = SunWukongRules()

    def __init__(self, rules: SunWukongRules = SunWukongRules()) -> None:
        super().__init__(
            "SUN_WUKONG",
            Body.PAWN,
            "sunwukong.shapeshift",
            rules.shapeshift_cooldown,
            rules.ultimate_captures,
            "sunwukong.clone",
            CLASSIC,
        )
        object.__setattr__(self, "rules", rules)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        state = context.mechanics.get(WUKONG)
        if request.ability_id == "sunwukong.shapeshift":
            if actor.id in dict(state.forms):
                return HeroEffect("INVALID_ABILITY_TARGET")
            choice = SummonState(random_state=state.random_state).choose(3)
            body = (Body.KNIGHT, Body.BISHOP, Body.ROOK)[choice.index]
            form = Form(actor.body, body, context.turn_number + 2 * self.rules.shapeshift_turns)
            forms = dict(state.forms)
            forms[actor.id] = form
            updates = {actor.id: replace(actor, body=body)}
            # Borrowed casts must leave the native Wukong group's cooldown unchanged.
            if actor.hero_id == "SUN_WUKONG":
                for piece in context.pieces.values():
                    if (
                        piece.hero_id == "SUN_WUKONG"
                        and piece.side is actor.side
                        and piece.status not in REMOVED
                    ):
                        updates[piece.id] = replace(
                            updates.get(piece.id, piece), cooldown=self.rules.shapeshift_cooldown
                        )
            return HeroEffect(
                updates=tuple(updates.values()),
                cost=AbilityCost(cooldown=self.rules.shapeshift_cooldown),
                mechanics=context.mechanics.with_state(
                    WUKONG,
                    replace(
                        state, random_state=choice.next_state, forms=tuple(sorted(forms.items()))
                    ),
                ),
                events=(
                    GameEvent(
                        0,
                        "MECHANIC_EFFECT",
                        0,
                        actor.id,
                        from_position=actor.position,
                        to_position=actor.position,
                        effect_type="sunwukong.shift",
                        effect_attributes=(
                            ("original", actor.body.value),
                            ("chosen", body.value),
                            ("until", str(form.until)),
                            ("randomState", str(choice.next_state)),
                        ),
                    ),
                ),
            )
        target = next(
            (
                p
                for p in context.pieces.values()
                if p.position == request.target and p.position is not None
            ),
            None,
        )
        if (
            target is None
            or target.hero_id is not None
            or target.body is not Body.PAWN
            or target.side is not actor.side
        ):
            return HeroEffect("INVALID_ABILITY_TARGET")
        assert target.position is not None
        cooldown = max(
            (
                p.cooldown
                for p in context.pieces.values()
                if p.hero_id == "SUN_WUKONG" and p.side is actor.side and p.status not in REMOVED
            ),
            default=0,
        )
        clones = dict(state.clones)
        clones[target.id] = Origin(actor.id, context.turn_number, target.position)
        return HeroEffect(
            updates=(
                replace(
                    target,
                    hero_id="SUN_WUKONG",
                    cooldown=cooldown,
                    ultimate_charge=0,
                    stored_piece_id=None,
                    starting_color=None,
                ),
            ),
            cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
            mechanics=context.mechanics.with_state(
                WUKONG, replace(state, clones=tuple(sorted(clones.items())))
            ),
            events=(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    target.id,
                    actor.position,
                    target.position,
                    effect_type="sunwukong.cloned",
                    effect_attributes=(("source", str(actor.id)), ("target", str(target.id))),
                ),
            ),
        )
