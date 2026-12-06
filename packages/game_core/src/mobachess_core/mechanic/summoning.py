"""Saved SplitMix64 state, identical to Java SummonState.choose."""

from dataclasses import dataclass

from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Position


@dataclass(frozen=True)
class Choice:
    index: int
    next_state: int


@dataclass(frozen=True)
class SummonRecord:
    id: int
    source_id: int
    born_turn: int
    transforms_after_turn: int
    born_at: Position
    cause: str
    transformed: bool = False

    def __post_init__(self) -> None:
        if (
            self.source_id < 1
            or self.id <= self.source_id
            or self.born_turn < 1
            or self.transforms_after_turn <= self.born_turn
            or not 0 <= self.born_at.row < 8
            or not 0 <= self.born_at.column < 8
            or self.cause not in ("DEATH", "ULTIMATE")
        ):
            raise ValueError("Invalid summon origin")


@dataclass(frozen=True)
class SummonState:
    enabled: bool = True
    random_state: int = 0
    records: tuple[SummonRecord, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "records", tuple(self.records))
        if len(self.records) > 100_000 or len({r.id for r in self.records}) != len(self.records):
            raise ValueError("Invalid summon records")
        if not -(1 << 63) <= self.random_state < (1 << 63):
            raise ValueError("Invalid signed random state")
        if not self.enabled and (self.random_state or self.records):
            raise ValueError("Disabled random state")

    def choose(self, count: int) -> Choice:
        if not self.enabled or count < 1:
            raise ValueError("No summon choices")
        mask = (1 << 64) - 1
        next_state = (self.random_state + 0x9E3779B97F4A7C15) & mask
        value = next_state
        value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & mask
        value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & mask
        value ^= value >> 31
        return Choice(
            value % count, next_state if next_state < (1 << 63) else next_state - (1 << 64)
        )


SUMMONS = MechanicKey("summons", SummonState, SummonState())
