"""Draft registration metadata from Java HeroDefinitions at baseline 86d2dba."""

from dataclasses import dataclass
from types import MappingProxyType

from mobachess_core.state.models import Body, Position, Side


@dataclass(frozen=True)
class HeroDescriptor:
    id: str
    display_name: str
    supported_bodies: frozenset[Body]
    draft_order: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "supported_bodies", frozenset(self.supported_bodies))
        if (
            not isinstance(self.id, str)
            or not self.id.strip()
            or not isinstance(self.display_name, str)
            or not self.display_name.strip()
            or type(self.draft_order) is not int
            or self.draft_order < 0
        ):
            raise ValueError("Invalid draft descriptor")
        if (
            len(self.supported_bodies) != 1
            or any(not isinstance(body, Body) for body in self.supported_bodies)
            or not self.supported_bodies <= QUOTAS.keys()
        ):
            raise ValueError("Draft hero must have one supported standard body")

    @property
    def role(self) -> Body:
        return next(iter(self.supported_bodies))


QUOTAS = MappingProxyType({Body.PAWN: 2, Body.BISHOP: 1, Body.KNIGHT: 1, Body.ROOK: 1})

BUILTIN_HEROES = tuple(
    HeroDescriptor(hero_id, name, frozenset((body,)), order)
    for order, (hero_id, name, body) in enumerate(
        (
            ("PUDGE", "Ebisu", Body.ROOK),
            ("LUMESHARD", "Lumeshard-Слон", Body.BISHOP),
            ("BOUNTY_CROW", "Bounty Crow-Пешка", Body.PAWN),
            ("BOLOTNIK", "Bolotnik-Конь", Body.KNIGHT),
            ("IZBA", "Изба-Ладья", Body.ROOK),
            ("GINSENG", "Ginseng-Слон", Body.BISHOP),
            ("FAUN", "Faun-Конь", Body.KNIGHT),
            ("ARES", "Ares-Слон", Body.BISHOP),
            ("CLOWNGANGER", "Clownganger-Конь", Body.KNIGHT),
            ("MOLEMINER", "Moleminer-Пешка", Body.PAWN),
            ("ZEUS", "Zeus-Ладья", Body.ROOK),
            ("CHRONOMLIN", "Chronomlin-Пешка", Body.PAWN),
            ("KIKIMORA", "Kikimora-Слон", Body.BISHOP),
            ("SUN_WUKONG", "Sun Wukong-Пешка", Body.PAWN),
            ("STRIX", "Strix-Пешка", Body.PAWN),
            ("PHOENIX", "Phoenix", Body.KNIGHT),
            ("LESHY", "Leshy", Body.PAWN),
            ("SHIVA", "Shiva", Body.ROOK),
        ),
        1,
    )
)


@dataclass(frozen=True)
class DraftCatalog:
    definitions: tuple[HeroDescriptor, ...] = BUILTIN_HEROES

    def __post_init__(self) -> None:
        definitions = tuple(self.definitions)
        if any(not isinstance(d, HeroDescriptor) for d in definitions):
            raise ValueError("Catalog requires validated hero descriptors")
        if len({d.id for d in definitions}) != len(definitions):
            raise ValueError("Duplicate draft hero")
        object.__setattr__(
            self, "definitions", tuple(sorted(definitions, key=lambda d: (d.draft_order, d.id)))
        )

    @property
    def heroes(self) -> tuple[str, ...]:
        return tuple(d.id for d in self.definitions)

    def definition(self, hero_id: str) -> HeroDescriptor:
        return next(d for d in self.definitions if d.id == hero_id)

    def starting_squares(self, hero_id: str, side: Side) -> tuple[Position, ...]:
        if hero_id not in self.heroes or not isinstance(side, Side):
            return ()
        role = self.definition(hero_id).role
        if role is Body.PAWN:
            return tuple(Position(1 if side is Side.WHITE else 6, c) for c in range(8))
        columns = {Body.ROOK: (0, 7), Body.KNIGHT: (1, 6), Body.BISHOP: (2, 5)}[role]
        return tuple(Position(0 if side is Side.WHITE else 7, c) for c in columns)
