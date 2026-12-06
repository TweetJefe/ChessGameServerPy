"""New identities and corpse provenance, never rewriting deceased pieces."""

from dataclasses import dataclass

from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Body, Piece, PieceStatus, Position


@dataclass(frozen=True)
class Evolution:
    hero_id: str
    body: Body
    own_turns: int


@dataclass(frozen=True)
class RevivalPlan:
    body: Body
    starting_color: int | None
    cooldown: int = 0
    evolution: Evolution | None = None


@dataclass(frozen=True)
class PieceBirth:
    id: int
    caster: int
    corpse: int | None
    turn: int
    hero_id: str | None
    body: Body
    starting_color: int | None
    cooldown: int
    square: Position
    ability_id: str
    evolution: Evolution | None = None


@dataclass(frozen=True)
class CreationState:
    births: tuple[PieceBirth, ...] = ()
    dismissed: frozenset[int] = frozenset()
    evolved: frozenset[int] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(self, "births", tuple(self.births))
        object.__setattr__(self, "dismissed", frozenset(self.dismissed))
        object.__setattr__(self, "evolved", frozenset(self.evolved))
        if len({b.id for b in self.births}) != len(self.births):
            raise ValueError("Duplicate creation identity")
        corpses = tuple(b.corpse for b in self.births if b.corpse is not None)
        if len(set(corpses)) != len(corpses):
            raise ValueError("Corpse reused")

    @property
    def used_corpses(self) -> frozenset[int]:
        return frozenset(b.corpse for b in self.births if b.corpse is not None)


CREATION = MechanicKey("creation", CreationState, CreationState())


def eligible_corpse(piece: Piece, resurrectable: bool = True) -> bool:
    return (
        piece.status in (PieceStatus.CAPTURED, PieceStatus.DESTROYED)
        and resurrectable
        and piece.body not in (Body.KING, Body.WARD)
    )


def birth_attributes(b: PieceBirth) -> tuple[tuple[str, str], ...]:
    return (
        ("id", str(b.id)),
        ("caster", str(b.caster)),
        ("corpse", "" if b.corpse is None else str(b.corpse)),
        ("turn", str(b.turn)),
        ("hero", b.hero_id or "NONE"),
        ("body", b.body.value),
        (
            "startingColor",
            "" if b.starting_color is None else ("DARK" if b.starting_color == 0 else "LIGHT"),
        ),
        ("cooldown", str(b.cooldown)),
        ("row", str(b.square.row)),
        ("column", str(b.square.column)),
        ("ability", b.ability_id),
        ("nextHero", b.evolution.hero_id if b.evolution else ""),
        ("nextBody", b.evolution.body.value if b.evolution else ""),
        ("ownTurns", str(b.evolution.own_turns) if b.evolution else ""),
    )
