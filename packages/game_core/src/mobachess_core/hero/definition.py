"""Неизменяемое описание зарегистрированного героя."""

from collections.abc import Callable
from dataclasses import dataclass

from mobachess_core.creation.state import RevivalPlan
from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import CaptureReaction, HeroEffect
from mobachess_core.hero.hero import Hero
from mobachess_core.hero.lifecycle import LifecycleDependency, LifecycleHook
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, GameEvent, Piece, Position, Side


@dataclass(frozen=True)
class HeroDefinition:
    id: str
    display_name: str
    supported_bodies: frozenset[Body]
    abilities: tuple[AbilityDefinition, ...]
    behavior: Hero
    capture_reactions: tuple[CaptureReaction, ...] = ()
    deferred_capture_reactions: tuple[CaptureReaction, ...] = ()
    lifecycle_hooks: tuple[LifecycleHook, ...] = ()
    context_validators: tuple[Callable[[HeroActionContext], None], ...] = ()

    mechanic_initializers: tuple[Callable[[MechanicStates], MechanicStates], ...] = ()

    action_hooks: tuple[Callable[[HeroActionContext, Piece, str | None], HeroEffect], ...] = ()
    entry_hooks: tuple[
        Callable[[HeroActionContext, HeroActionContext, tuple[int, ...]], HeroEffect],
        ...,
    ] = ()
    move_guards: tuple[Callable[[HeroActionContext, Piece, Position], str], ...] = ()
    ability_guards: tuple[Callable[[HeroActionContext, Piece, str], str], ...] = ()
    visibility_hooks: tuple[Callable[[HeroActionContext, Piece, Side], bool], ...] = ()
    obstacle_hooks: tuple[Callable[[HeroActionContext, Side], frozenset[Position]], ...] = ()
    post_entry_hooks: tuple[Callable[[HeroActionContext, int, Position], HeroEffect], ...] = ()
    projection_hooks: tuple[Callable[[HeroActionContext, Side], HeroEffect], ...] = ()
    restriction_hooks: tuple[Callable[[HeroActionContext, Piece], frozenset[str]], ...] = ()
    passage_hooks: tuple[Callable[[HeroActionContext], frozenset[Position]], ...] = ()
    settled_entry_hooks: tuple[
        Callable[[HeroActionContext, HeroActionContext, tuple[GameEvent, ...]], HeroEffect], ...
    ] = ()
    body_change_hooks: tuple[Callable[[GameEvent], tuple[tuple[int, Body, Body], ...]], ...] = ()
    move_interceptors: tuple[
        Callable[[HeroActionContext, Piece, Position], HeroEffect | None], ...
    ] = ()
    after_move_hooks: tuple[Callable[[HeroActionContext, Piece, Position], HeroEffect], ...] = ()
    extra_move_hooks: tuple[Callable[[HeroActionContext, Piece], bool], ...] = ()
    capture_interceptors: tuple[
        Callable[[HeroActionContext, Piece, int, Position], HeroEffect | None], ...
    ] = ()
    replacement_hooks: tuple[Callable[[HeroActionContext, Piece, Piece], HeroEffect], ...] = ()
    reveal_hooks: tuple[Callable[[HeroActionContext, Piece, Side], bool], ...] = ()
    concealment_reveal_hooks: tuple[
        Callable[[HeroActionContext, Side, Position, str], bool], ...
    ] = ()
    revival_hooks: tuple[Callable[[HeroActionContext, Piece], RevivalPlan | None], ...] = ()
    history_requirements: tuple[Callable[[HeroActionContext], bool], ...] = ()
    target_permission: str | None = None
    resurrectable: bool = True
    editor_placeable: bool = True
    borrowable: bool = False
    entry_priority: int = 0
    lifecycle_dependencies: tuple[LifecycleDependency, ...] = ()
    origin_hero_hooks: tuple[Callable[[HeroActionContext, Piece], str | None], ...] = ()

    permits_occupied_en_passant_origin: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "supported_bodies", frozenset(self.supported_bodies))
        object.__setattr__(self, "abilities", tuple(self.abilities))
        object.__setattr__(self, "capture_reactions", tuple(self.capture_reactions))
        object.__setattr__(self, "lifecycle_hooks", tuple(self.lifecycle_hooks))
        object.__setattr__(self, "context_validators", tuple(self.context_validators))
        for field in (
            "mechanic_initializers",
            "origin_hero_hooks",
            "lifecycle_dependencies",
            "history_requirements",
            "revival_hooks",
            "move_interceptors",
            "after_move_hooks",
            "extra_move_hooks",
            "capture_interceptors",
            "replacement_hooks",
            "reveal_hooks",
            "concealment_reveal_hooks",
            "deferred_capture_reactions",
            "restriction_hooks",
            "passage_hooks",
            "settled_entry_hooks",
            "body_change_hooks",
            "action_hooks",
            "entry_hooks",
            "move_guards",
            "ability_guards",
            "visibility_hooks",
            "obstacle_hooks",
            "post_entry_hooks",
            "projection_hooks",
        ):
            object.__setattr__(self, field, tuple(getattr(self, field)))
