from dataclasses import dataclass


@dataclass(frozen=True)
class ZeusRules:
    lightning_cooldown: int = 1
    charge_turns: int = 2
    ultimate_captures: int = 2

    def __post_init__(self) -> None:
        if self.lightning_cooldown < 0 or self.charge_turns < 1 or self.ultimate_captures < 0:
            raise ValueError("Invalid Zeus rules")
