from dataclasses import dataclass


@dataclass(frozen=True)
class BountyCrowRules:
    bounty_cooldown: int = 4
    bounty_turns: int = 2
    ultimate_captures: int = 2
    steal_halves: int = 6

    def __post_init__(self) -> None:
        if not 1 <= self.steal_halves <= 6 or any(value < 0 for value in self.__dict__.values()):
            raise ValueError("Negative hero rule")
