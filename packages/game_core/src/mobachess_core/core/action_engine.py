"""Pure action preparation and capture reactions; no live Game or clock access."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from types import MappingProxyType

from mobachess_core.economy.gold import GOLD, GoldChange
from mobachess_core.hero.ability import AbilityCost, AbilityRequest
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import CaptureEffect, HeroEffect
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.items.state import ITEMS
from mobachess_core.mechanic.spells import SPELLS
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.rules import chess as rules
from mobachess_core.rules.chess import blocks_passage
from mobachess_core.sandbox.policy import SANDBOX
from mobachess_core.state.models import Body, GameEvent, Piece, PieceStatus, Position, Side


@dataclass(frozen=True)
class Context:
    pieces: tuple[Piece, ...]
    rights: rules.Rights
    ep: Position | None
    mechanics: MechanicStates = MechanicStates()
    turn_number: int = 1

    @property
    def board(self) -> rules.Board:
        return {p.position: p for p in self.pieces if p.position is not None}


@dataclass(frozen=True)
class Prepared:
    code: str
    context: Context | None = None
    events: tuple[GameEvent, ...] = ()
    capture: bool = False
    finishes_turn: bool = False


class ActionEngine:
    def __init__(self, registry: HeroRegistry, validate: bool = True) -> None:
        self.registry = registry
        self.validate = validate

    def move(
        self,
        context: Context,
        side: Side,
        actor_id: int,
        target: Position,
        promotion: Body | None = None,
        moba: bool = True,
    ) -> Prepared:
        board = context.board
        actor = next((p for p in board.values() if p.id == actor_id), None)
        hero_context = self.registry.context(
            {p.id: p for p in context.pieces}, context.turn_number, context.mechanics, side
        )
        if actor is not None and actor.side is side and hero_context.blocks(actor, "BOX_IMMOBILE"):
            return Prepared("BOXED")
        if actor is not None and actor.side is side and actor.potted:
            return Prepared("POTTED")
        if actor is not None and actor.side is side and actor.stunned_through_turn > 0:
            return Prepared("STUNNED")
        if actor is not None and actor.side is side and hero_context.blocks(actor, "ORDINARY_MOVE"):
            return Prepared(
                "PROTECTED_OBSTACLE" if hero_context.blocks(actor, "CAPTURE") else "ROOTED"
            )
        preview = rules.preview(
            board,
            context.rights,
            context.ep,
            side,
            actor,
            target,
            promotion,
            check_safety=not moba,
            # Branches live in passage: unlike Mud, they do not make a knight
            # jump illegal, while still blocking rays and intermediate cells.
            obstacles=hero_context.movement_obstacles(side),
            attack_obstacles=hero_context.movement_obstacles(side.opponent),
            attack_passage=hero_context.passage,
            passage=hero_context.passage,
            attack_disabled=hero_context.attack_disabled,
        )
        if preview.board is None:
            return Prepared(preview.code)
        assert actor is not None
        for definition in self.registry.definitions:
            for guard in definition.move_guards:
                code = guard(hero_context, actor, target)
                if code != "SUCCESS":
                    return Prepared(code)
        if (
            actor.body is Body.KING
            and actor.position is not None
            and abs(target.column - actor.position.column) == 2
        ):
            rook = board.get(
                Position(
                    actor.position.row,
                    7 if target.column > actor.position.column else 0,
                )
            )
            if rook is not None and rook.stunned_through_turn:
                return Prepared("STUNNED")
            if rook is not None and hero_context.blocks(rook, "ORDINARY_MOVE"):
                return Prepared("ROOTED")
            if rook is not None and rook.potted:
                return Prepared("POTTED")
        pieces = {p.id: p for p in context.pieces}
        pieces.update((p.id, p) for p in preview.board.values())
        missing = [p for p in board.values() if p.id not in {v.id for v in preview.board.values()}]
        if any(hero_context.blocks(p, "CAPTURE") for p in missing):
            return Prepared("PROTECTED_OBSTACLE")
        if any(p.boxed_through_turn for p in missing):
            return Prepared("BOXED")
        if any(p.potted for p in missing):
            return Prepared("POTTED")
        events = [
            GameEvent(
                0,
                "MOVE",
                0,
                actor.id,
                missing[0].id if missing else None,
                actor.position,
                target,
            )
        ]
        captures: list[tuple[Piece, int, Position, str | None, str]] = []
        for victim in missing:
            assert victim.position is not None
            captures.append((victim, actor.id, target, None, "CAPTURE"))
        if actor.blind_turns and missing:
            return Prepared("BLINDED_CANNOT_CAPTURE")
        for definition in self.registry.definitions:
            for interceptor in definition.move_interceptors:
                intercepted = interceptor(hero_context, actor, target)
                if intercepted is not None:
                    if intercepted.code != "SUCCESS":
                        return Prepared(intercepted.code)
                    original = {p.id: p for p in context.pieces}
                    original.update((p.id, p) for p in intercepted.updates)
                    prepared = self._finish(
                        replace(
                            context, ep=None, mechanics=intercepted.mechanics or context.mechanics
                        ),
                        original,
                        side,
                        [],
                        [replace(events[0], target_id=None)] + list(intercepted.events),
                        moba,
                    )
                    return self._after_move(prepared, actor, target, side)
        ep = preview.ep if hero_context.uses_ordinary_move(actor) else context.ep
        next_context = replace(context, rights=preview.rights, ep=ep)
        prepared = self._finish(
            next_context, pieces, side, captures, events, moba, move=(actor, target)
        )
        return self._after_move(prepared, actor, target, side)

    def settle_item_summon(
        self, context: Context, pieces: dict[int, Piece], side: Side, summoned_id: int
    ) -> Prepared:
        return self._finish(
            context, pieces, side, [], [], True, immediate=(summoned_id,), check_safety=False
        )

    def _after_move(
        self, prepared: Prepared, actor: Piece, target: Position, side: Side
    ) -> Prepared:
        if prepared.context is not None:
            for definition in self.registry.definitions:
                for hook in definition.after_move_hooks:
                    settled = prepared.context
                    effect = hook(
                        self.registry.context(
                            {p.id: p for p in settled.pieces},
                            settled.turn_number,
                            settled.mechanics,
                            side,
                        ),
                        actor,
                        target,
                    )
                    if effect.code != "SUCCESS":
                        return Prepared(effect.code)
                    changed = {p.id: p for p in settled.pieces}
                    changed.update((p.id, p) for p in effect.updates)
                    prepared = replace(
                        prepared,
                        context=replace(
                            settled,
                            pieces=tuple(changed.values()),
                            mechanics=effect.mechanics or settled.mechanics,
                        ),
                        events=prepared.events + effect.events,
                    )
        return prepared

    def availability(
        self, context: Context, side: Side, actor_id: int, ability_id: str, borrowed: bool = False
    ) -> str:
        if not ability_id:
            return "INVALID_ABILITY"
        actor = next((p for p in context.pieces if p.id == actor_id), None)
        if actor is None or actor.status is not PieceStatus.BOARD:
            return "EMPTY_SOURCE"
        if actor.side is not side:
            return "WRONG_FIGURE_COLOR"
        if actor.body in (Body.EGG, Body.WARD):
            return "IMMOBILE"
        if actor.boxed_through_turn:
            return "BOXED"
        if actor.potted:
            return "POTTED"
        if actor.stunned_through_turn > 0:
            return "STUNNED"
        hero_context = self.registry.context(
            {p.id: p for p in context.pieces}, context.turn_number, context.mechanics, side
        )
        if hero_context.blocks(actor, "ABILITIES"):
            return "PROTECTED_OBSTACLE"
        for registered in self.registry.definitions:
            for ability_guard in registered.ability_guards:
                code = ability_guard(hero_context, actor, ability_id)
                if code != "SUCCESS":
                    return code
        definition = self.registry.ability_owner(hero_context, actor, ability_id, borrowed)
        if definition is None:
            return "NO_BORROWED_ABILITY" if borrowed else "NO_ABILITY"
        if borrowed:
            copied = dict(context.mechanics.get(SPELLS).borrowed).get(actor.id)
            if copied is None:
                return "NO_BORROWED_ABILITY"
            if not copied.ready(context.turn_number):
                return "BORROWED_NOT_READY"
            return "SUCCESS"
        ready = hero_context.resource_ready(
            actor, definition.behavior.availability(actor, ability_id)
        )
        if ready != "SUCCESS":
            return ready
        guard = getattr(definition.behavior, "guard", None)
        return (
            guard(
                HeroActionContext(
                    MappingProxyType({p.id: p for p in context.pieces}),
                    context.turn_number,
                    context.mechanics,
                ),
                actor,
                ability_id,
            )
            if guard is not None
            else ready
        )

    def ability(self, context: Context, side: Side, request: AbilityRequest) -> Prepared:
        ready = self.availability(
            context, side, request.actor_id, request.ability_id, request.borrowed
        )
        if ready != "SUCCESS":
            return Prepared(ready)
        pieces = {p.id: p for p in context.pieces}
        actor = pieces[request.actor_id]
        definition = self.registry.ability_owner(
            self.registry.context(pieces, context.turn_number, context.mechanics, side),
            actor,
            request.ability_id,
            request.borrowed,
        )
        assert definition is not None
        ability = next(a for a in definition.abilities if a.id == request.ability_id)
        shape = ability.validate_shape(request)
        if shape != "SUCCESS":
            return Prepared(shape)
        selected_target = context.board.get(request.target) if request.target is not None else None
        if (
            selected_target is not None
            and selected_target.boxed_through_turn
            and not ability.allow_boxed
        ):
            return Prepared("BOXED")
        target_definition = (
            self.registry.get(selected_target.hero_id) if selected_target is not None else None
        )
        permission = target_definition.target_permission if target_definition else None
        if permission is not None and not getattr(ability, "allow_" + permission.lower(), False):
            return Prepared(permission + "_IMMUNE")
        if selected_target is not None and selected_target.potted and not ability.allow_potted:
            return Prepared("POTTED")
        if (
            selected_target is not None
            and selected_target.body is Body.KING
            and not ability.allow_king
        ):
            return Prepared("KING_IMMUNE")
        hero_context = self.registry.context(pieces, context.turn_number, context.mechanics, side)
        if (
            selected_target is not None
            and not ability.allow_invisible
            and self.registry.hidden(hero_context, selected_target, side)
        ):
            return Prepared("TARGET_INVISIBLE")
        for registered in self.registry.definitions:
            for hook in registered.action_hooks:
                action_effect = hook(hero_context, actor, request.ability_id)
                if action_effect.mechanics is not None:
                    context = replace(context, mechanics=action_effect.mechanics)
                    hero_context = self.registry.context(
                        pieces, context.turn_number, context.mechanics, side
                    )
        effect = definition.behavior.preview(
            hero_context,
            request,
        )
        if effect.code != "SUCCESS":
            return Prepared(effect.code)
        if request.borrowed or context.mechanics.get(SANDBOX).enabled:
            effect = replace(effect, cost=AbilityCost())
        if effect.mechanics is not None:
            context = replace(context, mechanics=effect.mechanics)
        items = context.mechanics.get(ITEMS)
        if not request.borrowed and effect.cost.ultimate_charge > 0 and items.has_root(actor.id):
            context = replace(
                context, mechanics=context.mechanics.with_state(ITEMS, items.spend_root(actor.id))
            )
            effect = replace(effect, cost=replace(effect.cost, ultimate_charge=0))
        target_before = context.board.get(request.target) if request.target is not None else None
        copied = (
            dict(context.mechanics.get(SPELLS).last_used).get(target_before.id)
            if target_before is not None and request.ability_id == "COPY_SPELL"
            else None
        )
        spells = context.mechanics.get(SPELLS).cast(
            actor.id,
            request.ability_id,
            request.borrowed,
            context.turn_number,
            target_before.id if target_before else None,
            copied,
        )
        context = replace(context, mechanics=context.mechanics.with_state(SPELLS, spells))
        pieces.update((p.id, p) for p in effect.updates)
        updated = pieces[actor.id]
        pieces[actor.id] = replace(
            updated,
            cooldown=updated.cooldown if effect.cost.cooldown is None else effect.cost.cooldown,
            ultimate_charge=updated.ultimate_charge - effect.cost.ultimate_charge,
        )
        rights = set(context.rights)
        for p in effect.updates:
            old = next((v for v in context.pieces if v.id == p.id), None)
            if old is not None and (
                old.position != p.position or p.potted or old.body is not p.body
            ):
                self._remove_rights(rights, old)
        target = context.board.get(request.target) if request.target is not None else None
        events = [
            GameEvent(
                0,
                "ABILITY_USED",
                0,
                actor.id,
                target.id if target and ability.event_target else None,
                actor.position,
                request.destination
                or (request.target if request.target is not None else actor.position),
                request.ability_id,
                borrowed=request.borrowed,
                copied_ability_id=copied,
            )
        ]
        if effect.ability_event_target is not None:
            events[0] = replace(
                events[0],
                target_id=effect.ability_event_target[0],
                to_position=effect.ability_event_target[1],
            )
        events.extend(effect.events)
        explicit_targets = {e.target_id for e in effect.events}
        for update in sorted(effect.updates, key=lambda p: p.id):
            old = next((p for p in context.pieces if p.id == update.id), None)
            if old is not None and (
                update.stunned_through_turn > old.stunned_through_turn
                and update.id not in explicit_targets
            ):
                events.append(
                    GameEvent(
                        0,
                        "STUN",
                        0,
                        actor.id,
                        update.id,
                        update.position,
                        update.position,
                        effect_type="legacy.stun",
                        effect_attributes=self._effect_attributes(
                            actor.id, update.id, update.position, update.position
                        ),
                    )
                )
        prepared = self._finish(
            replace(context, rights=frozenset(rights)),
            pieces,
            side,
            [
                (pieces[c.victim_id], c.killer_id, c.square, c.cause, c.event_kind)
                for c in effect.captures
            ],
            events,
            True,
            effect.entries,
            effect.post_entry,
            check_safety=effect.follow_up is None,
            ordered_steps=effect.ordered_steps,
            capture_metadata=effect.captures,
        )
        if effect.follow_up is not None and prepared.context is not None:
            follow = self.move(prepared.context, side, effect.follow_up[0], effect.follow_up[1])
            if follow.context is None:
                return follow
            prepared = replace(
                follow,
                events=prepared.events[:1] + follow.events + prepared.events[1:],
                capture=prepared.capture or follow.capture,
                finishes_turn=True,
            )
        return prepared

    @staticmethod
    def _effect_attributes(
        actor_id: int, target_id: int, source: Position | None, target: Position | None
    ) -> tuple[tuple[str, str], ...]:
        def cell(square: Position | None) -> str:
            assert square is not None
            return chr(97 + square.column) + str(square.row + 1)

        return (
            ("source", str(actor_id)),
            ("target", str(target_id)),
            ("from", cell(source)),
            ("to", cell(target)),
        )

    @staticmethod
    def _remove_rights(rights: set[tuple[Side, bool]], p: Piece) -> None:
        if p.body is Body.KING:
            rights.discard((p.side, True))
            rights.discard((p.side, False))
        elif (
            p.body is Body.ROOK and p.position is not None and p.position.row == rules.home(p.side)
        ):
            if p.position.column in (0, 7):
                rights.discard((p.side, p.position.column == 7))

    def _finish(
        self,
        context: Context,
        pieces: dict[int, Piece],
        side: Side,
        captures: list[tuple[Piece, int, Position, str | None, str]],
        events: list[GameEvent],
        moba: bool,
        immediate: tuple[int, ...] = (),
        post_entry: tuple[int, Position] | None = None,
        check_safety: bool = True,
        ordered_steps: tuple[Callable[[HeroActionContext], HeroEffect], ...] = (),
        capture_metadata: tuple[CaptureEffect, ...] = (),
        move: tuple[Piece, Position] | None = None,
    ) -> Prepared:
        before = self.registry.context(
            {p.id: p for p in context.pieces}, context.turn_number, context.mechanics, side
        )
        branch_cells = context.mechanics.get(ITEMS).obstacles()
        if branch_cells and any(
            p.position in branch_cells for p in pieces.values() if p.position is not None
        ):
            return Prepared("ITEM_BLOCKED")
        for old in before.pieces.values():
            new = pieces[old.id]
            if (
                old.position is not None
                and new.position is not None
                and new.position != old.position
                and blocks_passage(old.position, new.position, old.body, branch_cells)
            ):
                return Prepared("ITEM_BLOCKED")
            if before.blocks(old, "TRANSFORMATION") and (
                old.body is not new.body or old.hero_id != new.hero_id or old.potted != new.potted
            ):
                return Prepared("PROTECTED_OBSTACLE")
            if before.blocks(old, "CAPTURE") and new.status in (
                PieceStatus.CAPTURED,
                PieceStatus.DESTROYED,
                PieceStatus.REPLACED,
            ):
                return Prepared("PROTECTED_OBSTACLE")
            if (
                old.position is not None
                and new.position != old.position
                and new.position is not None
            ):
                if before.blocks(old, "DISPLACEMENT"):
                    return Prepared("PROTECTED_OBSTACLE")
                if old.body in (Body.EGG, Body.WARD):
                    return Prepared("IMMOBILE")
        rights = set(context.rights)
        for old in before.pieces.values():
            new = pieces.get(old.id, old)
            if (
                old.hero_id != new.hero_id
                or old.status != new.status
                and new.status is PieceStatus.REPLACED
            ):
                for definition in self.registry.definitions:
                    for replacement_hook in definition.replacement_hooks:
                        effect = replacement_hook(
                            self.registry.context(
                                pieces, context.turn_number, context.mechanics, side
                            ),
                            old,
                            new,
                        )
                        if effect.code != "SUCCESS":
                            return Prepared(effect.code)
                        pieces.update((p.id, p) for p in effect.updates)
                        context = replace(context, mechanics=effect.mechanics or context.mechanics)
                        events.extend(effect.events)
        economy = context.mechanics.get(GOLD)
        rewarded: list[tuple[int, int, Side]] = []
        processed: set[int] = set()
        capture_events: list[GameEvent] = []
        captured_any = False
        deferred: list[tuple[Piece, int, Position]] = []
        metadata = {(c.victim_id, c.killer_id, c.event_kind): c for c in capture_metadata}

        def hero_context() -> HeroActionContext:
            return self.registry.context(pieces, context.turn_number, context.mechanics, side)

        def apply_effect(effect: HeroEffect) -> str:
            nonlocal context
            if effect.code != "SUCCESS":
                return effect.code
            if effect.mechanics is not None:
                context = replace(context, mechanics=effect.mechanics)
            metadata.update(((c.victim_id, c.killer_id, c.event_kind), c) for c in effect.captures)
            generated = [
                (pieces[c.victim_id], c.killer_id, c.square, c.cause, c.event_kind)
                for c in effect.captures
            ]
            for update in effect.updates:
                old = pieces.get(update.id)
                if old is not None and old.position != update.position:
                    self._remove_rights(rights, old)
                pieces[update.id] = update
            events.extend(effect.events)
            if effect.simultaneous:
                for victim, killer_id, _, _, _ in generated:
                    killer = pieces[killer_id]
                    pieces[victim.id] = replace(
                        pieces[victim.id],
                        position=None,
                        status=PieceStatus.CAPTURED
                        if victim.side is not killer.side
                        else PieceStatus.DESTROYED,
                        stored_piece_id=None,
                        blind_turns=0,
                        stunned_through_turn=0,
                    )
            code = process_captures(generated)
            return code

        def process_captures(
            pending: list[tuple[Piece, int, Position, str | None, str]],
        ) -> str:
            nonlocal context, captured_any
            for victim, killer_id, square, cause, event_kind in pending:
                if victim.id in processed:
                    continue
                if hero_context().blocks(victim, "CAPTURE"):
                    return "PROTECTED_OBSTACLE"
                interception = next(
                    (
                        effect
                        for d in self.registry.definitions
                        for h in d.capture_interceptors
                        if (effect := h(hero_context(), victim, killer_id, square)) is not None
                    ),
                    None,
                )
                if interception is not None:
                    # The strategy consumes the damage without a real death or capture reward.
                    pieces[victim.id] = victim
                    code = apply_effect(interception)
                    if code != "SUCCESS":
                        return code
                    processed.add(victim.id)
                    continue
                processed.add(victim.id)
                captured_any = True
                killer = pieces[killer_id]
                pieces[victim.id] = replace(
                    pieces[victim.id],
                    position=None,
                    status=PieceStatus.CAPTURED
                    if victim.side is not killer.side
                    else PieceStatus.DESTROYED,
                    stored_piece_id=None,
                    blind_turns=0,
                    stunned_through_turn=0,
                )
                self._remove_rights(rights, victim)
                if moba and victim.side is not killer.side:
                    pieces[killer_id] = (
                        self.registry.charge(pieces[killer_id])
                        if pieces[killer_id].status is PieceStatus.BOARD
                        or cause in ("MINE", "BOG", "BLAST")
                        else pieces[killer_id]
                    )
                    rewarded.append((victim.id, killer_id, killer.side))
                if cause is not None:
                    detail = metadata.get((victim.id, killer_id, event_kind))
                    source = detail.from_position if detail is not None else None
                    capture_events.append(
                        GameEvent(
                            0,
                            event_kind,
                            0,
                            killer_id,
                            victim.id,
                            source or square,
                            square,
                            cause=cause,
                            effect_type="legacy." + event_kind.lower(),
                            effect_attributes=self._effect_attributes(
                                killer_id, victim.id, source or square, square
                            )
                            + (detail.effect_attributes if detail is not None else ()),
                        )
                    )
                if moba:
                    deferred.append((victim, killer_id, square))
                    for reaction in self.registry.capture_reactions:
                        code = (
                            apply_effect(reaction(hero_context(), victim, killer_id, square))
                            if not hero_context().blocks(victim, "PASSIVES")
                            else "SUCCESS"
                        )
                        if code != "SUCCESS":
                            return code
            return "SUCCESS"

        def settle_entries(
            entry_before: HeroActionContext, immediate_ids: tuple[int, ...] = ()
        ) -> str:
            for _ in range(2 * len(pieces) + 65):
                previous = (dict(pieces), context.mechanics)
                for registered in sorted(self.registry.definitions, key=lambda d: d.entry_priority):
                    for hook in registered.entry_hooks:
                        code = apply_effect(hook(entry_before, hero_context(), immediate_ids))
                        if code != "SUCCESS":
                            return code
                immediate_ids = ()
                if previous == (pieces, context.mechanics):
                    return "SUCCESS"
            return "INVALID_BOARD"

        code = process_captures(captures)
        if code != "SUCCESS":
            return Prepared(code)
        code = settle_entries(before, immediate)
        if code != "SUCCESS":
            return Prepared(code)
        if post_entry is not None:
            owner, landing = post_entry
            for registered in self.registry.definitions:
                for post_hook in registered.post_entry_hooks:
                    code = apply_effect(post_hook(hero_context(), owner, landing))
                    if code != "SUCCESS":
                        return Prepared(code)
            code = settle_entries(before)
            if code != "SUCCESS":
                return Prepared(code)

        def drain_deaths() -> str:
            while deferred:
                events.extend(capture_events)
                capture_events.clear()
                victim, killer_id, square = deferred.pop(0)
                for reaction in self.registry.deferred_capture_reactions:
                    entry_before = hero_context()
                    effect = reaction(entry_before, victim, killer_id, square)
                    code = apply_effect(effect)
                    if code != "SUCCESS":
                        return code
                    if effect.updates:
                        code = settle_entries(entry_before, effect.entries)
                        if code != "SUCCESS":
                            return code
            return "SUCCESS"

        code = drain_deaths()
        if code != "SUCCESS":
            return Prepared(code)
        # Each step observes the settled result of all preceding capture reactions.
        # Ordinary actions retain the exact historical path when no steps are supplied.
        for step in ordered_steps:
            step_before = hero_context()
            effect = step(step_before)
            code = apply_effect(effect)
            if code == "SUCCESS":
                code = settle_entries(step_before, effect.entries)
            if code == "SUCCESS":
                code = drain_deaths()
            if code != "SUCCESS":
                return Prepared(code)
        for definition in self.registry.definitions:
            for hook in definition.settled_entry_hooks:
                entry_before = hero_context()
                effect = hook(before, entry_before, tuple(events))
                code = apply_effect(effect)
                if code == "SUCCESS" and effect.updates:
                    code = settle_entries(entry_before, effect.entries)
                if code == "SUCCESS":
                    code = drain_deaths()
                if code != "SUCCESS":
                    return Prepared(code)
        events.extend(capture_events)
        settled = self.registry.lifecycle(
            HeroActionContext(
                MappingProxyType(pieces), context.turn_number, context.mechanics, active_side=side
            ),
            side,
            LifecyclePhase.SETTLED,
        )
        pieces = dict(settled.pieces)
        context = replace(context, mechanics=settled.mechanics)
        board = {p.position: p for p in pieces.values() if p.position is not None}
        if branch_cells.intersection(board):
            return Prepared("ITEM_BLOCKED")
        if check_safety and rules.in_check(
            board,
            side,
            self.registry.context(
                pieces, context.turn_number, context.mechanics, side
            ).movement_obstacles(side.opponent),
            hero_context().attack_disabled,
            hero_context().passage,
        ):
            return Prepared("KING_IN_CHECK")
        ep = context.ep
        if ep is not None:
            pawn_square = Position(ep.row + (1 if ep.row == 2 else -1), ep.column)
            pawn = board.get(pawn_square)
            pawn_side = Side.WHITE if ep.row == 2 else Side.BLACK
            direction = 1 if pawn_side is Side.WHITE else -1
            origin = Position(ep.row - direction, ep.column)
            occupant = board.get(origin)
            origin_allowed = occupant is None
            if occupant is not None:
                previous = before.pieces.get(occupant.id)
                allowed = previous is not None and previous.position == origin
                if move is not None:
                    mover, destination = move
                    # An ordinary move creates a new right only on a double pawn step.
                    allowed = not before.uses_ordinary_move(mover) and (
                        allowed or (mover.id == occupant.id and destination == origin)
                    )
                origin_allowed = allowed and not self.registry.requires_empty_en_passant_origin(
                    moba=moba
                )
            if (
                not origin_allowed
                or ep in board
                or pawn is None
                or pawn.body is not Body.PAWN
                or pawn.side is not pawn_side
                or pawn.potted
            ):
                ep = None
        if moba and economy.enabled:
            for victim_id, actor_id, credited in rewarded:
                victim, actor = pieces[victim_id], pieces[actor_id]
                price = {
                    Body.PAWN: 2 if victim.hero_id else 1,
                    Body.ROOK: 5,
                    Body.KNIGHT: 3,
                    Body.BISHOP: 3,
                    Body.QUEEN: 6,
                    Body.EGG: 3,
                    Body.ARCHBISHOP: 3,
                    Body.WARD: 1,
                }[victim.body]
                mark = next((m for m in economy.marks if m.target_id == victim_id), None)
                bounty = (
                    3 if mark is not None and mark.expires_after_turn >= context.turn_number else 0
                )
                economy = economy.apply(
                    GoldChange(
                        context.turn_number,
                        "CAPTURE",
                        credited,
                        actor_id,
                        victim_id,
                        price * 2,
                        bounty,
                        self.registry.capture_bonus(actor),
                    )
                )
                economy = replace(
                    economy,
                    marks=tuple(m for m in economy.marks if m.target_id != victim_id),
                )
            economy = replace(
                economy,
                marks=tuple(
                    m
                    for m in economy.marks
                    if pieces[m.target_id].status
                    not in (
                        PieceStatus.CAPTURED,
                        PieceStatus.DESTROYED,
                        PieceStatus.REPLACED,
                        PieceStatus.DISSOLVED,
                    )
                ),
            )
        if self.validate:
            self.registry.validate_context(
                HeroActionContext(
                    MappingProxyType(pieces),
                    context.turn_number,
                    context.mechanics,
                    active_side=side,
                )
            )
        return Prepared(
            "SUCCESS",
            Context(
                tuple(sorted(pieces.values(), key=lambda p: p.id)),
                frozenset(rights),
                ep,
                context.mechanics.with_state(GOLD, economy),
                context.turn_number,
            ),
            tuple(events),
            captured_any,
        )
