from dataclasses import dataclass, replace

from mobachess_core.creation.state import (
    CREATION,
    CreationState,
    PieceBirth,
    RevivalPlan,
    birth_attributes,
    eligible_corpse,
)
from mobachess_core.economy.gold import GOLD
from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.shiva.mechanic import SHIVA, Lotus
from mobachess_core.hero.shiva.rules import ShivaRules
from mobachess_core.hero.zeus.lightning import LIGHTNING
from mobachess_core.items.state import ITEMS
from mobachess_core.mechanic.summoning import SummonState
from mobachess_core.state.models import Body, GameEvent, Piece, Position, Side


def cells(context: HeroActionContext, side: Side) -> tuple[Position, ...]:
    occupied = {p.position for p in context.pieces.values() if p.position is not None}
    occupied.update(context.mechanics.get(ITEMS).obstacles())
    return tuple(
        Position(r, c)
        for r in range(0 if side is Side.WHITE else 4, 4 if side is Side.WHITE else 8)
        for c in range(8)
        if Position(r, c) not in occupied
    )


def resurrectable(context: HeroActionContext, piece: Piece) -> bool:
    definition = context.registry.get(piece.hero_id) if context.registry else None
    return definition.resurrectable if definition else True


def corpses(context: HeroActionContext, side: Side, hero: bool) -> tuple[Piece, ...]:
    used = context.mechanics.get(CREATION).used_corpses
    return tuple(
        sorted(
            (
                p
                for p in context.pieces.values()
                if p.side is side
                and (p.hero_id is not None) == hero
                and eligible_corpse(p, resurrectable(context, p))
                and p.id not in used
            ),
            key=lambda p: p.id,
        )
    )


def orientations(context: HeroActionContext) -> tuple[Side, ...]:
    return (
        tuple(Side)
        if any(
            cells(context, s) and (corpses(context, s, True) or corpses(context, s, False))
            for s in Side
        )
        else ()
    )


