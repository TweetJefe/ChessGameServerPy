from dataclasses import dataclass

from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.mechanic.summoning import SummonState
from mobachess_core.state.models import Position


@dataclass(frozen=True)
class SupernovaState:
    seed: int = 0
    random: int = 0

    def __post_init__(self) -> None:
        if any(not -(1 << 63) <= v < (1 << 63) for v in (self.seed, self.random)):
            raise ValueError("Invalid Supernova random state")


@dataclass(frozen=True)
class Placement:
    id: int
    from_position: Position
    to_position: Position


SUPERNOVA = MechanicKey("supernova", SupernovaState, SupernovaState())


def shuffle(pieces: tuple[Placement, ...], random: int) -> tuple[tuple[Placement, ...], int]:
    destinations = [p.from_position for p in pieces]
    for i in range(len(destinations) - 1, 0, -1):
        choice = SummonState(True, random).choose(i + 1)
        random = choice.next_state
        destinations[i], destinations[choice.index] = destinations[choice.index], destinations[i]
    return tuple(
        Placement(p.id, p.from_position, destinations[i]) for i, p in enumerate(pieces)
    ), random
