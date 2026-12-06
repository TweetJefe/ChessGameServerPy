from dataclasses import dataclass

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Position, Side


@dataclass(frozen=True)
class MineCell:
    owner_id: int
    planted_turn: int

    def __post_init__(self) -> None:
        if self.owner_id < 1 or self.planted_turn < 1:
            raise ValueError("Invalid mine")


@dataclass(frozen=True)
class Trigger:
    owner_id: int
    victim_id: int
    square: Position
    turn: int


@dataclass(frozen=True)
class Blast:
    owner_id: int
    turn: int
    landing: Position
    corner: Position
    size: int = 1

    def __post_init__(self) -> None:
        if self.size not in (1, 2):
            raise ValueError("Invalid blast size")

    def contains(self, square: Position) -> bool:
        return (
            0 <= square.row - self.corner.row < self.size
            and 0 <= square.column - self.corner.column < self.size
        )


@dataclass(frozen=True)
class MineState:
    cells: tuple[tuple[Position, MineCell], ...] = ()
    triggers: tuple[Trigger, ...] = ()
    blasts: tuple[Blast, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "cells", tuple((square, cell) for square, cell in self.cells))
        object.__setattr__(self, "triggers", tuple(self.triggers))
        object.__setattr__(self, "blasts", tuple(self.blasts))
        if len(dict(self.cells)) != len(self.cells) or any(
            not 0 <= s.row < 8 or not 0 <= s.column < 8 for s, _ in self.cells
        ):
            raise ValueError("Invalid mine cells")


MINES = MechanicKey("mines", MineState, MineState())


def visible_mines(
    context: HeroActionContext, viewer: Side
) -> tuple[tuple[Position, MineCell], ...]:
    return tuple(
        (s, c)
        for s, c in context.mechanics.get(MINES).cells
        if context.pieces[c.owner_id].side is viewer
    )


def validate(context: HeroActionContext) -> None:
    for square, mine in context.mechanics.get(MINES).cells:
        owner = context.pieces.get(mine.owner_id)
        if (
            owner is None
            or not context.owns_effect(owner, "MOLEMINER")
            or mine.planted_turn > context.turn_number
        ):
            raise ValueError("Invalid mine source")
        occupant = next((p for p in context.pieces.values() if p.position == square), None)
        if (
            occupant
            and occupant.side is not owner.side
            and not occupant.potted
            and not context.blocks(owner, "PASSIVES")
            and not context.blocks(occupant, "CAPTURE")
            and not context.magic_immune(occupant, owner)
        ):
            raise ValueError("Unresolved mine entrant")
