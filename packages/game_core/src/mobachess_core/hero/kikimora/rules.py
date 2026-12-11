from dataclasses import dataclass


@dataclass(frozen=True)
class KikimoraRules:
    yarn_cooldown: int = 4
    ultimate_captures: int = 2
    adjacent_yarn: bool = True

    def __post_init__(self) -> None:
        if (
            type(self.adjacent_yarn) is not bool
            or not 0 <= self.yarn_cooldown <= 100
            or not 0 <= self.ultimate_captures <= 100
        ):
            raise ValueError("Invalid Kikimora rules")
