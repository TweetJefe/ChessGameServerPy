from dataclasses import dataclass

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Body, Piece, Position


@dataclass(frozen=True)
class Vine:
    source: int
    cast_turn: int
    until: int
    cells: tuple[Position, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "cells", tuple(self.cells))
        if (
            self.source < 1
            or self.cast_turn < 1
            or self.until <= self.cast_turn
            or not 1 <= len(self.cells) <= 7
            or len(set(self.cells)) != len(self.cells)
            or any(not 0 <= p.row < 8 or not 0 <= p.column < 8 for p in self.cells)
        ):
            raise ValueError("Invalid vine patch")


@dataclass(frozen=True)
class Tree:
    source: int
    target: int
    cast_turn: int
    until: int
    square: Position

    def __post_init__(self) -> None:
        if (
            self.source < 1
            or self.target < 1
            or self.source == self.target
            or self.cast_turn < 1
            or self.until != 0
            and self.until <= self.cast_turn
            or not 0 <= self.square.row < 8
            or not 0 <= self.square.column < 8
        ):
            raise ValueError("Invalid tree effect")


@dataclass(frozen=True)
class LeshyState:
    vines: tuple[Vine, ...] = ()
    trees: tuple[Tree, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "vines", tuple(self.vines))
        object.__setattr__(self, "trees", tuple(self.trees))
        if len({t.target for t in self.trees}) != len(self.trees):
            raise ValueError("Duplicate tree")

    @property
    def cells(self) -> frozenset[Position]:
        return frozenset(p for v in self.vines for p in v.cells)

    def expire(self, turn: int) -> "LeshyState":
        return LeshyState(
            tuple(v for v in self.vines if v.until > turn),
            tuple(t for t in self.trees if t.until == 0 or t.until > turn),
        )


LESHY = MechanicKey("leshy", LeshyState, LeshyState())
TREE_RESTRICTIONS = frozenset(
    (
        "ORDINARY_MOVE",
        "ATTACK",
        "ABILITIES",
        "ITEMS",
        "CAPTURE",
        "DISPLACEMENT",
        "PASSIVES",
        "TRANSFORMATION",
    )
)


def restrictions(context: HeroActionContext, piece: Piece) -> frozenset[str]:
    state = context.mechanics.get(LESHY)
    if any(t.target == piece.id for t in state.trees):
        return TREE_RESTRICTIONS
    return (
        frozenset(("ORDINARY_MOVE", "ATTACK"))
        if piece.body is not Body.KING and piece.position in state.cells
        else frozenset()
    )


def passage(context: HeroActionContext) -> frozenset[Position]:
    return context.mechanics.get(LESHY).cells


def validate(context: HeroActionContext) -> None:
    state = context.mechanics.get(LESHY)
    for vine in state.vines:
        source = context.pieces.get(vine.source)
        if (
            source is None
            or not context.owns_effect(source, "LESHY")
            or vine.until < context.turn_number
        ):
            raise ValueError("Invalid vine source or lifetime")
    for tree in state.trees:
        source, target = context.pieces.get(tree.source), context.pieces.get(tree.target)
        if (
            source is None
            or not context.owns_effect(source, "LESHY")
            or target is None
            or target.position != tree.square
            or target.body is Body.KING
            or tree.until != 0
            and tree.until < context.turn_number
        ):
            raise ValueError("Missing or overdue tree")
