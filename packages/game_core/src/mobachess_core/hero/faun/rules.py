from dataclasses import dataclass


@dataclass(frozen=True)
class FaunRules:
    cloud_cooldown: int = 3
    cloud_turns: int = 2
    invisibility_turns: int = 2
    ultimate_captures: int = 2

    def __post_init__(self) -> None:
        if not (
            0 <= self.cloud_cooldown <= 100
            and 1 <= self.cloud_turns <= 100
            and 1 <= self.invisibility_turns <= 100
            and 0 <= self.ultimate_captures <= 100
        ):
            raise ValueError("Invalid Faun rules")
