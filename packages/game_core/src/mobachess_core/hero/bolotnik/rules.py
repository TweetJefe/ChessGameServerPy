from dataclasses import dataclass


@dataclass(frozen=True)
class BolotnikRules:
    mud_cooldown: int = 4
    mud_turns: int = 2
    ultimate_captures: int = 2

    def __post_init__(self) -> None:
        if not (
            0 <= self.mud_cooldown <= 100
            and 1 <= self.mud_turns <= 100
            and 0 <= self.ultimate_captures <= 100
        ):
            raise ValueError("Invalid Bolotnik rules")