@dataclass(frozen=True, init=False)
class ShivaHero(ResourceHero):
    rules: ShivaRules = ShivaRules()

    def __init__(self, rules: ShivaRules = ShivaRules()) -> None:
        super().__init__(
            "SHIVA",
            Body.ROOK,
            "shiva.lotus",
            rules.lotus_cooldown,
            rules.ultimate_captures,
            "shiva.rebirth",
        )
        object.__setattr__(self, "rules", rules)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        assert actor.position is not None
        if request.ability_id == "shiva.lotus" and self.rules.dispel:
            return self.dispel(context, request)
        state = context.mechanics.get(SHIVA)
        creation = context.mechanics.get(CREATION)
        updates: list[Piece] = []
        events: list[GameEvent] = []
        births = list(creation.births)

        def create(
            corpse: Piece | None, body: Body, square: Position, plan: RevivalPlan | None = None
        ) -> Piece:
            identity = max((*context.pieces, *(p.id for p in updates)), default=0) + 1
            owner = corpse or actor
            piece = Piece(
                identity,
                owner.side,
                body,
                square,
                corpse.hero_id if corpse else None,
                plan.cooldown if plan else 0,
                starting_color=plan.starting_color if plan else None,
            )
            # Revival preserves the recorded starting color rather than rerunning origin assignment.
            updates.append(piece)
            birth = PieceBirth(
                identity,
                actor.id,
                corpse.id if corpse else None,
                context.turn_number,
                piece.hero_id,
                body,
                piece.starting_color,
                piece.cooldown,
                square,
                request.ability_id,
                plan.evolution if plan else None,
            )
            births.append(birth)
            events.append(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    identity,
                    actor.position,
                    square,
                    effect_type="creation.born",
                    effect_attributes=birth_attributes(birth),
                )
            )
            return piece

        if request.ability_id == "shiva.lotus":
            square = request.target
            if (
                square is None
                or any(p.position == square for p in context.pieces.values())
                or max(
                    abs(actor.position.row - square.row), abs(actor.position.column - square.column)
                )
                > context.spell_range(actor, self.rules.cast_radius)
            ):
                return HeroEffect("INVALID_ABILITY_TARGET")
            piece = create(None, Body.WARD, square)
            lotus = Lotus(
                piece.id,
                actor.id,
                context.turn_number,
                context.turn_number + 2 * self.rules.lotus_turns,
                self.rules.reveal_radius,
                square,
            )
            state = replace(state, lotuses=state.lotuses + (lotus,))
            events.append(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    piece.id,
                    actor.position,
                    square,
                    effect_type="shiva.planted",
                    effect_attributes=(
                        (
                            "lotus",
                            f"{lotus.id},{lotus.source},{lotus.turn},{lotus.until},{lotus.radius},{square.row},{square.column}",
                        ),
                    ),
                )
            )
            cost = AbilityCost(cooldown=self.rules.lotus_cooldown)
        else:
            options = orientations(context)
            if not options:
                return HeroEffect("INVALID_ABILITY_TARGET")
            choice = SummonState(random_state=state.random_state).choose(len(options))
            hero_side, random = options[choice.index], choice.next_state
            lives = []
            for side in Side:
                candidates, spaces = corpses(context, side, side is hero_side), cells(context, side)
                if not candidates or not spaces:
                    continue
                choice = SummonState(random_state=random).choose(len(candidates))
                corpse, random = candidates[choice.index], choice.next_state
                choice = SummonState(random_state=random).choose(len(spaces))
                square, random = spaces[choice.index], choice.next_state
                plan = (
                    context.registry.revival(context, corpse)
                    if context.registry
                    else RevivalPlan(corpse.body, corpse.starting_color)
                )
                lives.append(create(corpse, plan.body, square, plan).id)
            state = replace(state, random_state=random)
            events.append(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    from_position=actor.position,
                    to_position=actor.position,
                    effect_type="shiva.revived",
                    effect_attributes=(
                        ("heroSide", hero_side.value),
                        ("lives", ",".join(map(str, lives))),
                        ("random", str(random)),
                    ),
                )
            )
            cost = AbilityCost(ultimate_charge=self.rules.ultimate_captures)
        mechanics = context.mechanics.with_state(SHIVA, state).with_state(
            CREATION, CreationState(tuple(births), creation.dismissed, creation.evolved)
        )
        return HeroEffect(
            updates=tuple(updates),
            events=tuple(events),
            cost=cost,
            mechanics=mechanics,
            entries=tuple(p.id for p in updates),
        )

    def dispel(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        target = next(
            (
                p
                for p in context.pieces.values()
                if p.position is not None and p.position == request.target
            ),
            None,
        )
        if target is None or target.side is not actor.side:
            return HeroEffect("INVALID_ABILITY_TARGET")
        assert actor.position is not None and target.position is not None
        if max(
            abs(actor.position.row - target.position.row),
            abs(actor.position.column - target.position.column),
        ) > context.spell_range(actor, self.rules.cast_radius):
            return HeroEffect("ABILITY_OUT_OF_RANGE")
        lightning = context.mechanics.get(LIGHTNING)
        gold = context.mechanics.get(GOLD)
        mechanics = context.mechanics.with_state(
            LIGHTNING,
            replace(
                lightning, charges=tuple(c for c in lightning.charges if c.target_id != target.id)
            ),
        ).with_state(
            GOLD, replace(gold, marks=tuple(m for m in gold.marks if m.target_id != target.id))
        )
        # Silence/root are currently terrain auras. Never remove the terrain or grant immunity.
        return HeroEffect(
            updates=(replace(target, stunned_through_turn=0, blind_turns=0),),
            mechanics=mechanics,
            cost=AbilityCost(cooldown=self.rules.lotus_cooldown),
            events=(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    target.id,
                    actor.position,
                    target.position,
                    effect_type="shiva.dispelled",
                ),
            ),
        )
