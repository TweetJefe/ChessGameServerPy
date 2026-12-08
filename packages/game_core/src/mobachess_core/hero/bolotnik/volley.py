"""Saved volley randomness; previews draw from immutable copies only."""

from dataclasses import dataclass
from secrets import randbits

from mobachess_core.mechanic.storage import MechanicKey, MechanicStates
from mobachess_core.mechanic.summoning import SummonState
from mobachess_core.state.models import Position


@dataclass(frozen=True)
class BolotnikState:
    random_state: int = 0
    cast_sequence: int = 0

    def __post_init__(self) -> None:
        if (
            type(self.random_state) is not int
            or not -(1 << 63) <= self.random_state < (1 << 63)
            or type(self.cast_sequence) is not int
            or self.cast_sequence < 0
        ):
            raise ValueError("Invalid Bolotnik random state")

    def choose(
        self, candidates: tuple[Position, ...]
    ) -> tuple[tuple[Position, ...], "BolotnikState"]:
        available = list(candidates)
        state = self.random_state
        selected = []
        for _ in range(3):
            choice = SummonState(random_state=state).choose(len(available))
            state = choice.next_state
            selected.append(available.pop(choice.index))
        return tuple(selected), BolotnikState(state, self.cast_sequence + 1)


BOLOTNIK_VOLLEY = MechanicKey("bolotnikVolley", BolotnikState, BolotnikState())


def initialize_volley(mechanics: MechanicStates) -> MechanicStates:
    if any(key == BOLOTNIK_VOLLEY for key, _ in mechanics.entries):
        return mechanics
    seed = randbits(64)
    return mechanics.with_state(
        BOLOTNIK_VOLLEY, BolotnikState(seed if seed < 1 << 63 else seed - (1 << 64))
    )
