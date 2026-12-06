from dataclasses import dataclass


@dataclass(frozen=True)
class MoleminerRules:
    mine_cooldown: int = 3
    ultimate_captures: int = 2

    def __post_init__(self) -> None:
        if self.mine_cooldown < 0 or self.ultimate_captures < 0:
            raise ValueError("Invalid Moleminer rules")
