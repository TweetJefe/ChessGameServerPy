"""Bounded immutable positions at turn beginnings."""

from dataclasses import dataclass

from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Piece, Position, Side


@dataclass(frozen=True)
class PositionFrame:
    turn: int
    side: Side
    positions: tuple[tuple[int, Position], ...]

    def __post_init__(self) -> None:
        positions = tuple((i, p) for i, p in self.positions)
        if (
            self.turn < 1
            or not isinstance(self.side, Side)
            or len(positions) != len(dict(positions))
            or any(i < 1 or not 0 <= p.row < 8 or not 0 <= p.column < 8 for i, p in positions)
        ):
            raise ValueError("Invalid position frame")
        object.__setattr__(self, "positions", positions)


@dataclass(frozen=True)
class PositionHistory:
    frames: tuple[PositionFrame, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "frames", tuple(self.frames))
        if len({f.turn for f in self.frames}) != len(self.frames):
            raise ValueError("Duplicate position frame")

    def add(self, frame: PositionFrame) -> "PositionHistory":
        if any(f.turn == frame.turn for f in self.frames):
            raise ValueError("Duplicate position frame")
        frames = self.frames + (frame,)
        keep = {
            f.turn
            for side in Side
            for f in sorted(
                (f for f in frames if f.side is side), key=lambda f: f.turn, reverse=True
            )[:3]
        }
        return PositionHistory(tuple(f for f in frames if f.turn in keep))

    def two_completed_turns_ago(self, piece: Piece, turn: int) -> Position | None:
        previous = sorted(
            (f for f in self.frames if f.side is piece.side and f.turn < turn),
            key=lambda f: f.turn,
            reverse=True,
        )[:2]
        return None if len(previous) < 2 else dict(previous[1].positions).get(piece.id)


POSITION_HISTORY = MechanicKey("positionHistory", PositionHistory, PositionHistory())
