from typing import Literal

from pydantic import Field

from ..connection.protocol import Square, StrictModel


class PieceQuery(StrictModel):
    piece_id: int = Field(gt=0, lt=1 << 63)


class AbilityQuery(PieceQuery):
    ability_id: str = Field(min_length=1, max_length=64)
    borrowed: bool = False
    target: Square | None = None


class CastAbility(AbilityQuery):
    destination: Square | None = None


class MovePiece(PieceQuery):
    destination: Square
    promotion: Literal["QUEEN", "ROOK", "BISHOP", "KNIGHT"] | None = None


class BuyItem(PieceQuery):
    item_id: str = Field(min_length=1, max_length=64)


class ItemQuery(PieceQuery):
    slot: int = Field(ge=0, le=2)


class UseItem(ItemQuery):
    target: Square | None = None


class DestroySight(PieceQuery):
    target: Square
