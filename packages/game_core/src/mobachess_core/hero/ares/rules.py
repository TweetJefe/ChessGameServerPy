from dataclasses import dataclass


@dataclass(frozen=True)
class AresRules:
    spear_cooldown: int = 3
    revenge_captures: int = 1

    def __post_init__(self) -> None:
        if any(value < 0 for value in self.__dict__.values()):
            raise ValueError("Negative hero rule")
