from dataclasses import dataclass

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Body, GameEvent, Position

CLASSIC = frozenset((Body.PAWN, Body.KNIGHT, Body.BISHOP, Body.ROOK, Body.QUEEN))


@dataclass(frozen=True)
class Form:
    original: Body
    chosen: Body
    until: int

    def __post_init__(self) -> None:
        if (
            self.original is Body.KING
            or self.chosen not in (Body.KNIGHT, Body.BISHOP, Body.ROOK)
            or self.until < 1
        ):
            raise ValueError("Invalid temporary form")


@dataclass(frozen=True)
class Origin:
    source: int
    turn: int
    square: Position

    def __post_init__(self) -> None:
        if (
            self.source < 1
            or self.turn < 1
            or not (0 <= self.square.row < 8 and 0 <= self.square.column < 8)
        ):
            raise ValueError("Invalid Wukong origin")


@dataclass(frozen=True)
class WukongState:
    initial_seed: int = 0
    random_state: int = 0
    forms: tuple[tuple[int, Form], ...] = ()
    clones: tuple[tuple[int, Origin], ...] = ()

    def __post_init__(self) -> None:
        for field in ("forms", "clones"):
            values = tuple((i, value) for i, value in getattr(self, field))
            object.__setattr__(self, field, values)
            if (
                len(values) > 100_000
                or len(dict(values)) != len(values)
                or any(i < 1 for i, _ in values)
            ):
                raise ValueError("Invalid Wukong identities")
        if any(not -(1 << 63) <= v < (1 << 63) for v in (self.initial_seed, self.random_state)):
            raise ValueError("Invalid Wukong random state")


WUKONG = MechanicKey("sunwukong", WukongState, WukongState())


def body_changes(event: GameEvent) -> tuple[tuple[int, Body, Body], ...]:
    if event.actor_id is None:
        return ()
    data = dict(event.effect_attributes)
    if event.effect_type == "sunwukong.shift":
        return ((event.actor_id, Body(data["original"]), Body(data["chosen"])),)
    if event.effect_type == "sunwukong.revert":
        return ((event.actor_id, Body(data["before"]), Body(data["after"])),)
    return ()


def validate(context: HeroActionContext) -> None:
    state = context.mechanics.get(WUKONG)
    for identity, form in state.forms:
        piece = context.pieces.get(identity)
        if piece is None:
            raise ValueError("Temporary form without piece")
    for identity, origin in state.clones:
        piece, source = context.pieces.get(identity), context.pieces.get(origin.source)
        if piece is None or source is None or piece.side is not source.side:
            raise ValueError("Invalid Wukong clone")
