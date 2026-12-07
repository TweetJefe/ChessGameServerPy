from dataclasses import dataclass


@dataclass(frozen=True)
class PhoenixRules:
    ultimate_captures: int = 1
    egg_turns: int = 2
    return_cooldown: int = 4

    def __post_init__(self) -> None:
        if not (
            0 <= self.ultimate_captures <= 100
            and 1 <= self.egg_turns <= 100
            and 0 <= self.return_cooldown <= 100
        ):
            raise ValueError("Invalid Phoenix rules")
