"""Shared turn boundaries composed by the hero registry."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum

from mobachess_core.economy.gold import GOLD
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.state.models import REMOVED, Side


class LifecyclePhase(StrEnum):
    CAN_END = "CAN_END"
    END_TURN = "END_TURN"
    BEGIN_TURN = "BEGIN_TURN"
    SETTLED = "SETTLED"


LifecycleHook = Callable[[HeroActionContext, Side, LifecyclePhase], HeroEffect]


@dataclass(frozen=True)
class LifecycleDependency:
    before: LifecycleHook
    after: LifecycleHook
    phases: frozenset[LifecyclePhase]

    def __post_init__(self) -> None:
        object.__setattr__(self, "phases", frozenset(self.phases))
        if not self.phases or any(not isinstance(p, LifecyclePhase) for p in self.phases):
            raise ValueError("Invalid lifecycle dependency phases")


def ordered_hooks(
    hooks: tuple[LifecycleHook, ...],
    dependencies: tuple[LifecycleDependency, ...],
    phase: LifecyclePhase,
) -> tuple[LifecycleHook, ...]:
    """Stable topological order; absent hooks are optional dependencies."""
    remaining = list(dict.fromkeys(hooks))
    predecessors: dict[LifecycleHook, set[LifecycleHook]] = {hook: set() for hook in remaining}
    for edge in dependencies:
        if phase in edge.phases and edge.before in predecessors and edge.after in predecessors:
            predecessors[edge.after].add(edge.before)
    result = []
    while remaining:
        ready = next((hook for hook in remaining if not predecessors[hook]), None)
        if ready is None:
            raise ValueError("Cyclic lifecycle dependencies")
        result.append(ready)
        remaining.remove(ready)
        for required in predecessors.values():
            required.discard(ready)
    return tuple(result)


def statuses(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    if phase is LifecyclePhase.SETTLED:
        return HeroEffect()
    if phase is LifecyclePhase.BEGIN_TURN:
        return HeroEffect(
            updates=tuple(
                replace(p, cooldown=max(0, p.cooldown - 1))
                for p in context.pieces.values()
                if p.side is side and p.status not in REMOVED
            )
        )
    return HeroEffect(
        updates=tuple(
            replace(
                p,
                stunned_through_turn=0
                if p.stunned_through_turn <= context.turn_number
                else p.stunned_through_turn,
                blind_turns=max(0, p.blind_turns - 1)
                if phase is LifecyclePhase.END_TURN and p.side is side and p.status not in REMOVED
                else p.blind_turns,
            )
            for p in context.pieces.values()
        )
    )


def economy_expiry(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    if phase is not LifecyclePhase.END_TURN:
        return HeroEffect()
    economy = context.mechanics.get(GOLD)
    economy = replace(
        economy, marks=tuple(m for m in economy.marks if m.expires_after_turn > context.turn_number)
    )
    return HeroEffect(mechanics=context.mechanics.with_state(GOLD, economy))


DEFAULT_LIFECYCLE_HOOKS: tuple[LifecycleHook, ...] = (statuses, economy_expiry)
