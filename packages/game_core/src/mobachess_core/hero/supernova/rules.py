from dataclasses import dataclass


@dataclass(frozen=True)
class SupernovaRules:
    pull_cooldown: int = 2
    ultimate_captures: int = 1
    cast_radius: int = 2
    effect_radius: int = 3
    shuffle_radius: int = 2

    def __post_init__(self) -> None:
        if (
            not 0 <= self.pull_cooldown <= 100
            or not 0 <= self.ultimate_captures <= 100
            or any(
                not 1 <= r <= 100
                for r in (self.cast_radius, self.effect_radius, self.shuffle_radius)
            )
        ):
            raise ValueError("Invalid Supernova rules")
