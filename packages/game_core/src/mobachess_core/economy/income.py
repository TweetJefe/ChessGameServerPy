"""Периодический доход за завершённые собственные ходы."""

from dataclasses import dataclass

from mobachess_core.economy.gold import GoldChange, GoldState
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import GameEvent, Side


@dataclass(frozen=True)
class TurnIncomeRules:
    enabled: bool = True

    def __post_init__(self) -> None:
        if type(self.enabled) is not bool:
            raise ValueError("Invalid turn income rules")


# Missing in older checkpoints: keep their original economy during replay.
TURN_INCOME = MechanicKey("turnIncome", TurnIncomeRules, TurnIncomeRules(enabled=False))

INCOME_INTERVAL = 3
INCOME_HALVES = 4


def finish_turn_income(
    economy: GoldState, side: Side, turn: int, events: tuple[GameEvent, ...]
) -> GoldState:
    if not economy.enabled:
        return economy
    skipped = {event.turn_number for event in events if event.effect_type == "turnFlow.skipped"}
    completed = 1 + sum(
        event.kind == "END_TURN"
        and event.turn_number % 2 == turn % 2
        and event.turn_number not in skipped
        for event in events
    )
    if completed % INCOME_INTERVAL:
        return economy
    return economy.apply(GoldChange(turn, "INCOME", side, 0, None, INCOME_HALVES))
