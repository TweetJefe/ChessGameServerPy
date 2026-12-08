from dataclasses import dataclass


@dataclass(frozen=True)
class ShivaRules:
    cast_radius: int = 2
    reveal_radius: int = 3
    lotus_turns: int = 2
    lotus_cooldown: int = 5
    ultimate_captures: int = 2
    dispel: bool = True

    def __post_init__(self) -> None:
        if not (
            type(self.dispel) is bool
            and 1 <= self.cast_radius <= 7
            and 1 <= self.reveal_radius <= 7
            and 1 <= self.lotus_turns <= 100
            and 0 <= self.lotus_cooldown <= 100
            and 0 <= self.ultimate_captures <= 100
        ):
            raise ValueError("Invalid Shiva rules")
