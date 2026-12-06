from dataclasses import dataclass

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Body, GameEvent, Piece


@dataclass(frozen=True)
class Incubation:
    hero: str
    body: Body
    until: int

    def __post_init__(self) -> None:
        if (
            self.hero not in ("PHOENIX", "GINSENG")
            or self.body not in (Body.KNIGHT, Body.BISHOP, Body.ROOK)
            or self.until < 1
        ):
            raise ValueError("Invalid incubation")


@dataclass(frozen=True)
class PhoenixState:
    eggs: tuple[tuple[int, Incubation], ...] = ()
    origins: tuple[tuple[int, str], ...] = ()
    shells: tuple[tuple[int, Incubation], ...] = ()

    def __post_init__(self) -> None:
        for field in ("eggs", "origins", "shells"):
            values = tuple((i, value) for i, value in getattr(self, field))
            object.__setattr__(self, field, values)
            if len(dict(values)) != len(values) or any(i < 1 for i, _ in values):
                raise ValueError("Invalid Phoenix identities")


PHOENIX = MechanicKey("phoenix", PhoenixState, PhoenixState())


def attributes(record: Incubation) -> tuple[tuple[str, str], ...]:
    return (("hero", record.hero), ("body", record.body.value), ("until", str(record.until)))


def body_changes(event: GameEvent) -> tuple[tuple[int, Body, Body], ...]:
    if event.actor_id is None:
        return ()
    if event.effect_type == "phoenix.egg":
        return ((event.actor_id, Body(dict(event.effect_attributes)["body"]), Body.EGG),)
    if event.effect_type == "phoenix.hatch":
        return ((event.actor_id, Body.EGG, Body.ARCHBISHOP),)
    return ()


def origin_hero(context: HeroActionContext, piece: Piece) -> str | None:
    state = context.mechanics.get(PHOENIX)
    origin = dict(state.origins).get(piece.id)
    shell = dict(state.shells).get(piece.id)
    return (
        origin
        if piece.hero_id == "SUPERNOVA"
        and shell is not None
        and shell.hero == origin
        and shell.until <= context.turn_number
        else None
    )


def validate(context: HeroActionContext) -> None:
    state = context.mechanics.get(PHOENIX)
    eggs, shells = dict(state.eggs), dict(state.shells)
    for identity, record in state.eggs:
        piece = context.pieces.get(identity)
        if (
            piece is None
            or piece.body is not Body.EGG
            or piece.hero_id != record.hero
            or shells.get(identity) != record
        ):
            raise ValueError("Incubation differs from piece")
    for identity, hero in state.origins:
        piece = context.pieces.get(identity)
        if (
            piece is None
            or piece.hero_id != "SUPERNOVA"
            or hero not in ("PHOENIX", "GINSENG")
            or identity not in shells
        ):
            raise ValueError("Supernova without hatching")
    if any(
        p.body is Body.EGG and p.id not in eggs and p.position is not None
        for p in context.pieces.values()
    ):
        raise ValueError("Egg without incubation")
