"""Read-only inputs supplied to stateless hero strategies."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobachess_core.hero.registry import HeroRegistry

from mobachess_core.items.state import ITEMS
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.sandbox.policy import SANDBOX
from mobachess_core.state.models import Piece, Position, Side


@dataclass(frozen=True)
class HeroActionContext:
    pieces: Mapping[int, Piece]
    turn_number: int = 1
    mechanics: MechanicStates = MechanicStates()

    obstacles: tuple[tuple[Side, frozenset[Position]], ...] = ()

    active_side: Side = Side.WHITE
    restrictions: tuple[tuple[int, frozenset[str]], ...] = ()
    passage: frozenset[Position] = frozenset()
    attack_disabled: frozenset[int] = frozenset()
    registry: "HeroRegistry | None" = None

    def uses_ordinary_move(self, actor: Piece | None) -> bool:
        return not self.blocks(actor, "INDEPENDENT_MOVE_ONLY")

    def move_available(self, actor: Piece, move_used: bool) -> bool:
        if self.blocks(actor, "BOX_MOVE_USED"):
            return False
        return not move_used or (
            self.registry is not None and self.registry.extra_move(self, actor)
        )

    def spell_range(self, actor: Piece, base: int) -> int:
        """Extend bounded casting distance, without changing an effect's footprint."""
        return base + int(self.mechanics.get(ITEMS).has_telescope(actor.id))

    def magic_immune(self, target: Piece, caster: Piece) -> bool:
        return target.side is not caster.side and self.mechanics.get(ITEMS).immune(target.id)

    def resource_ready(self, actor: Piece, code: str) -> str:
        if self.mechanics.get(SANDBOX).enabled and code in {
            "ULTIMATE_NOT_READY",
            "ABILITY_COOLDOWN",
        }:
            return "SUCCESS"
        if code == "ULTIMATE_NOT_READY" and self.mechanics.get(ITEMS).has_root(actor.id):
            return "SUCCESS"
        return code

    def owns_effect(self, piece: Piece, hero_id: str) -> bool:
        return (
            self.registry.owns_effect(self, piece, hero_id)
            if self.registry is not None
            else piece.hero_id == hero_id
        )

    def blocks(self, piece: Piece | None, restriction: str) -> bool:
        return piece is not None and restriction in dict(self.restrictions).get(
            piece.id, frozenset()
        )

    def hostile_squares(self, side: Side) -> frozenset[Position]:
        return self.movement_obstacles(side) | self.mechanics.get(ITEMS).obstacles()

    def movement_obstacles(self, side: Side) -> frozenset[Position]:
        """Terrain that blocks even knight jumps. Branches use the passage rules."""
        return dict(self.obstacles).get(side, frozenset())

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "restrictions", tuple((i, frozenset(r)) for i, r in self.restrictions)
        )
        object.__setattr__(self, "passage", frozenset(self.passage))
        object.__setattr__(self, "attack_disabled", frozenset(self.attack_disabled))
        object.__setattr__(self, "pieces", MappingProxyType(dict(self.pieces)))
        object.__setattr__(
            self, "obstacles", tuple((side, frozenset(squares)) for side, squares in self.obstacles)
        )
