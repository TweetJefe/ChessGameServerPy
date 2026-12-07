from dataclasses import dataclass


@dataclass(frozen=True)
class LeshyRules:
    vine_length: int = 3
    vine_turns: int = 2
    vine_cooldown: int = 4
    tree_turns: int = 2
    ultimate_captures: int = 2

    def __post_init__(self) -> None:
        if not (
            1 <= self.vine_length <= 7
            and 1 <= self.vine_turns <= 100
            and 0 <= self.vine_cooldown <= 100
            and 1 <= self.tree_turns <= 100
            and 0 <= self.ultimate_captures <= 100
        ):
            raise ValueError("Invalid Leshy rules")
