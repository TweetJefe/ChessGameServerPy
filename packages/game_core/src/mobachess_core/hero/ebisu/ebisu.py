"""Ebisu abilities and the legacy swallow behavior for saved games."""

from dataclasses import dataclass, replace

from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.ebisu.luck import EBISU_LUCK, LUCK_ABILITY, OUTCOMES
from mobachess_core.hero.ebisu.rules import EbisuRules
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.items.catalog import CATALOG, SLOTS
from mobachess_core.items.state import ITEMS, EquippedItem
from mobachess_core.rules import chess as chess
from mobachess_core.state.models import Body, GameEvent, Piece, PieceStatus, Position


@dataclass(frozen=True)
class EbisuHero:
    rules: EbisuRules = EbisuRules()

    def validate(self, actor: Piece) -> None:
        if (
            actor.body is not Body.ROOK
            or not 0 <= actor.cooldown <= self.rules.hook_cooldown
            or not 0 <= actor.ultimate_charge <= self.rules.ultimate_captures
        ):
            raise ValueError("Invalid Ebisu state")

    def availability(self, actor: Piece, ability_id: str) -> str:
        if actor.potted:
            return "POTTED"
        if not ability_id:
            return "INVALID_ABILITY"
        if actor.status is not PieceStatus.BOARD:
            return "EMPTY_SOURCE"
        ultimate = LUCK_ABILITY if self.rules.luck_ultimate else "SWALLOW"
        if actor.hero_id != "PUDGE" or ability_id not in ("HOOK", ultimate):
            return "NO_ABILITY"
        if ability_id == "HOOK" and actor.cooldown:
            return "ABILITY_COOLDOWN"
        if ability_id in ("SWALLOW", LUCK_ABILITY):
            if ability_id == "SWALLOW" and actor.stored_piece_id is not None:
                return "ALREADY_SWALLOWED"
            if actor.ultimate_charge < self.rules.ultimate_captures:
                return "ULTIMATE_NOT_READY"
        return "SUCCESS"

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
        pieces = context.pieces
        actor = pieces[request.actor_id]
        if request.ability_id == LUCK_ABILITY:
            if request.target is not None or request.destination is not None:
                return HeroEffect("INVALID_ABILITY_TARGET")
            return self._luck(context, actor)
        if request.ability_id == "SWALLOW" and actor.stored_piece_id is not None:
            return HeroEffect("ALREADY_SWALLOWED")
        if request.destination is not None:
            return HeroEffect("INVALID_ABILITY_TARGET")
        if request.target is None:
            return HeroEffect("OUT_OF_BOUNDS")
        if not chess.inside(request.target):
            return HeroEffect("OUT_OF_BOUNDS")
        target = next((p for p in pieces.values() if p.position == request.target), None)
        if target is None or target.id == actor.id:
            return HeroEffect("INVALID_ABILITY_TARGET")
        if target is not None and context.magic_immune(target, actor):
            return HeroEffect("MAGIC_IMMUNE")
        if target.body is Body.KING:
            return HeroEffect("KING_IMMUNE")
        assert actor.position is not None and target.position is not None
        dr = target.position.row - actor.position.row
        dc = target.position.column - actor.position.column
        distance = max(abs(dr), abs(dc))
        if request.ability_id == "HOOK":
            if context.blocks(target, "DISPLACEMENT"):
                return HeroEffect("PROTECTED_OBSTACLE")
            if target.body is Body.EGG:
                return HeroEffect("IMMOBILE")
            if distance > context.spell_range(actor, 3) or not (
                dr == 0 or dc == 0 or self.rules.hook_diagonals and abs(dr) == abs(dc)
            ):
                return HeroEffect("ABILITY_OUT_OF_RANGE")
            board = {p.position: p for p in pieces.values() if p.position is not None}
            if not chess.clear(board, actor.position, target.position):
                return HeroEffect("ABILITY_BLOCKED")
            landing = Position(
                actor.position.row + (dr > 0) - (dr < 0),
                actor.position.column + (dc > 0) - (dc < 0),
            )
            if chess.blocks_path(
                target.position,
                landing,
                Body.ROOK,
                context.hostile_squares(target.side),
            ):
                return HeroEffect("MUD_BLOCKED")
            return HeroEffect(
                updates=(replace(target, position=landing),),
                cost=AbilityCost(cooldown=self.rules.hook_cooldown),
            )
        if (
            distance > context.spell_range(actor, 1)
            or not self.rules.swallow_diagonals
            and dr != 0
            and dc != 0
        ):
            return HeroEffect("ABILITY_OUT_OF_RANGE")
        if target.potted:
            return HeroEffect("POTTED")
        if target.side is not actor.side:
            return HeroEffect("INVALID_ABILITY_TARGET")
        return HeroEffect(
            updates=(
                replace(target, position=None, status=PieceStatus.SWALLOWED),
                replace(actor, stored_piece_id=target.id),
            ),
            cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
        )

    def _luck(self, context: HeroActionContext, actor: Piece) -> HeroEffect:
        items = context.mechanics.get(ITEMS)
        slot = next((s for s in range(SLOTS) if items.get_slot(actor.id, s) is None), None)
        if slot is None:
            return HeroEffect("INVENTORY_FULL")
        choice, random = context.mechanics.get(EBISU_LUCK).draw(len(OUTCOMES))
        winner = OUTCOMES[choice]
        if winner is None:
            available = list(CATALOG)
            reels = []
            for _ in range(3):
                index, random = random.draw(len(available))
                reels.append(available.pop(index))
        else:
            reels = [winner] * 3
            items = replace(
                items, inventory=items.inventory + (EquippedItem(actor.id, slot, winner),)
            )
        mechanics = context.mechanics.with_state(EBISU_LUCK, random)
        if winner is not None:
            mechanics = mechanics.with_state(ITEMS, items)
        return HeroEffect(
            cost=AbilityCost(ultimate_charge=self.rules.ultimate_captures),
            mechanics=mechanics,
            events=(
                GameEvent(
                    0,
                    "MECHANIC_EFFECT",
                    0,
                    actor.id,
                    from_position=actor.position,
                    to_position=actor.position,
                    effect_type="ebisu.luck",
                    effect_attributes=(
                        ("item", winner or ""),
                        ("slot", str(slot)),
                        *((f"reel_{index}", item) for index, item in enumerate(reels)),
                    ),
                ),
            ),
        )

    def replenish(self, actor: Piece) -> Piece:
        return replace(actor, cooldown=0, ultimate_charge=self.rules.ultimate_captures)

    def after_capture(self, actor: Piece) -> Piece:
        if actor.potted:
            return actor
        return replace(
            actor,
            ultimate_charge=min(self.rules.ultimate_captures, actor.ultimate_charge + 1),
        )


def luck_inventory_guard(context: HeroActionContext, actor: Piece, ability_id: str) -> str:
    if ability_id == LUCK_ABILITY and all(
        context.mechanics.get(ITEMS).get_slot(actor.id, slot) is not None for slot in range(SLOTS)
    ):
        return "INVENTORY_FULL"
    return "SUCCESS"
