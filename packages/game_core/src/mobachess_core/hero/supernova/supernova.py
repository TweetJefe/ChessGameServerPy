from dataclasses import dataclass, replace
from typing import cast

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.supernova.mechanic import SUPERNOVA, Placement, shuffle
from mobachess_core.hero.supernova.rules import SupernovaRules
from mobachess_core.state.models import Body, GameEvent, PieceStatus, Position


def distance(a: Position, b: Position) -> int:
    return max(abs(a.row - b.row), abs(a.column - b.column))


@dataclass(frozen=True, init=False)
class SupernovaHero(ResourceHero):
    rules: SupernovaRules = SupernovaRules()

    def __init__(self, rules: SupernovaRules = SupernovaRules()) -> None:
        super().__init__(
            "SUPERNOVA",
            Body.ARCHBISHOP,
            "supernova.pull",
            rules.pull_cooldown,
            rules.ultimate_captures,
            "supernova.shuffle",
        )
        object.__setattr__(self, "rules", rules)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        assert actor.position is not None and request.target is not None
        center = request.target
        if distance(actor.position, center) > context.spell_range(actor, self.rules.cast_radius):
            return HeroEffect("ABILITY_OUT_OF_RANGE")
        shuffled = request.ability_id == "supernova.shuffle"
        radius = self.rules.shuffle_radius if shuffled else self.rules.effect_radius
        participants = sorted(
            (
                p
                for p in context.pieces.values()
                if p.status is PieceStatus.BOARD
                and p.position is not None
                and not context.blocks(p, "DISPLACEMENT")
                and not context.magic_immune(p, actor)
                and p.body is not Body.EGG
                and (shuffled or p.body is not Body.KING)
                and distance(p.position, center) <= radius
            ),
            key=lambda p: p.id,
        )
        state = context.mechanics.get(SUPERNOVA)
        random = state.random
        if shuffled:
            if len(participants) < 2:
                return HeroEffect("INVALID_ABILITY_TARGET")
            placements, random = shuffle(
                tuple(
                    Placement(p.id, cast(Position, p.position), cast(Position, p.position))
                    for p in participants
                ),
                random,
            )
        else:
            occupied = {p.position for p in context.pieces.values() if p.position is not None}
            slots = [
                Position(r, c)
                for r in range(max(0, center.row - 1), min(7, center.row + 1) + 1)
                for c in range(max(0, center.column - 1), min(7, center.column + 1) + 1)
                if Position(r, c) != center and Position(r, c) not in occupied
            ]
            moves = []
            for piece in sorted(
                participants, key=lambda p: (distance(cast(Position, p.position), center), p.id)
            ):
                if distance(cast(Position, piece.position), center) == 1 or not slots:
                    continue
                to = min(
                    slots,
                    key=lambda p: (distance(cast(Position, piece.position), p), p.column, p.row),
                )
                slots.remove(to)
                moves.append(Placement(piece.id, cast(Position, piece.position), to))
            placements = tuple(moves)
            if not placements:
                return HeroEffect("INVALID_ABILITY_TARGET")
        encoded = ";".join(
            f"{p.id},{p.from_position.row},{p.from_position.column},{p.to_position.row},{p.to_position.column}"
            for p in placements
        )
        return HeroEffect(
            updates=tuple(
                replace(context.pieces[p.id], position=p.to_position) for p in placements
            ),
            cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures)
            if shuffled
            else AbilityCost(cooldown=self.rules.pull_cooldown),
            mechanics=context.mechanics.with_state(SUPERNOVA, replace(state, random=random)),
            events=(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    from_position=actor.position,
                    to_position=center,
                    effect_type="supernova.shuffle" if shuffled else "supernova.pull",
                    effect_attributes=(("placements", encoded), ("random", str(random))),
                ),
            ),
        )
