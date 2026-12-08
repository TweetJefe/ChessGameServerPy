from dataclasses import dataclass

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.items.state import ITEMS
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import PieceStatus, Position, Side


@dataclass(frozen=True)
class MudCell:
    owner_id: int
    kind: str
    expires_after_turn: int

    def __post_init__(self) -> None:
        if (
            self.owner_id < 1
            or self.kind not in ("MUD", "AMBUSH")
            or (
                self.expires_after_turn <= 0 if self.kind == "MUD" else self.expires_after_turn != 0
            )
        ):
            raise ValueError("Invalid mud cell")


@dataclass(frozen=True)
class TerrainState:
    cells: tuple[tuple[Position, MudCell], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "cells", tuple((square, cell) for square, cell in self.cells))
        if len(dict(self.cells)) != len(self.cells) or any(
            not 0 <= p.row < 8 or not 0 <= p.column < 8 for p, _ in self.cells
        ):
            raise ValueError("Invalid terrain placement")


TERRAIN = MechanicKey("terrain", TerrainState, TerrainState())


def hostile_squares(context: HeroActionContext, side: Side) -> frozenset[Position]:
    return frozenset(
        p
        for p, c in context.mechanics.get(TERRAIN).cells
        if context.pieces[c.owner_id].side is not side
    )


def blocks_ray(source: Position, target: Position, squares: frozenset[Position]) -> bool:
    dr, dc = target.row - source.row, target.column - source.column
    if dr and dc and abs(dr) != abs(dc):
        return False
    return any(
        Position(
            source.row + ((dr > 0) - (dr < 0)) * n,
            source.column + ((dc > 0) - (dc < 0)) * n,
        )
        in squares
        for n in range(1, max(abs(dr), abs(dc)))
    )


def validate(context: HeroActionContext) -> None:
    hidden = set()
    for square, cell in context.mechanics.get(TERRAIN).cells:
        owner = context.pieces.get(cell.owner_id)
        if (
            owner is None
            or not context.owns_effect(owner, "BOLOTNIK")
            or owner.status
            in (
                PieceStatus.CAPTURED,
                PieceStatus.DESTROYED,
                PieceStatus.REPLACED,
                PieceStatus.DISSOLVED,
            )
        ):
            raise ValueError("Invalid terrain owner")
        if cell.kind == "AMBUSH":
            if owner.status is not PieceStatus.HIDDEN_BOG:
                raise ValueError("Ambush without hidden hero")
            hidden.add(owner.id)
        elif cell.expires_after_turn < context.turn_number:
            raise ValueError("Expired mud")
        occupant = next((p for p in context.pieces.values() if p.position == square), None)
        if (
            occupant
            and occupant.side is not owner.side
            and occupant.hero_id != "ILLUSION"
            and not owner.potted
            and not context.blocks(owner, "PASSIVES")
            and not context.blocks(occupant, "CAPTURE")
            and not context.magic_immune(occupant, owner)
            and not context.mechanics.get(ITEMS).is_mud_survivor(occupant.id, square)
            and not occupant.potted
            and not occupant.boxed_through_turn
        ):
            raise ValueError("Unresolved enemy on mud")
    if any(
        (p.status is PieceStatus.HIDDEN_BOG) != (p.id in hidden) for p in context.pieces.values()
    ):
        raise ValueError("Hidden hero differs from ambush")
