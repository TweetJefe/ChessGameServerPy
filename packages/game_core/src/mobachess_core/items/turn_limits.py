"""Общий бюджет покупок и активных предметов на ход стороны."""

from dataclasses import dataclass, replace

from mobachess_core.mechanic.storage import MechanicKey


@dataclass(frozen=True)
class ItemTurnLimits:
    enabled: bool = True
    purchase_turn: int = 0
    use_turn: int = 0

    def __post_init__(self) -> None:
        if (
            type(self.enabled) is not bool
            or type(self.purchase_turn) is not int
            or type(self.use_turn) is not int
            or min(self.purchase_turn, self.use_turn) < 0
        ):
            raise ValueError("Invalid item turn limits")

    def can_purchase(self, turn: int) -> bool:
        return not self.enabled or self.purchase_turn != turn

    def can_use(self, turn: int) -> bool:
        return not self.enabled or self.use_turn != turn

    def purchased(self, turn: int) -> "ItemTurnLimits":
        return replace(self, purchase_turn=turn) if self.enabled else self

    def used(self, turn: int) -> "ItemTurnLimits":
        return replace(self, use_turn=turn) if self.enabled else self


ITEM_TURN_LIMITS = MechanicKey("itemTurnLimits", ItemTurnLimits, ItemTurnLimits(enabled=False))
