from dataclasses import dataclass


@dataclass(frozen=True)
class GinsengRules:
    displacement_cooldown: int = 4
    ultimate_captures: int = 2
    starts_on_cooldown: bool = True

    def __post_init__(self) -> None:
        if type(self.starts_on_cooldown) is not bool or not all(
            0 <= n <= 100 for n in (self.displacement_cooldown, self.ultimate_captures)
        ):
            raise ValueError("Invalid Ginseng rules")
