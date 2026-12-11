from dataclasses import dataclass


@dataclass(frozen=True)
class BolotnikRules:
    mud_cooldown: int = 5
    mud_turns: int = 2
    ultimate_captures: int = 3
    random_ambush: bool = True
    ultimate_radius: int = 1

    def __post_init__(self) -> None:
        if not (
            type(self.random_ambush) is bool
            and type(self.ultimate_radius) is int
            and 1 <= self.ultimate_radius <= 7
            and 0 <= self.mud_cooldown <= 100
            and 1 <= self.mud_turns <= 100
            and 0 <= self.ultimate_captures <= 100
        ):
            raise ValueError("Invalid Bolotnik rules")
