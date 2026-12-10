"""Immutable observations of the mixed draft; action elapsed values are nanoseconds."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from mobachess_core.draft.catalog import DraftCatalog
from mobachess_core.state.models import Position, Side

LEGACY_DRAFT_RULES = "match-draft-v1"
CURRENT_DRAFT_RULES = "match-draft-v2"


class Phase(StrEnum):
    SELECTION = "SELECTION"
    PREPARATION = "PREPARATION"
    COMPLETE = "COMPLETE"


class Kind(StrEnum):
    BAN = "BAN"
    PICK = "PICK"


@dataclass(frozen=True)
class Step:
    side: Side
    kind: Kind


@dataclass(frozen=True)
class Action:
    index: int
    side: Side
    kind: Kind
    hero: str
    automatic: bool
    elapsed_ns: int


@dataclass(frozen=True)
class CompletedDraft:
    bans: tuple[str, ...]
    rosters: Mapping[Side, tuple[str, ...]]
    assignments: Mapping[Position, str]
    catalog: DraftCatalog

    def __post_init__(self) -> None:
        object.__setattr__(self, "bans", tuple(self.bans))
        object.__setattr__(
            self, "rosters", MappingProxyType({s: tuple(v) for s, v in self.rosters.items()})
        )
        object.__setattr__(self, "assignments", MappingProxyType(dict(self.assignments)))


@dataclass(frozen=True)
class DraftSnapshot:
    phase: Phase
    step: int
    expected: Step | None
    bans: tuple[str, ...]
    rosters: Mapping[Side, tuple[str, ...]]
    reserve_ns: Mapping[Side, int]
    action_ns: int
    preparation_ns: int
    assignments: Mapping[Position, str]
    actions: tuple[Action, ...]
    catalog: DraftCatalog
    rules_version: str = CURRENT_DRAFT_RULES

    def __post_init__(self) -> None:
        object.__setattr__(self, "bans", tuple(self.bans))
        object.__setattr__(self, "actions", tuple(self.actions))
        object.__setattr__(
            self, "rosters", MappingProxyType({s: tuple(v) for s, v in self.rosters.items()})
        )
        object.__setattr__(self, "reserve_ns", MappingProxyType(dict(self.reserve_ns)))
        object.__setattr__(self, "assignments", MappingProxyType(dict(self.assignments)))
