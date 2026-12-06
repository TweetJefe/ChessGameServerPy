from dataclasses import dataclass


@dataclass(frozen=True)
class BountyCrowRules:
    bounty_cooldown: int = 3
    bounty_turns: int = 2
    ultimate_captures: int = 2

    def __post_init__(self) -> None:
        if any(value < 0 for value in self.__dict__.values()):
            raise ValueError("Negative hero rule")
