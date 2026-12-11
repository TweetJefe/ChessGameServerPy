"""Hero registration, state validation and capture callbacks."""

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType

from mobachess_core.creation.state import RevivalPlan
from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.effect import CaptureReaction, HeroEffect
from mobachess_core.hero.lifecycle import (
    DEFAULT_LIFECYCLE_HOOKS,
    LifecycleHook,
    LifecyclePhase,
    ordered_hooks,
)
from mobachess_core.items.state import ITEMS
from mobachess_core.mechanic.spells import SPELLS
from mobachess_core.mechanic.storage import MechanicKey, MechanicStates
from mobachess_core.state.models import REMOVED, Body, GameEvent, Piece, PieceStatus, Position, Side


class HeroRegistry:
    def __init__(
        self,
        definitions: tuple[HeroDefinition, ...],
        lifecycle_hooks: tuple[LifecycleHook, ...] = DEFAULT_LIFECYCLE_HOOKS,
    ) -> None:
        self._lifecycle_hooks = tuple(lifecycle_hooks) + tuple(
            dict.fromkeys(h for d in definitions for h in d.lifecycle_hooks)
        )
        dependencies = tuple(edge for d in definitions for edge in d.lifecycle_dependencies)
        self._phase_hooks = {
            phase: ordered_hooks(self._lifecycle_hooks, dependencies, phase)
            for phase in LifecyclePhase
        }
        if len({d.id for d in definitions}) != len(definitions):
            raise ValueError("Duplicate hero ID")
        ability_ids = [a.id for d in definitions for a in d.abilities]
        if len(set(ability_ids)) != len(ability_ids):
            raise ValueError("Duplicate ability ID")
        self._definitions = MappingProxyType({d.id: d for d in definitions})

    def get(self, hero_id: str | None) -> HeroDefinition | None:
        return self._definitions.get(hero_id) if hero_id is not None else None

    def requires_empty_en_passant_origin(self, *, moba: bool) -> bool:
        return not moba or not any(d.permits_occupied_en_passant_origin for d in self.definitions)

    def owns_effect(self, context: HeroActionContext, piece: Piece, hero_id: str) -> bool:
        """Authorize effect ownership through current identity or verified provenance."""

        def permits(identity: str | None) -> bool:
            definition = self.get(identity)
            return identity == hero_id or bool(definition and definition.borrowable)

        return permits(piece.hero_id) or any(
            permits(origin)
            for definition in self.definitions
            for hook in definition.origin_hero_hooks
            if (origin := hook(context, piece)) is not None
        )

    @property
    def capture_reactions(self) -> tuple[CaptureReaction, ...]:
        return tuple(
            dict.fromkeys(r for d in self._definitions.values() for r in d.capture_reactions)
        )

    @property
    def deferred_capture_reactions(self) -> tuple[CaptureReaction, ...]:
        return tuple(
            dict.fromkeys(r for d in self.definitions for r in d.deferred_capture_reactions)
        )

    def lifecycle(
        self, context: HeroActionContext, side: Side, phase: LifecyclePhase
    ) -> HeroActionContext:
        effect = self.lifecycle_effect(context, side, phase)
        pieces = dict(context.pieces)
        pieces.update((p.id, p) for p in effect.updates)
        return self.context(
            pieces, context.turn_number, effect.mechanics or context.mechanics, side
        )

    def lifecycle_effect(
        self, context: HeroActionContext, side: Side, phase: LifecyclePhase
    ) -> HeroEffect:
        events: list[GameEvent] = []
        storage_order = [key for key, _ in context.mechanics.entries]
        storage_edits: dict[
            LifecycleHook, tuple[tuple[MechanicKey[object], ...], tuple[MechanicKey[object], ...]]
        ] = {}
        for hook in self._phase_hooks[phase]:
            context = self.context(context.pieces, context.turn_number, context.mechanics, side)
            effect = hook(context, side, phase)
            if effect.code != "SUCCESS":
                raise ValueError("Invalid lifecycle effect")
            events.extend(effect.events)
            if effect.mechanics is not None:
                before = dict(context.mechanics.entries)
                after = dict(effect.mechanics.entries)
                positions = {key: i for i, key in enumerate(before)}
                # with_state moves written keys to the tail. Find the longest
                # untouched ordered prefix, including writes of the same object.
                previous = -1
                prefix = 0
                for key, value in after.items():
                    index = positions.get(key, -1)
                    if index <= previous or before[key] is not value:
                        break
                    previous = index
                    prefix += 1
                storage_edits[hook] = (
                    tuple(key for key in before if key not in after),
                    tuple(after)[prefix:],
                )
            pieces = dict(context.pieces)
            pieces.update((p.id, p) for p in effect.updates)
            context = HeroActionContext(
                MappingProxyType(pieces),
                context.turn_number,
                effect.mechanics or context.mechanics,
            )
        # Dependency order governs behavior; registration order remains the
        # persistence contract for mechanic entries in existing native replays.
        for hook in self._lifecycle_hooks:
            removed, touched = storage_edits.get(hook, ((), ()))
            storage_order = [
                key for key in storage_order if key not in removed and key not in touched
            ]
            storage_order.extend(touched)
        final_values = dict(context.mechanics.entries)
        storage_order = [key for key in storage_order if key in final_values]
        storage_order.extend(key for key in final_values if key not in storage_order)
        return HeroEffect(
            updates=tuple(context.pieces.values()),
            mechanics=MechanicStates(tuple((key, final_values[key]) for key in storage_order)),
            events=tuple(events),
        )

    def context(
        self,
        pieces: Mapping[int, Piece],
        turn: int,
        mechanics: MechanicStates,
        active_side: Side = Side.WHITE,
    ) -> HeroActionContext:
        context = HeroActionContext(pieces, turn, mechanics, active_side=active_side, registry=self)
        restrictions = tuple(
            (
                p.id,
                frozenset(
                    r for d in self.definitions for h in d.restriction_hooks for r in h(context, p)
                )
                | mechanics.get(ITEMS).movement_restrictions(p.id, turn),
            )
            for p in pieces.values()
        )
        context = replace(
            context,
            restrictions=restrictions,
            passage=frozenset(
                s for d in self.definitions for h in d.passage_hooks for s in h(context)
            )
            | mechanics.get(ITEMS).obstacles(),
            attack_disabled=frozenset(i for i, r in restrictions if "ATTACK" in r),
        )
        return replace(
            context,
            obstacles=tuple(
                (
                    side,
                    frozenset(
                        s
                        for d in self._definitions.values()
                        for hook in d.obstacle_hooks
                        for s in hook(context, side)
                    ),
                )
                for side in Side
            ),
        )

    def revival(self, context: HeroActionContext, corpse: Piece) -> RevivalPlan:
        return next(
            (
                plan
                for d in self.definitions
                for h in d.revival_hooks
                if (plan := h(context, corpse)) is not None
            ),
            RevivalPlan(corpse.body, corpse.starting_color),
        )

    def owner_of(self, ability_id: str) -> HeroDefinition | None:
        return next(
            (d for d in self.definitions if any(a.id == ability_id for a in d.abilities)), None
        )

    def ability_definition(self, ability_id: str) -> AbilityDefinition | None:
        owner = self.owner_of(ability_id)
        return next((a for a in owner.abilities if a.id == ability_id), None) if owner else None

    def ability_owner(
        self, context: HeroActionContext, actor: Piece, ability_id: str, borrowed: bool = False
    ) -> HeroDefinition | None:
        native = self.get(actor.hero_id)
        if not borrowed:
            return native
        copy = dict(context.mechanics.get(SPELLS).borrowed).get(actor.id)
        if native is None or not native.borrowable or copy is None or copy.ability_id != ability_id:
            return None
        return self.owner_of(ability_id)

    def capture_intercept(
        self, context: HeroActionContext, victim: Piece, killer_id: int, square: Position
    ) -> HeroEffect | None:
        return next(
            (
                effect
                for d in self.definitions
                for h in d.capture_interceptors
                if (effect := h(context, victim, killer_id, square)) is not None
            ),
            None,
        )

    def extra_move(self, context: HeroActionContext, actor: Piece) -> bool:
        return any(h(context, actor) for d in self.definitions for h in d.extra_move_hooks)

    def reveals(
        self, context: HeroActionContext, viewer: Side, square: Position, kind: str
    ) -> bool:
        if kind in {"INVISIBILITY", "MINE", "SIGHT"} and context.mechanics.get(ITEMS).reveals(
            viewer, square
        ):
            return True
        return any(
            h(context, viewer, square, kind)
            for d in self.definitions
            for h in d.concealment_reveal_hooks
        )

    def hidden(self, context: HeroActionContext, piece: Piece, viewer: Side) -> bool:
        if piece.position is not None and self.reveals(
            context, viewer, piece.position, "INVISIBILITY"
        ):
            return False
        if any(h(context, piece, viewer) for d in self.definitions for h in d.reveal_hooks):
            return False
        return any(
            hook(context, piece, viewer)
            for d in self._definitions.values()
            for hook in d.visibility_hooks
        )

    def project(self, context: HeroActionContext, viewer: Side) -> HeroActionContext:
        """Optimistic, pure query board containing only the recipient's information."""
        for definition in self.definitions:
            for hook in definition.projection_hooks:
                effect = hook(context, viewer)
                pieces = dict(context.pieces)
                pieces.update((p.id, p) for p in effect.updates)
                context = self.context(
                    pieces, context.turn_number, effect.mechanics or context.mechanics
                )
        return context

    @property
    def definitions(self) -> tuple[HeroDefinition, ...]:
        return tuple(self._definitions.values())

    def initialize_mechanics(self, mechanics: MechanicStates) -> MechanicStates:
        for definition in self.definitions:
            for initialize in definition.mechanic_initializers:
                mechanics = initialize(mechanics)
        return mechanics

    def initialize(self, piece: Piece) -> Piece:
        definition = self.get(piece.hero_id)
        initializer = getattr(definition.behavior, "initialize", None) if definition else None
        return initializer(piece) if initializer is not None else piece

    def replenish(self, actor: Piece) -> Piece:
        """Restore resources through the registered behavior, preserving status and identity."""
        definition = self.get(actor.hero_id)
        replenish = getattr(definition.behavior, "replenish", None) if definition else None
        return replenish(actor) if replenish is not None else replace(actor, cooldown=0)

    def capture_bonus(self, actor: Piece) -> int:
        definition = self.get(actor.hero_id)
        bonus = getattr(definition.behavior, "capture_bonus", None) if definition else None
        return bonus(actor) if bonus is not None else 0

    def validate(self, pieces: Mapping[int, Piece]) -> None:
        occupied: set[Position] = set()
        for key, p in pieces.items():
            if (
                not isinstance(p.id, int)
                or isinstance(p.id, bool)
                or p.id <= 0
                or key != p.id
                or not isinstance(p.side, Side)
                or not isinstance(p.body, Body)
                or not isinstance(p.status, PieceStatus)
                or p.cooldown < 0
                or p.ultimate_charge < 0
                or p.blind_turns < 0
                or p.stunned_through_turn < 0
                or p.boxed_through_turn < 0
                or p.starting_color not in (None, 0, 1)
                or not isinstance(p.potted, bool)
                or (p.potted and (p.body is Body.KING or p.status is not PieceStatus.BOARD))
                or (p.body is Body.KING and (p.blind_turns or p.stunned_through_turn))
                or (p.status in REMOVED and (p.blind_turns or p.stunned_through_turn))
            ):
                raise ValueError("Invalid piece state")
            if p.stored_piece_id is not None and (
                p.stored_piece_id <= 0 or p.stored_piece_id == p.id
            ):
                raise ValueError("Invalid swallowed piece reference")
            if p.status is PieceStatus.BOARD:
                if (
                    not isinstance(p.position, Position)
                    or not 0 <= p.position.row < 8
                    or not 0 <= p.position.column < 8
                    or p.position in occupied
                ):
                    raise ValueError("Invalid board placement")
                occupied.add(p.position)
            elif p.position is not None:
                raise ValueError("Hidden piece has a position")
            definition = self.get(p.hero_id)
            if p.hero_id is not None and definition is None:
                raise ValueError("Unknown hero")
            if definition is not None:
                validator = getattr(definition.behavior, "validate", None)
                if validator is not None:
                    validator(p)
        owners: dict[int, int] = {}
        for p in pieces.values():
            if p.stored_piece_id is None:
                continue
            ally = pieces.get(p.stored_piece_id)
            if (
                p.status in REMOVED
                or ally is None
                or ally.status is not PieceStatus.SWALLOWED
                or ally.side is not p.side
                or ally.id in owners
            ):
                raise ValueError("Invalid stored piece")
            owners[ally.id] = p.id
        if any(p.status is PieceStatus.SWALLOWED and p.id not in owners for p in pieces.values()):
            raise ValueError("Orphan swallowed piece")
        for start in owners:
            seen: set[int] = set()
            current = start
            while current in owners:
                if current in seen:
                    raise ValueError("Storage cycle")
                seen.add(current)
                current = owners[current]

    def validate_context(self, context: HeroActionContext) -> None:
        context = self.context(
            context.pieces, context.turn_number, context.mechanics, context.active_side
        )
        self.validate(context.pieces)
        for validate in dict.fromkeys(
            v for d in self._definitions.values() for v in d.context_validators
        ):
            validate(context)

    def body_changes(self, event: GameEvent) -> tuple[tuple[int, Body, Body], ...]:
        return tuple(
            change
            for d in self.definitions
            for hook in d.body_change_hooks
            for change in hook(event)
        )

    def charge(self, actor: Piece) -> Piece:
        definition = self.get(actor.hero_id)
        return definition.behavior.after_capture(actor) if definition else actor
