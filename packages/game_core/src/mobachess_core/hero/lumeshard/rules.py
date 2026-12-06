from dataclasses import dataclass


@dataclass(frozen=True)
class LumeshardRules:
    laser_cooldown: int = 3
    blindness_turns: int = 1
    ultimate_captures: int = 2

    def __post_init__(self) -> None:
        if any(value < 0 for value in self.__dict__.values()):
            raise ValueError("Negative hero rule")
