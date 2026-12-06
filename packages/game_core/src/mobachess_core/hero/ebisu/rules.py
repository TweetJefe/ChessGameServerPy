"""Неизменяемые параметры баланса Ebisu."""

from dataclasses import dataclass


@dataclass(frozen=True)
class EbisuRules:
    hook_cooldown: int = 2
    ultimate_captures: int = 2
    hook_diagonals: bool = True
    swallow_diagonals: bool = True
    luck_ultimate: bool = False

    def __post_init__(self) -> None:
        if (
            self.hook_cooldown < 0
            or self.ultimate_captures < 0
            or type(self.luck_ultimate) is not bool
        ):
            raise ValueError("Negative ability parameter")
