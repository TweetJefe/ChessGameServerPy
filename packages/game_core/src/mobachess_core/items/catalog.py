"""Shop identifiers and prices in whole gold."""

from dataclasses import dataclass
from types import MappingProxyType

from mobachess_core.economy.rules import EconomyRules


@dataclass(frozen=True)
class Item:
    name: str
    price: int
    targeted: bool = False


_PRICES = EconomyRules()
CATALOG = MappingProxyType(
    {
        "WITHERED_BRANCH": Item("Withered Branch", _PRICES.branch_price, targeted=True),
        "GINSENGS_ROOT": Item("Ginseng's Root", _PRICES.root_price),
        "PIRATES_SIGHT": Item("Pirate's Sight", _PRICES.sight_price, targeted=True),
        "LOST_TELESCOPE": Item("Lost Telescope", _PRICES.telescope_price),
        "KINGS_IMMUNITY": Item("King's Immunity", _PRICES.immunity_price),
        "POCKET_WARRIOR": Item("Pocket Warrior", _PRICES.warrior_price, targeted=True),
    }
)
SLOTS = 3
BRANCH_LIMIT = 3
POCKET_WARRIOR_LIMIT = 3
PIRATES_SIGHT_LIMIT = 3
SIGHT_TURNS = 4
