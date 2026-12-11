from dataclasses import dataclass


@dataclass(frozen=True)
class ClowngangerRules:
    box_cooldown: int = 3
    box_turns: int = 1
    illusion_turns: int = 2
    ultimate_captures: int = 1
    mobile_boxes: bool = True
    independent_box_moves: bool = True

    def __post_init__(self) -> None:
        if (
            type(self.mobile_boxes) is not bool
            or type(self.independent_box_moves) is not bool
            or self.box_cooldown < 0
            or self.box_turns < 1
            or self.illusion_turns < 1
            or self.ultimate_captures < 0
        ):
            raise ValueError("Invalid Clownganger rules")
