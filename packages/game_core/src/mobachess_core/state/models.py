"""Immutable domain values; no transport-specific data."""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from mobachess_core.mechanic.storage import MechanicStates

if TYPE_CHECKING:
    from mobachess_core.economy.gold import GoldState


class Side(StrEnum):
    WHITE = "WHITE"
    BLACK = "BLACK"

    @property
    def opponent(self) -> "Side":
        return Side.BLACK if self is Side.WHITE else Side.WHITE


class Body(StrEnum):
    PAWN = "PAWN"
    KNIGHT = "KNIGHT"
    BISHOP = "BISHOP"
    ROOK = "ROOK"
    QUEEN = "QUEEN"
    KING = "KING"
    EGG = "EGG"
    ARCHBISHOP = "ARCHBISHOP"
    WARD = "WARD"


class PieceStatus(StrEnum):
    BOARD = "BOARD"
    SWALLOWED = "SWALLOWED"
    HIDDEN_BOG = "HIDDEN_BOG"
    CAPTURED = "CAPTURED"
    DESTROYED = "DESTROYED"
    REPLACED = "REPLACED"
    DISSOLVED = "DISSOLVED"


class GameMode(StrEnum):
    CLASSIC = "CLASSIC"
    MOBA = "MOBA"


@dataclass(frozen=True, order=True)
class Position:
    row: int
    column: int


@dataclass(frozen=True)
class Piece:
    id: int
    side: Side
    body: Body
    position: Position | None
    hero_id: str | None = None
    cooldown: int = 0
    ultimate_charge: int = 0
    stored_piece_id: int | None = None
    status: PieceStatus = PieceStatus.BOARD
    blind_turns: int = 0
    stunned_through_turn: int = 0
    starting_color: int | None = None
    potted: bool = False
    boxed_through_turn: int = 0


REMOVED = (PieceStatus.CAPTURED, PieceStatus.DESTROYED, PieceStatus.REPLACED, PieceStatus.DISSOLVED)


@dataclass(frozen=True)
class ClockSnapshot:
    white_ns: int
    black_ns: int
    running_side: Side | None


@dataclass(frozen=True)
class Outcome:
    winner: Side | None = None
    reason: str | None = None

    @property
    def finished(self) -> bool:
        return self.reason is not None


@dataclass(frozen=True)
class GameEvent:
    id: int
    kind: str
    turn_number: int
    actor_id: int | None = None
    target_id: int | None = None
    from_position: Position | None = None
    to_position: Position | None = None
    ability_id: str | None = None
    cause: str | None = None
    effect_type: str | None = None
    effect_attributes: tuple[tuple[str, str], ...] = ()
    borrowed: bool = False
    copied_ability_id: str | None = None

    @property
    def canonical_kind(self) -> str:
        return "MECHANIC_EFFECT" if self.effect_type else self.kind

    @property
    def legacy_kind(self) -> str:
        return self.kind


@dataclass(frozen=True)
class GameSnapshot:
    version: int
    pieces: tuple[Piece, ...]
    active: Side
    turn_number: int
    move_used: bool
    clock: ClockSnapshot
    outcome: Outcome
    ability_used: bool = False
    events: tuple[GameEvent, ...] = ()
    white_halves: int = 0
    black_halves: int = 0
    castling_rights: frozenset[tuple[Side, bool]] = frozenset()
    en_passant_target: Position | None = None
    mechanics: MechanicStates = MechanicStates()

    @property
    def economy(self) -> "GoldState":
        from mobachess_core.economy.gold import GOLD

        return self.mechanics.get(GOLD)


@dataclass(frozen=True)
class ActionResult:
    accepted: bool
    code: str
