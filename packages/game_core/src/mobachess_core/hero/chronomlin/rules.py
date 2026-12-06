from dataclasses import dataclass


@dataclass(frozen=True)
class ChronomlinRules:
    grapple_cooldown: int = 3
    ultimate_captures: int = 1

    def __post_init__(self) -> None:
        if self.grapple_cooldown < 0 or self.ultimate_captures < 0:
            raise ValueError("Invalid Chronomlin rules")
