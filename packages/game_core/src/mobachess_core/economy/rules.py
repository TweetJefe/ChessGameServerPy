"""Сохраняемый профиль наград и цен; суммы наград заданы в половинках золота."""

from dataclasses import dataclass, fields

from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Body, Piece


@dataclass(frozen=True)
class EconomyRules:
    pawn_halves: int = 1
    hero_pawn_halves: int = 2
    knight_halves: int = 3
    bishop_halves: int = 3
    rook_halves: int = 5
    queen_halves: int = 6
    egg_halves: int = 6
    archbishop_halves: int = 6
    ward_halves: int = 1
    branch_price: int = 2
    root_price: int = 7
    sight_price: int = 3
    telescope_price: int = 5
    immunity_price: int = 9
    warrior_price: int = 5
    hero_shop_only: bool = True

    def __post_init__(self) -> None:
        if type(self.hero_shop_only) is not bool:
            raise ValueError("Invalid shop access rules")
        for field in fields(self):
            if field.name == "hero_shop_only":
                continue
            value = getattr(self, field.name)
            price = field.name.endswith("_price")
            if type(value) is not int or not (int(price) <= value <= (1000 if price else 2000)):
                raise ValueError("Invalid economy rules")

    def can_buy_items(self, piece: Piece) -> bool:
        return (
            not self.hero_shop_only
            or piece.body is Body.KING
            or piece.hero_id not in (None, "ILLUSION")
        )

    def capture_halves(self, victim: Piece) -> int:
        if victim.body is Body.PAWN:
            return self.hero_pawn_halves if victim.hero_id else self.pawn_halves
        return {
            Body.KNIGHT: self.knight_halves,
            Body.BISHOP: self.bishop_halves,
            Body.ROOK: self.rook_halves,
            Body.QUEEN: self.queen_halves,
            Body.EGG: self.egg_halves,
            Body.ARCHBISHOP: self.archbishop_halves,
            Body.WARD: self.ward_halves,
        }[victim.body]

    def item_price(self, item_id: str) -> int:
        return {
            "WITHERED_BRANCH": self.branch_price,
            "GINSENGS_ROOT": self.root_price,
            "PIRATES_SIGHT": self.sight_price,
            "LOST_TELESCOPE": self.telescope_price,
            "KINGS_IMMUNITY": self.immunity_price,
            "POCKET_WARRIOR": self.warrior_price,
        }[item_id]


# Отсутствие профиля в старом архиве сохраняет прежнюю экономику.
LEGACY_ECONOMY = EconomyRules(
    pawn_halves=2,
    hero_pawn_halves=4,
    knight_halves=6,
    bishop_halves=6,
    rook_halves=10,
    queen_halves=12,
    ward_halves=2,
    branch_price=1,
    sight_price=2,
    warrior_price=3,
    hero_shop_only=False,
)
ECONOMY_RULES = MechanicKey("economyRules", EconomyRules, LEGACY_ECONOMY)
