"""A request to skip the next opposing turn."""

from dataclasses import dataclass

from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Side


@dataclass(frozen=True)
class PendingSkip:
    source: int
    turn: int
    side: Side

    def __post_init__(self) -> None:
        if self.source < 1 or self.turn < 2 or not isinstance(self.side, Side):
            raise ValueError("Invalid turn skip")


@dataclass(frozen=True)
class TurnFlowState:
    pending: PendingSkip | None = None


TURN_FLOW = MechanicKey("turnFlow", TurnFlowState, TurnFlowState())
