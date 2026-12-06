from dataclasses import dataclass


@dataclass(frozen=True)
class IzbaRules:
    ultimate_captures: int = 2
    lifetime_turns: int = 3

    def __post_init__(self) -> None:
        if not 0 <= self.ultimate_captures <= 100 or not 1 <= self.lifetime_turns <= 100:
            raise ValueError("Invalid Izba rules")
