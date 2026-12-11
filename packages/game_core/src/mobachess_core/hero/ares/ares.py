from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.ares.rules import AresRules
from mobachess_core.hero.base import ResourceHero
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.items.state import ITEMS
from mobachess_core.state.models import Body, Piece, Position


@dataclass(frozen=True, init=False)
class AresHero(ResourceHero):
    def __init__(self, rules: AresRules = AresRules()) -> None:
        super().__init__("ARES", Body.BISHOP, "SPEAR", rules.spear_cooldown, rules.revenge_captures)
        object.__setattr__(self, "rules", rules)

    rules: AresRules = AresRules()

    def requests(
        self, context: HeroActionContext, actor: Piece, ability_id: str, borrowed: bool = False
    ) -> tuple[AbilityRequest, ...]:
        return tuple(
            AbilityRequest(actor.id, ability_id, target, borrowed=borrowed)
            for target in self.candidate_targets(actor, context.spell_range(actor, 0))
        )

    def candidate_targets(self, actor: Piece, extension: int = 0) -> tuple[Position, ...]:
        assert isinstance(actor, Piece) and actor.position is not None
        result = []
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == dc == 0:
                    continue
                end = actor.position
                for n in range(1, (3 if dr == 0 or dc == 0 else 2) + extension + 1):
                    square = Position(actor.position.row + dr * n, actor.position.column + dc * n)
                    if not 0 <= square.row < 8 or not 0 <= square.column < 8:
                        break
                    end = square
                if end != actor.position:
                    result.append(end)
        return tuple(result)

    def preview_available(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect:
        actor = context.pieces[request.actor_id]
        direction = request.target
        if request.destination is not None:
            return HeroEffect("INVALID_ABILITY_TARGET")
        if not isinstance(direction, Position):
            return HeroEffect("OUT_OF_BOUNDS")
        if not 0 <= direction.row < 8 or not 0 <= direction.column < 8:
            return HeroEffect("OUT_OF_BOUNDS")
        assert actor.position is not None
        if direction == actor.position:
            return HeroEffect("INVALID_ABILITY_TARGET")
        dr, dc = (
            direction.row - actor.position.row,
            direction.column - actor.position.column,
        )
        straight = dr == 0 or dc == 0
        distance = context.spell_range(actor, 3 if straight else 2)
        if (
            dr == dc == 0
            or not (straight or abs(dr) == abs(dc))
            or max(abs(dr), abs(dc)) > distance
        ):
            return HeroEffect("ABILITY_OUT_OF_RANGE")
        dr, dc = (dr > 0) - (dr < 0), (dc > 0) - (dc < 0)
        board = {p.position: p for p in context.pieces.values() if p.position is not None}
        carried = None
        landing = None
        updates = {}
        branches = context.mechanics.get(ITEMS).obstacles()
        obstacles = branches | context.passage if self.rules.stun_on_ground_collision else branches
        for n in range(1, distance + 1):
            cell = Position(actor.position.row + dr * n, actor.position.column + dc * n)
            if not 0 <= cell.row < 8 or not 0 <= cell.column < 8:
                break
            hit = board.get(cell)
            if carried is None:
                if cell in obstacles:
                    break
                if hit is None:
                    continue
                if (
                    hit.side is actor.side
                    or hit.body is Body.KING
                    or context.magic_immune(hit, actor)
                ):
                    break
                carried, landing = hit, cell
            elif hit is not None or cell in obstacles:
                until = context.turn_number + 1
                stun_target = (
                    hit
                    if hit is not None and hit.body is not Body.KING and not hit.potted
                    else None
                )
                if (
                    stun_target is not None
                    and stun_target.side is not actor.side
                    and not context.magic_immune(stun_target, actor)
                ):
                    updates[stun_target.id] = replace(
                        stun_target,
                        stunned_through_turn=max(stun_target.stunned_through_turn, until),
                    )
                if not carried.potted and (
                    self.rules.stun_on_ground_collision or stun_target is not None
                ):
                    carried = replace(
                        carried, stunned_through_turn=max(carried.stunned_through_turn, until)
                    )
                break
            else:
                landing = cell
                if cell in context.hostile_squares(carried.side):
                    break
        if carried is not None:
            updates[carried.id] = replace(carried, position=landing)
        return HeroEffect(
            updates=tuple(updates.values()),
            cost=AbilityCost(cooldown=self.rules.spear_cooldown),
        )
