"""Immutable clouds and concealment, read with an explicit recipient."""

from dataclasses import dataclass

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Piece, PieceStatus, Position, Side


@dataclass(frozen=True)
class Cloud:
    source_id: int
    center: Position
    cast_turn: int
    expires_after_turn: int

    def __post_init__(self) -> None:
        if (
            self.source_id < 1
            or not 0 <= self.center.row < 8
            or not 0 <= self.center.column < 8
            or self.cast_turn < 1
            or self.expires_after_turn <= self.cast_turn
        ):
            raise ValueError("Invalid cloud")

    def contains(self, square: Position | None) -> bool:
        return (
            square is not None
            and max(
                abs(square.row - self.center.row),
                abs(square.column - self.center.column),
            )
            <= 1
        )


@dataclass(frozen=True)
class Invisibility:
    cast_turn: int
    expires_after_turn: int

    def __post_init__(self) -> None:
        if self.cast_turn < 1 or self.expires_after_turn <= self.cast_turn:
            raise ValueError("Invalid invisibility")


@dataclass(frozen=True)
class FaunState:
    clouds: tuple[Cloud, ...] = ()
    invisible: tuple[tuple[int, Invisibility], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "clouds", tuple(self.clouds))
        object.__setattr__(
            self, "invisible", tuple((piece_id, effect) for piece_id, effect in self.invisible)
        )
        if len(dict(self.invisible)) != len(self.invisible):
            raise ValueError("Duplicate invisible piece")

    def silenced(self, actor: Piece, context: HeroActionContext) -> bool:
        return any(
            cloud.contains(actor.position)
            and (source := context.pieces.get(cloud.source_id)) is not None
            and source.side is not actor.side
            and not context.magic_immune(actor, source)
            for cloud in self.clouds
        )

    def hidden(self, piece: Piece, viewer: Side) -> bool:
        return piece.side is not viewer and piece.id in dict(self.invisible)


FAUN = MechanicKey("faun", FaunState, FaunState())


def hidden_piece(context: HeroActionContext, piece: Piece, viewer: Side) -> bool:
    return piece.side is not viewer and (
        piece.status is PieceStatus.HIDDEN_BOG or context.mechanics.get(FAUN).hidden(piece, viewer)
    )


def validate(context: HeroActionContext) -> None:
    state = context.mechanics.get(FAUN)
    for cloud in state.clouds:
        source = context.pieces.get(cloud.source_id)
        if (
            source is None
            or not context.owns_effect(source, "FAUN")
            or cloud.cast_turn > context.turn_number
            or cloud.expires_after_turn < context.turn_number
        ):
            raise ValueError("Invalid cloud source or lifetime")
    for piece_id, effect in state.invisible:
        piece = context.pieces.get(piece_id)
        if (
            piece is None
            or not context.owns_effect(piece, "FAUN")
            or piece.status
            in (
                PieceStatus.CAPTURED,
                PieceStatus.DESTROYED,
                PieceStatus.REPLACED,
                PieceStatus.DISSOLVED,
            )
            or piece.potted
            or effect.cast_turn > context.turn_number
            or effect.expires_after_turn < context.turn_number
        ):
            raise ValueError("Invalid invisible piece")
