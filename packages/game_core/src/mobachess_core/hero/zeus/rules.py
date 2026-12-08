from dataclasses import dataclass


@dataclass(frozen=True)
class ZeusRules:
    lightning_cooldown: int = 4
    charge_turns: int = 2
    ultimate_captures: int = 2
    permanent_charges: bool = True

    def __post_init__(self) -> None:
        if (
            self.lightning_cooldown < 0
            or self.charge_turns < 1
            or self.ultimate_captures < 0
            or type(self.permanent_charges) is not bool
        ):
            raise ValueError("Invalid Zeus rules")
