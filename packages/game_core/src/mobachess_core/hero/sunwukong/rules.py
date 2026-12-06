from dataclasses import dataclass


@dataclass(frozen=True)
class SunWukongRules:
    shapeshift_cooldown: int = 4
    shapeshift_turns: int = 1
    ultimate_captures: int = 1

    def __post_init__(self) -> None:
        if not (
            0 <= self.shapeshift_cooldown <= 100
            and 1 <= self.shapeshift_turns <= 100
            and 0 <= self.ultimate_captures <= 100
        ):
            raise ValueError("Invalid Sun Wukong rules")
