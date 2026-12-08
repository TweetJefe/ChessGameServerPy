"""Prepared piece updates and explicit capture reactions."""

from collections.abc import Callable
from dataclasses import dataclass

from mobachess_core.hero.ability import AbilityCost
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import GameEvent, Piece, Position


@dataclass(frozen=True)
class CaptureEffect:
    victim_id: int
    killer_id: int
    square: Position
    cause: str | None = None
    event_kind: str = "COUNTER_CAPTURE"
    from_position: Position | None = None
    effect_attributes: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "effect_attributes", tuple(self.effect_attributes))


@dataclass(frozen=True)
class HeroEffect:
    code: str = "SUCCESS"
    updates: tuple[Piece, ...] = ()
    cost: AbilityCost = AbilityCost()
    capture_cause: str | None = None
    captures: tuple[CaptureEffect, ...] = ()
    mechanics: MechanicStates | None = None
    events: tuple[GameEvent, ...] = ()
    entries: tuple[int, ...] = ()
    post_entry: tuple[int, Position] | None = None
    simultaneous: bool = False
    follow_up: tuple[int, Position] | None = None
    intercept_capture: bool = False
    ability_event_target: tuple[int | None, Position | None] | None = None
    ordered_steps: tuple[Callable[[HeroActionContext], "HeroEffect"], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "updates", tuple(self.updates))
        object.__setattr__(self, "captures", tuple(self.captures))
        object.__setattr__(self, "events", tuple(self.events))
        object.__setattr__(self, "entries", tuple(self.entries))
        object.__setattr__(self, "ordered_steps", tuple(self.ordered_steps))


CaptureReaction = Callable[[HeroActionContext, Piece, int, Position], HeroEffect]
