from dataclasses import dataclass


@dataclass(frozen=True)
class AresRules:
    spear_cooldown: int = 4
    revenge_captures: int = 1
    stun_on_ground_collision: bool = True

    def __post_init__(self) -> None:
        if type(self.stun_on_ground_collision) is not bool:
            raise ValueError("Invalid spear collision rule")
        if self.spear_cooldown < 0 or self.revenge_captures < 0:
            raise ValueError("Negative hero rule")
