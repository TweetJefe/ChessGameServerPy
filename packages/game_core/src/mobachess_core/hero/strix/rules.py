from dataclasses import dataclass


@dataclass(frozen=True)
class StrixRules:
    rewind_cooldown: int = 4
    ultimate_captures: int = 3

    def __post_init__(self) -> None:
        if not all(0 <= n <= 100 for n in (self.rewind_cooldown, self.ultimate_captures)):
            raise ValueError("Invalid Strix rules")
