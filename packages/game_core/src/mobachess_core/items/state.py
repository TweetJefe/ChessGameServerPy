"""Immutable item inventories and timed effects belonging to a single match."""

from collections.abc import Iterable
from dataclasses import dataclass, replace

from mobachess_core.items.catalog import (
    BRANCH_LIMIT,
    CATALOG,
    PIRATES_SIGHT_LIMIT,
    POCKET_WARRIOR_LIMIT,
    SLOTS,
)
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import REMOVED, Piece, Position, Side


def distance(first: Position, second: Position) -> int:
    return max(abs(first.row - second.row), abs(first.column - second.column))


@dataclass(frozen=True)
class EquippedItem:
    piece_id: int
    slot: int
    item_id: str

    def __post_init__(self) -> None:
        if self.piece_id < 1 or not 0 <= self.slot < SLOTS or self.item_id not in CATALOG:
            raise ValueError("Invalid inventory slot")


@dataclass(frozen=True)
class BoardItem:
    owner: Side
    position: Position
    expires_on_turn: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.owner, Side)
            or self.expires_on_turn < 1
            or not (0 <= self.position.row < 8 and 0 <= self.position.column < 8)
        ):
            raise ValueError("Invalid board item")


@dataclass(frozen=True)
class ItemState:
    inventory: tuple[EquippedItem, ...] = ()
    branches: tuple[BoardItem, ...] = ()
    sights: tuple[BoardItem, ...] = ()
    roots: frozenset[int] = frozenset()
    immunities: tuple[tuple[int, int], ...] = ()
    white_branches_bought: int = 0
    black_branches_bought: int = 0
    mud_survivors: tuple[tuple[int, Position], ...] = ()
    white_warriors_bought: int = 0
    black_warriors_bought: int = 0
    resting_pawns: tuple[tuple[int, int], ...] = ()
    white_sights_bought: int = 0
    black_sights_bought: int = 0

    def __post_init__(self) -> None:
        if (
            len({(i.piece_id, i.slot) for i in self.inventory}) != len(self.inventory)
            or len({b.position for b in self.branches}) != len(self.branches)
            or len({(s.owner, s.position) for s in self.sights}) != len(self.sights)
            or len(dict(self.mud_survivors)) != len(self.mud_survivors)
            or any(
                i < 1 or not (0 <= square.row < 8 and 0 <= square.column < 8)
                for i, square in self.mud_survivors
            )
            or any(
                not 0 <= n <= POCKET_WARRIOR_LIMIT
                for n in (self.white_warriors_bought, self.black_warriors_bought)
            )
            or any(
                not 0 <= n <= PIRATES_SIGHT_LIMIT
                for n in (self.white_sights_bought, self.black_sights_bought)
            )
            or len(dict(self.resting_pawns)) != len(self.resting_pawns)
            or any(i < 1 or end < 1 for i, end in self.resting_pawns)
            or any(i < 1 for i in self.roots)
            or any(i < 1 or end < 1 for i, end in self.immunities)
            or len(dict(self.immunities)) != len(self.immunities)
            or any(
                not 0 <= n <= BRANCH_LIMIT
                for n in (self.white_branches_bought, self.black_branches_bought)
            )
        ):
            raise ValueError("Invalid item state")

    def validate_position(self, pieces: Iterable[Piece], turn: int) -> None:
        living = {p.id: p for p in pieces if p.status not in REMOVED}
        owned = (
            {i.piece_id for i in self.inventory}
            | self.roots
            | dict(self.immunities).keys()
            | dict(self.resting_pawns).keys()
        )
        if (
            not owned <= living.keys()
            or any(
                i not in living or living[i].position != square for i, square in self.mud_survivors
            )
            or any(b.expires_on_turn <= turn for b in (*self.branches, *self.sights))
            or any(end <= turn for _, end in (*self.immunities, *self.resting_pawns))
            or any(
                p.position in self.obstacles() for p in living.values() if p.position is not None
            )
        ):
            raise ValueError("Invalid item state for this board or turn")

    def get_slot(self, piece_id: int, slot: int) -> EquippedItem | None:
        return next((i for i in self.inventory if (i.piece_id, i.slot) == (piece_id, slot)), None)

    def remaining_branches(self, side: Side) -> int:
        used = self.white_branches_bought if side is Side.WHITE else self.black_branches_bought
        return BRANCH_LIMIT - used

    def remaining_warriors(self, side: Side) -> int:
        used = self.white_warriors_bought if side is Side.WHITE else self.black_warriors_bought
        return POCKET_WARRIOR_LIMIT - used

    def remaining_sights(self, side: Side) -> int:
        used = self.white_sights_bought if side is Side.WHITE else self.black_sights_bought
        return PIRATES_SIGHT_LIMIT - used

    def movement_restrictions(self, piece_id: int, turn: int) -> frozenset[str]:
        return (
            frozenset({"ORDINARY_MOVE"})
            if any(i == piece_id and turn < end for i, end in self.resting_pawns)
            else frozenset()
        )

    def equip(self, item: EquippedItem, side: Side) -> "ItemState":
        branch = item.item_id == "WITHERED_BRANCH"
        warrior = item.item_id == "POCKET_WARRIOR"
        sight = item.item_id == "PIRATES_SIGHT"
        return replace(
            self,
            inventory=self.inventory + (item,),
            white_sights_bought=self.white_sights_bought + int(sight and side is Side.WHITE),
            black_sights_bought=self.black_sights_bought + int(sight and side is Side.BLACK),
            white_warriors_bought=self.white_warriors_bought + int(warrior and side is Side.WHITE),
            black_warriors_bought=self.black_warriors_bought + int(warrior and side is Side.BLACK),
            white_branches_bought=self.white_branches_bought + int(branch and side is Side.WHITE),
            black_branches_bought=self.black_branches_bought + int(branch and side is Side.BLACK),
        )

    def consume(self, item: EquippedItem) -> "ItemState":
        return replace(self, inventory=tuple(i for i in self.inventory if i != item))

    def has_root(self, piece_id: int) -> bool:
        return piece_id in self.roots

    def spend_root(self, piece_id: int) -> "ItemState":
        return replace(self, roots=self.roots - {piece_id})

    def has_telescope(self, piece_id: int) -> bool:
        return any(i.piece_id == piece_id and i.item_id == "LOST_TELESCOPE" for i in self.inventory)

    def immune(self, piece_id: int) -> bool:
        return any(i == piece_id for i, _ in self.immunities)

    def mark_mud_survivor(self, piece_id: int, square: Position) -> "ItemState":
        return replace(
            self,
            mud_survivors=tuple(v for v in self.mud_survivors if v[0] != piece_id)
            + ((piece_id, square),),
        )

    def is_mud_survivor(self, piece_id: int, square: Position) -> bool:
        return (piece_id, square) in self.mud_survivors

    def obstacles(self) -> frozenset[Position]:
        return frozenset(b.position for b in self.branches)

    def reveals(self, side: Side, square: Position) -> bool:
        return any(s.owner is side and distance(s.position, square) <= 3 for s in self.sights)

    def remove_sight(self, side: Side, square: Position) -> "ItemState":
        """Remove the specified owner's sight, including when both sides placed one there."""
        return replace(
            self, sights=tuple(s for s in self.sights if (s.owner, s.position) != (side, square))
        )

    def expire(self, turn: int) -> "ItemState":
        return replace(
            self,
            branches=tuple(b for b in self.branches if b.expires_on_turn > turn),
            sights=tuple(s for s in self.sights if s.expires_on_turn > turn),
            immunities=tuple(v for v in self.immunities if v[1] > turn),
            resting_pawns=tuple(v for v in self.resting_pawns if v[1] > turn),
        )

    def retain_holders(self, living: set[int]) -> "ItemState":
        return replace(
            self,
            inventory=tuple(i for i in self.inventory if i.piece_id in living),
            roots=self.roots & living,
            resting_pawns=tuple(v for v in self.resting_pawns if v[0] in living),
            mud_survivors=tuple(v for v in self.mud_survivors if v[0] in living),
            immunities=tuple(v for v in self.immunities if v[0] in living),
        )


ITEMS = MechanicKey("items", ItemState, ItemState())
