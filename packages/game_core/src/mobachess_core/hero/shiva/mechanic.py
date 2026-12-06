from dataclasses import dataclass

from mobachess_core.creation.state import CREATION
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import REMOVED, Piece, PieceStatus, Position, Side


@dataclass(frozen=True)
class Lotus:
    id: int
    source: int
    turn: int
    until: int
    radius: int
    square: Position

    def __post_init__(self) -> None:
        if (
            self.id < 1
            or self.source < 1
            or self.id == self.source
            or self.turn < 1
            or self.until <= self.turn
            or not 1 <= self.radius <= 7
            or not 0 <= self.square.row < 8
            or not 0 <= self.square.column < 8
        ):
            raise ValueError("Invalid lotus")


@dataclass(frozen=True)
class ShivaState:
    seed: int = 0
    random_state: int = 0
    lotuses: tuple[Lotus, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "lotuses", tuple(self.lotuses))
        if len({lotus.id for lotus in self.lotuses}) != len(self.lotuses) or any(
            not -(1 << 63) <= v < (1 << 63) for v in (self.seed, self.random_state)
        ):
            raise ValueError("Invalid Shiva state")


SHIVA = MechanicKey("shiva", ShivaState, ShivaState())


def reveals(context: HeroActionContext, viewer: Side, square: Position, kind: str) -> bool:
    if kind == "ILLUSION":
        return False
    return any(
        (piece := context.pieces.get(lotus.id)) is not None
        and piece.position is not None
        and piece.status not in REMOVED
        and piece.side is viewer
        and not piece.potted
        and not context.blocks(piece, "PASSIVES")
        and max(abs(lotus.square.row - square.row), abs(lotus.square.column - square.column))
        <= lotus.radius
        for lotus in context.mechanics.get(SHIVA).lotuses
    )


def reveal_piece(context: HeroActionContext, piece: Piece, viewer: Side) -> bool:
    return (
        piece.position is not None
        and piece.status is PieceStatus.BOARD
        and piece.hero_id != "ILLUSION"
        and reveals(context, viewer, piece.position, "INVISIBILITY")
    )


def validate(context: HeroActionContext) -> None:
    state = context.mechanics.get(SHIVA)
    creation = context.mechanics.get(CREATION)
    births = {b.id: b for b in creation.births}
    for lotus in state.lotuses:
        piece, birth = context.pieces.get(lotus.id), births.get(lotus.id)
        if (
            piece is None
            or birth is None
            or birth.caster != lotus.source
            or birth.square != lotus.square
        ):
            raise ValueError("Lotus without creation provenance")
        if piece.position is not None and piece.position != lotus.square:
            raise ValueError("Moved lotus")
    if len(creation.used_corpses) != sum(b.corpse is not None for b in creation.births):
        raise ValueError("Corpse reused")
    for birth in creation.births:
        if birth.id not in context.pieces or birth.caster not in context.pieces:
            raise ValueError("Creation without identity")
        if birth.corpse is not None and (
            birth.corpse not in context.pieces
            or context.pieces[birth.corpse].side is not context.pieces[birth.id].side
        ):
            raise ValueError("Revival changed corpse side")
