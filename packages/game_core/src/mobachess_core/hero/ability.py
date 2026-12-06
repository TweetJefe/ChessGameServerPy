"""Immutable ability definitions and requests."""

from dataclasses import dataclass

from mobachess_core.state.models import Position


@dataclass(frozen=True)
class AbilityDefinition:
    id: str
    display_name: str
    selection: str = "SQUARE"
    event_target: bool = True
    allow_potted: bool = False
    allow_invisible: bool = False
    allow_king: bool = True
    allow_illusion: bool = False
    allow_boxed: bool = False

    def validate_shape(self, request: "AbilityRequest") -> str:
        if request.destination is not None and self.selection != "TARGET_AND_DESTINATION":
            return "INVALID_ABILITY_TARGET"
        if self.selection == "NONE":
            return "SUCCESS" if request.target is None else "INVALID_ABILITY_TARGET"
        target = request.target
        if (
            not isinstance(target, Position)
            or not 0 <= target.row < 8
            or not 0 <= target.column < 8
        ):
            return "OUT_OF_BOUNDS"
        return "SUCCESS"


@dataclass(frozen=True)
class AbilityRequest:
    actor_id: int
    ability_id: str
    target: Position | None
    destination: Position | None = None
    borrowed: bool = False


@dataclass(frozen=True)
class AbilityCost:
    cooldown: int | None = None
    ultimate_charge: int = 0
