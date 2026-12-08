"""Resolve one landing against the state settled after the previous landing."""

from dataclasses import dataclass, replace

from mobachess_core.hero.bolotnik.terrain import TERRAIN, MudCell, TerrainState
from mobachess_core.hero.bolotnik.terrain_reaction import entry
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.items.state import ITEMS
from mobachess_core.state.models import PieceStatus, Position


@dataclass(frozen=True)
class VolleyLanding:
    owner_id: int
    destination: Position
    expires_after_turn: int
    launch_index: int
    volley_sequence: int

    def __call__(self, context: HeroActionContext) -> HeroEffect:
        owner = context.pieces[self.owner_id]
        if owner.status is not PieceStatus.BOARD:
            return HeroEffect()
        cells = dict(context.mechanics.get(TERRAIN).cells)
        cells[self.destination] = MudCell(self.owner_id, "MUD", self.expires_after_turn)
        landed = replace(
            context,
            mechanics=context.mechanics.with_state(
                TERRAIN, TerrainState(tuple(sorted(cells.items())))
            ),
        )
        target = next((p for p in context.pieces.values() if p.position == self.destination), None)
        effect = entry(context, landed, () if target is None else (target.id,))
        if (
            target is not None
            and target.side is not owner.side
            and (target.potted or target.boxed_through_turn)
        ):
            mechanics = effect.mechanics or landed.mechanics
            effect = replace(
                effect,
                mechanics=mechanics.with_state(
                    ITEMS, mechanics.get(ITEMS).mark_mud_survivor(target.id, self.destination)
                ),
            )
        return replace(
            effect,
            captures=tuple(
                replace(
                    capture,
                    from_position=owner.position,
                    effect_attributes=(
                        ("launch_index", str(self.launch_index)),
                        ("volley_sequence", str(self.volley_sequence)),
                    ),
                )
                for capture in effect.captures
            ),
        )
