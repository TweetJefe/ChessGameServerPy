from collections.abc import Mapping
from dataclasses import dataclass, replace

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import REMOVED, Piece, Position


@dataclass(frozen=True)
class Illusion:
    id: int
    source_id: int
    born_at: Position
    born_turn: int
    expires_after_turn: int
    extended: bool = False

    def __post_init__(self) -> None:
        if (
            self.id <= self.source_id
            or self.source_id < 1
            or self.born_turn < 1
            or self.expires_after_turn <= self.born_turn
        ):
            raise ValueError("Invalid illusion origin")


@dataclass(frozen=True)
class ClownState:
    illusions: tuple[Illusion, ...] = ()
    movement_turn: int = 0
    movement_group: int | None = None
    moved: frozenset[int] = frozenset()
    box_moves: tuple[tuple[int, int], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "illusions", tuple(self.illusions))
        object.__setattr__(self, "moved", frozenset(self.moved))
        object.__setattr__(self, "box_moves", tuple((i, t) for i, t in self.box_moves))
        if len(dict(self.box_moves)) != len(self.box_moves) or any(
            i < 1 or t < 1 for i, t in self.box_moves
        ):
            raise ValueError("Invalid box movement record")
        if len({i.id for i in self.illusions}) != len(self.illusions) or self.movement_turn < 0:
            raise ValueError("Invalid clown state")

    def block_box(self, identity: int, turn: int) -> "ClownState":
        blocked = dict(self.box_moves)
        blocked[identity] = turn
        return replace(self, box_moves=tuple(sorted(blocked.items())))

    def group(self, identity: int) -> int:
        return next((i.source_id for i in self.illusions if i.id == identity), identity)

    def can_move(self, identity: int, turn: int, used: bool, pieces: Mapping[int, Piece]) -> bool:
        if not used:
            return True
        if (
            self.movement_turn != turn
            or self.movement_group is None
            or len(self.moved) >= 2
            or identity in self.moved
            or self.group(identity) != self.movement_group
        ):
            return False
        if self.group(identity) not in self.moved and identity != self.group(identity):
            return False
        return any(
            i.source_id == self.movement_group
            and i.id in pieces
            and pieces[i.id].status not in REMOVED
            and identity in (i.id, i.source_id)
            for i in self.illusions
        )

    def move(self, identity: int, turn: int) -> "ClownState":
        return replace(
            self,
            movement_turn=turn,
            movement_group=self.movement_group
            if self.movement_turn == turn
            else self.group(identity),
            moved=(self.moved if self.movement_turn == turn else frozenset()) | {identity},
        )

    def hit(self, identity: int) -> "ClownState":
        return replace(
            self,
            illusions=tuple(
                replace(i, expires_after_turn=i.expires_after_turn + 2, extended=True)
                if i.id == identity and not i.extended
                else i
                for i in self.illusions
            ),
        )


CLOWN = MechanicKey("clown", ClownState, ClownState())


def validate(context: HeroActionContext) -> None:
    state = context.mechanics.get(CLOWN)
    if any(i not in context.pieces or t != context.turn_number for i, t in state.box_moves):
        raise ValueError("Invalid box movement turn or identity")
    identities = {i.id for i in state.illusions}
    for origin in state.illusions:
        piece, source = context.pieces.get(origin.id), context.pieces.get(origin.source_id)
        if (
            piece is None
            or source is None
            or piece.hero_id != "ILLUSION"
            or piece.side is not source.side
        ):
            raise ValueError("Invalid illusion identity")
    if any((p.hero_id == "ILLUSION") != (p.id in identities) for p in context.pieces.values()):
        raise ValueError("Illusion without origin")
