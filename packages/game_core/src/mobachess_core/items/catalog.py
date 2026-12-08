"""Shop identifiers and prices in whole gold."""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class Item:
    name: str
    price: int
    targeted: bool = False


CATALOG = MappingProxyType(
    {
        "WITHERED_BRANCH": Item("Withered Branch", 1, targeted=True),
        "GINSENGS_ROOT": Item("Ginseng's Root", 7),
        "PIRATES_SIGHT": Item("Pirate's Sight", 2, targeted=True),
        "LOST_TELESCOPE": Item("Lost Telescope", 5),
        "KINGS_IMMUNITY": Item("King's Immunity", 9),
        "POCKET_WARRIOR": Item("Pocket Warrior", 3, targeted=True),
    }
)
SLOTS = 3
BRANCH_LIMIT = 3
POCKET_WARRIOR_LIMIT = 3
PIRATES_SIGHT_LIMIT = 3
SIGHT_TURNS = 4
