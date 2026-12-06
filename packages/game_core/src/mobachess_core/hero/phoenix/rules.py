from dataclasses import dataclass


@dataclass(frozen=True)
class PhoenixRules:
    ultimate_captures: int = 1
    egg_turns: int = 2

    def __post_init__(self) -> None:
        if not 0 <= self.ultimate_captures <= 100 or not 1 <= self.egg_turns <= 100:
            raise ValueError("Invalid Phoenix rules")
