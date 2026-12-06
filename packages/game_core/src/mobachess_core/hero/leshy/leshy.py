from dataclasses import dataclass
from typing import cast

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.leshy.mechanic import LESHY, LeshyState, Tree, Vine
from mobachess_core.hero.leshy.rules import LeshyRules
from mobachess_core.state.models import Body, GameEvent, Position


@dataclass(frozen=True, init=False)
class LeshyHero(ResourceHero):
    rules: LeshyRules = LeshyRules()

    def __init__(self, rules: LeshyRules = LeshyRules()) -> None:
        super().__init__(
            "LESHY",
            Body.PAWN,
            "leshy.vine",
            rules.vine_cooldown,
            rules.ultimate_captures,
            "leshy.forest",
            frozenset((Body.PAWN, Body.QUEEN, Body.ROOK, Body.BISHOP, Body.KNIGHT)),
        )
        object.__setattr__(self, "rules", rules)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        assert actor.position is not None
        state = context.mechanics.get(LESHY)
        board = {p.position: p for p in context.pieces.values() if p.position is not None}
        if request.ability_id == "leshy.vine":
            direction = 1 if actor.side.value == "WHITE" else -1
            cells = tuple(
                Position(actor.position.row + i * direction, actor.position.column)
                for i in range(1, self.rules.vine_length + 1)
                if 0 <= actor.position.row + i * direction < 8
            )
            if not cells:
                return HeroEffect("INVALID_ABILITY_TARGET")
            if any(board[p].body is Body.KING for p in cells if p in board):
                return HeroEffect("KING_IMMUNE")
            vine = Vine(
                actor.id,
                context.turn_number,
                context.turn_number + 2 * self.rules.vine_turns,
                cells,
            )
            state = LeshyState(state.vines + (vine,), state.trees)
            attrs: tuple[tuple[str, str], ...] = (
                ("source", str(actor.id)),
                ("castTurn", str(vine.cast_turn)),
                ("until", str(vine.until)),
                ("cells", ";".join(f"{p.row},{p.column}" for p in cells)),
            )
            effect_type = "leshy.planted"
            cost = AbilityCost(cooldown=self.rules.vine_cooldown)
        else:
            targets = tuple(
                board[p]
                for c in (-1, 1)
                if (p := Position(actor.position.row, actor.position.column + c)) in board
                and board[p].body is not Body.KING
                and not context.blocks(board[p], "CAPTURE")
                and not context.magic_immune(board[p], actor)
            )
            if not targets:
                return HeroEffect("INVALID_ABILITY_TARGET")
            trees = tuple(
                Tree(
                    actor.id,
                    p.id,
                    context.turn_number,
                    context.turn_number + 2 * self.rules.tree_turns if p.side is actor.side else 0,
                    cast(Position, p.position),
                )
                for p in targets
            )
            state = LeshyState(state.vines, state.trees + trees)
            attrs = (
                (
                    "trees",
                    ";".join(
                        f"{t.source},{t.target},{t.cast_turn},{t.until},{t.square.row},{t.square.column}"
                        for t in trees
                    ),
                ),
            )
            effect_type = "leshy.wooded"
            cost = AbilityCost(ultimate_charge=self.rules.ultimate_captures)
        return HeroEffect(
            cost=cost,
            mechanics=context.mechanics.with_state(LESHY, state),
            events=(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    from_position=actor.position,
                    to_position=actor.position,
                    effect_type=effect_type,
                    effect_attributes=attrs,
                ),
            ),
        )
