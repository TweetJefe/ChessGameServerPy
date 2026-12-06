from dataclasses import dataclass


@dataclass(frozen=True)
class KikimoraRules:
    yarn_cooldown: int = 3
    ultimate_captures: int = 2

    def __post_init__(self) -> None:
        if not 0 <= self.yarn_cooldown <= 100 or not 0 <= self.ultimate_captures <= 100:
            raise ValueError("Invalid Kikimora rules")
