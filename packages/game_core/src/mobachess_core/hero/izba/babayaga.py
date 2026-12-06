from dataclasses import dataclass

from mobachess_core.hero.base import ResourceHero
from mobachess_core.state.models import Body, Piece


@dataclass(frozen=True, init=False)
class BabaYagaHero(ResourceHero):
    def __init__(self) -> None:
        super().__init__(
            "BABA_YAGA",
            Body.PAWN,
            "",
            0,
            0,
            current_bodies=frozenset((Body.PAWN, Body.QUEEN, Body.ROOK, Body.BISHOP, Body.KNIGHT)),
        )

    def availability(self, actor: Piece, ability_id: str) -> str:
        return "NO_ABILITY" if ability_id else "INVALID_ABILITY"
