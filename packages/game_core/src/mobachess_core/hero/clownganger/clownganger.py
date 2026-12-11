from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.clownganger.mechanic import CLOWN, Illusion
from mobachess_core.hero.clownganger.rules import ClowngangerRules
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.mechanic.summoning import SUMMONS
from mobachess_core.rules import chess as movement
from mobachess_core.state.models import REMOVED, Body, GameEvent, Piece, Position


def distance(a: Position, b: Position) -> int:
    return max(abs(a.row - b.row), abs(a.column - b.column))


@dataclass(frozen=True, init=False)
class ClowngangerHero(ResourceHero):
    rules: ClowngangerRules = ClowngangerRules()

    def __init__(self, rules: ClowngangerRules = ClowngangerRules()) -> None:
        super().__init__(
            "CLOWNGANGER",
            Body.KNIGHT,
            "BOX",
            rules.box_cooldown,
            rules.ultimate_captures,
            "ILLUSION",
        )
        object.__setattr__(self, "rules", rules)

    def requests(
        self, context: HeroActionContext, actor: Piece, ability_id: str, borrowed: bool = False
    ) -> tuple[AbilityRequest, ...]:
        squares = tuple(Position(r, c) for r in range(8) for c in range(8))
        if ability_id != "ILLUSION":
            return tuple(
                AbilityRequest(actor.id, ability_id, s, borrowed=borrowed) for s in squares
            )
        board = {p.position: p for p in context.pieces.values() if p.position is not None}
        destinations = tuple(
            s
            for s in squares
            if movement.preview(
                board, frozenset(), None, actor.side, actor, s, None, check_safety=False
            ).code
            == "SUCCESS"
        )
        return tuple(
            AbilityRequest(actor.id, ability_id, first, second, borrowed)
            for first in destinations
            if first not in board
            for second in destinations
            if first != second
        )

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        assert actor.position is not None and request.target is not None
        target = next((p for p in context.pieces.values() if p.position == request.target), None)
        if request.ability_id == "BOX":
            if target is None or target.side is not actor.side:
                return HeroEffect("INVALID_ABILITY_TARGET")
            if distance(actor.position, request.target) > context.spell_range(actor, 3):
                return HeroEffect("ABILITY_OUT_OF_RANGE")
            mechanics = None
            if self.rules.mobile_boxes and self.rules.independent_box_moves:
                state = context.mechanics.get(CLOWN).block_box(target.id, context.turn_number)
                mechanics = context.mechanics.with_state(CLOWN, state)
            return HeroEffect(
                mechanics=mechanics,
                updates=(
                    replace(
                        target, boxed_through_turn=context.turn_number + 2 * self.rules.box_turns
                    ),
                ),
                cost=AbilityCost(cooldown=self.rules.box_cooldown),
            )
        fixed = request.destination is not None
        if target is not None or (
            not fixed and distance(actor.position, request.target) > context.spell_range(actor, 1)
        ):
            return HeroEffect("INVALID_ABILITY_TARGET")
        if fixed:
            if request.target == request.destination:
                return HeroEffect("INVALID_ABILITY_TARGET")
            board = {p.position: p for p in context.pieces.values() if p.position is not None}
            valid = movement.preview(
                board,
                frozenset(),
                None,
                actor.side,
                actor,
                request.target,
                None,
                check_safety=False,
                obstacles=context.movement_obstacles(actor.side),
                passage=context.passage,
                attack_disabled=context.attack_disabled,
            )
            if valid.code != "SUCCESS":
                return HeroEffect(valid.code)
        state = context.mechanics.get(CLOWN)
        if len(context.pieces) >= 100_000 or any(
            i.source_id == actor.id and context.pieces[i.id].status not in REMOVED
            for i in state.illusions
        ):
            return HeroEffect("INVALID_ABILITY_TARGET")
        identity = max(context.pieces, default=0) + 1
        if identity >= 1 << 63:
            raise ValueError("Identity overflow")
        summons = context.mechanics.get(SUMMONS)
        choice = summons.choose(2)
        swap = not fixed and choice.index == 0
        born_at = actor.position if swap else request.target
        illusion = Piece(
            identity, actor.side, actor.body, born_at, "ILLUSION", blind_turns=actor.blind_turns
        )
        updates = (replace(actor, position=request.target), illusion) if swap else (illusion,)
        origin = Illusion(
            identity,
            actor.id,
            born_at,
            context.turn_number,
            context.turn_number + 2 * self.rules.illusion_turns,
        )
        mechanics = context.mechanics.with_state(
            CLOWN, replace(state, illusions=state.illusions + (origin,))
        )
        if not fixed:
            mechanics = mechanics.with_state(
                SUMMONS, replace(summons, random_state=choice.next_state)
            )
        events = (
            ()
            if request.destination is None
            else (
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    identity,
                    actor.position,
                    born_at,
                    effect_type="clown.deployed",
                    effect_attributes=(
                        ("row", str(request.destination.row)),
                        ("column", str(request.destination.column)),
                    ),
                ),
            )
        )
        return HeroEffect(
            updates=updates,
            cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
            mechanics=mechanics,
            events=events,
            follow_up=(actor.id, request.destination) if request.destination is not None else None,
            ability_event_target=(identity, born_at),
        )


@dataclass(frozen=True, init=False)
class IllusionHero(ResourceHero):
    def __init__(self) -> None:
        super().__init__(
            "ILLUSION",
            Body.KNIGHT,
            "",
            0,
            0,
            current_bodies=frozenset((Body.KNIGHT, Body.BISHOP, Body.ROOK)),
        )

    def availability(self, actor: Piece, ability_id: str) -> str:
        return "NO_ABILITY"
