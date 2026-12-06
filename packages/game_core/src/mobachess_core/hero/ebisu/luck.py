"""Сохраняемая случайность предметного ультимейта Ebisu."""

from dataclasses import dataclass
from secrets import randbits

from mobachess_core.items.catalog import CATALOG
from mobachess_core.mechanic.storage import MechanicKey, MechanicStates
from mobachess_core.mechanic.summoning import SummonState

OUTCOMES: tuple[str | None, ...] = (*CATALOG, None)
LUCK_ABILITY = "EBISU_LUCK"


@dataclass(frozen=True)
class EbisuLuckState:
    random_state: int = 0

    def __post_init__(self) -> None:
        if type(self.random_state) is not int or not -(1 << 63) <= self.random_state < (1 << 63):
            raise ValueError("Invalid Ebisu random state")

    def draw(self, count: int) -> tuple[int, "EbisuLuckState"]:
        if type(count) is not int or not 1 <= count <= 1 << 64:
            raise ValueError("Invalid number of luck outcomes")
        # Rejection sampling gives each outcome the same probability.
        limit = ((1 << 64) // count) * count
        state = self.random_state
        while True:
            choice = SummonState(random_state=state).choose(1 << 64)
            state = choice.next_state
            if choice.index < limit:
                return choice.index % count, EbisuLuckState(state)


EBISU_LUCK = MechanicKey("ebisuLuck", EbisuLuckState, EbisuLuckState())


def initialize_luck(mechanics: MechanicStates) -> MechanicStates:
    if any(key == EBISU_LUCK for key, _ in mechanics.entries):
        return mechanics
    seed = randbits(64)
    signed = seed if seed < 1 << 63 else seed - (1 << 64)
    return mechanics.with_state(EBISU_LUCK, EbisuLuckState(signed))
