from pydantic import Field

from ..connection.protocol import Square, StrictModel


class DraftHero(StrictModel):
    hero_id: str = Field(min_length=1, max_length=64)


class PlaceHero(DraftHero):
    square: Square
