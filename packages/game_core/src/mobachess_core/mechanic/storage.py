"""Typed immutable mechanic storage shared by action strategies."""

from dataclasses import dataclass
from typing import cast


@dataclass(frozen=True)
class MechanicKey[T]:
    name: str
    state_type: type[T]
    default: T


@dataclass(frozen=True)
class MechanicStates:
    entries: tuple[tuple[MechanicKey[object], object], ...] = ()

    def __post_init__(self) -> None:
        entries = tuple((key, value) for key, value in self.entries)
        if len({key.name for key, _ in entries}) != len(entries):
            raise ValueError("Duplicate mechanic key")
        if any(not isinstance(value, key.state_type) for key, value in entries):
            raise TypeError("Wrong mechanic state type")
        object.__setattr__(self, "entries", entries)

    def get[T](self, key: MechanicKey[T]) -> T:
        return next(
            (cast(T, value) for candidate, value in self.entries if candidate == key), key.default
        )

    def with_state[T](self, key: MechanicKey[T], state: T) -> "MechanicStates":
        if not isinstance(state, key.state_type):
            raise TypeError("Wrong mechanic state type")
        return MechanicStates(
            tuple((k, v) for k, v in self.entries if k != key)
            + ((cast(MechanicKey[object], key), state),)
        )
