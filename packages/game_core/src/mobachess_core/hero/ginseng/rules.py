from dataclasses import dataclass


@dataclass(frozen=True)
class GinsengRules:
    displacement_cooldown: int = 3
    ultimate_captures: int = 2

    def __post_init__(self) -> None:
        if not all(0 <= n <= 100 for n in (self.displacement_cooldown, self.ultimate_captures)):
            raise ValueError("Invalid Ginseng rules")
