from collections.abc import Callable
from dataclasses import replace
from typing import Any

from mobachess_core.creation.state import CREATION
from mobachess_core.hero.bolotnik.terrain import TERRAIN
from mobachess_core.hero.clownganger.mechanic import CLOWN
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.faun.mechanic import FAUN
from mobachess_core.hero.leshy.mechanic import LESHY
from mobachess_core.hero.moleminer.mines import MINES
from mobachess_core.hero.phoenix.mechanic import PHOENIX
from mobachess_core.hero.shiva.mechanic import SHIVA
from mobachess_core.hero.sunwukong.mechanic import WUKONG
from mobachess_core.hero.zeus.lightning import LIGHTNING
from mobachess_core.items.state import ITEMS
from mobachess_core.items.views import item_view, without_sight_reveal
from mobachess_core.mechanic.spells import SPELLS
from mobachess_core.mechanic.summoning import SUMMONS
from mobachess_core.rules.chess import in_check
from mobachess_core.state.models import (
    REMOVED,
    Body,
    GameEvent,
    GameSnapshot,
    Piece,
    Position,
    Side,
)
from mobachess_core.turn.state import TURN_FLOW

from .identities import RecipientIdentities
from .views import ViewerContext
from .visibility import disguised_ids, hidden_ids, project_event, reveals, visibility_context


def square(position: Position | None) -> dict[str, int] | None:
    return {"row": position.row, "column": position.column} if position is not None else None


def resources_visible(owner: Side, viewer: Side) -> bool:
    return owner is viewer


class PlayerViewBuilder:
    """Открытые фигуры, публичные статусы, метки и события перенесённых героев."""

    def build(
        self,
        state: GameSnapshot,
        viewer: ViewerContext,
        events: tuple[GameEvent, ...] | None = None,
        identities: RecipientIdentities | None = None,
        hero_definition: Callable[[str], HeroDefinition | None] | None = None,
        context: HeroActionContext | None = None,
    ) -> dict[str, Any]:
        concealed = hidden_ids(state, viewer.side)
        disguised = disguised_ids(state, viewer.side)
        if disguised and identities is None:
            raise ValueError("An illusion view requires room recipient identities")

        def public_source(identity: int) -> int:
            # Zero is an unattributed origin, never an addressable board piece.
            return 0 if identity in disguised else identity

        context = context or visibility_context(state)
        unassisted = without_sight_reveal(context, viewer.side)
        clown = state.mechanics.get(CLOWN)
        wukong = state.mechanics.get(WUKONG)
        shiva = state.mechanics.get(SHIVA)
        spells = state.mechanics.get(SPELLS)
        turn_flow = state.mechanics.get(TURN_FLOW)
        creation = state.mechanics.get(CREATION)
        items = state.mechanics.get(ITEMS)
        faun = state.mechanics.get(FAUN)
        invisible = dict(faun.invisible)
        terrain = state.mechanics.get(TERRAIN)
        mines = state.mechanics.get(MINES)
        sides = {p.id: p.side for p in state.pieces}
        pieces = {p.id: p for p in state.pieces}
        leshy = state.mechanics.get(LESHY)
        tree_ids = {tree.target for tree in leshy.trees}
        vine_cells = {cell for vine in leshy.vines for cell in vine.cells}
        phoenix = state.mechanics.get(PHOENIX)
        summons = state.mechanics.get(SUMMONS)
        visible_events = (
            events
            if events is not None
            else tuple(
                p for e in state.events if (p := project_event(e, state, viewer.side)) is not None
            )
        )
        displayed = []
        for piece in state.pieces:
            origin = next((i for i in clown.illusions if i.id == piece.id), None)
            if origin is not None and piece.side is not viewer.side:
                source = pieces[origin.source_id]
                piece = replace(
                    piece,
                    hero_id=source.hero_id,
                    cooldown=source.cooldown,
                    ultimate_charge=source.ultimate_charge,
                    stored_piece_id=source.stored_piece_id,
                    starting_color=source.starting_color,
                )
            displayed.append(piece)

        def ultimate_cost(piece: Piece) -> int:
            # Use the same resource strategy as sandbox replenishment, including Ebisu.
            assert context.registry is not None
            if hero_definition is None:
                return context.registry.replenish(replace(piece, ultimate_charge=0)).ultimate_charge
            definition = hero_definition(piece.hero_id) if piece.hero_id is not None else None
            replenish = getattr(definition.behavior, "replenish", None) if definition else None
            return (
                int(replenish(replace(piece, ultimate_charge=0)).ultimate_charge)
                if replenish
                else 0
            )

        lightning = state.mechanics.get(LIGHTNING)
        payload: dict[str, Any] = {
            "phase": "FINISHED" if state.outcome.finished else "ACTIVE",
            "viewer_side": viewer.side.value,
            "active_side": state.active.value,
            "turn_number": state.turn_number,
            "move_used": state.move_used,
            "checked_sides": [
                side.value
                for side in Side
                if in_check(
                    {p.position: p for p in state.pieces if p.position is not None},
                    side,
                    context.movement_obstacles(side.opponent),
                    context.attack_disabled,
                    context.passage,
                )
            ],
            "ability_used": state.ability_used if state.active is viewer.side else False,
            "pieces": [
                {
                    "id": piece.id,
                    "side": piece.side.value,
                    "body": piece.body.value,
                    "position": square(piece.position),
                    "hero_id": piece.hero_id,
                    "hero_name": None,
                    "resources_visible": resources_visible(piece.side, viewer.side),
                    "ultimate_cost": (cost := ultimate_cost(piece)),
                    "ultimate_ready": cost > 0 and piece.ultimate_charge >= cost,
                    "cooldown": piece.cooldown if resources_visible(piece.side, viewer.side) else 0,
                    "ultimate_charge": piece.ultimate_charge
                    if resources_visible(piece.side, viewer.side)
                    else 0,
                    "stored_piece_id": piece.stored_piece_id
                    if piece.stored_piece_id not in concealed
                    else None,
                    "blind_turns": piece.blind_turns,
                    "stunned_through_turn": piece.stunned_through_turn,
                    "stunned": piece.stunned_through_turn > 0,
                    "starting_color": piece.starting_color,
                    "potted": piece.potted,
                    "boxed": piece.boxed_through_turn > 0,
                    "boxed_through_turn": piece.boxed_through_turn,
                    "is_illusion": piece.side is viewer.side and piece.hero_id == "ILLUSION",
                    "move_available": piece.side is viewer.side
                    and state.active is viewer.side
                    and piece.body not in (Body.EGG, Body.WARD)
                    and not piece.potted
                    and not context.blocks(piece, "BOX_IMMOBILE")
                    and not piece.stunned_through_turn
                    and not context.blocks(piece, "ORDINARY_MOVE")
                    and piece.id not in tree_ids
                    and not (piece.body is not Body.KING and piece.position in vine_cells)
                    and context.move_available(piece, state.move_used),
                    "invisible": piece.id in invisible,
                    "revealed_by_sight": piece.side is not viewer.side
                    and piece.id in invisible
                    and piece.position is not None
                    and not reveals(unassisted, viewer.side, piece.position, "INVISIBILITY"),
                    "silenced": faun.silenced(piece, context),
                    "magic_immune": items.immune(piece.id),
                    "entangled": piece.body is not Body.KING and piece.position in vine_cells,
                    "tree": piece.id in tree_ids,
                    "protected": piece.id in tree_ids,
                    "abilities": [],
                }
                for piece in displayed
                if piece.status.value == "BOARD" and piece.id not in concealed
            ],
            "events": [
                {
                    "id": event.id,
                    "kind": event.kind,
                    "turn_number": event.turn_number,
                    "actor_id": event.actor_id,
                    "target_id": event.target_id,
                    "from_position": square(event.from_position),
                    "to_position": square(event.to_position),
                    "ability_id": event.ability_id,
                    "borrowed": event.borrowed,
                    "copied_ability_id": event.copied_ability_id,
                    "cause": event.cause,
                    "canonical_kind": event.canonical_kind,
                    "effect_type": event.effect_type,
                    "effect_attributes": dict(event.effect_attributes),
                }
                for event in visible_events[-128:]
            ],
            "economy": {
                "white_halves": state.white_halves,
                "black_halves": state.black_halves,
                "enabled": state.economy.enabled,
                "marks": [
                    {
                        "source_id": public_source(mark.source_id),
                        "target_id": mark.target_id,
                        "expires_after_turn": mark.expires_after_turn,
                    }
                    for mark in state.economy.marks
                    if mark.source_id not in concealed and mark.target_id not in concealed
                ],
                "history": [
                    {
                        "id": entry_id,
                        "turn": entry.turn,
                        "kind": entry.kind,
                        "side": entry.side.value,
                        "actor_id": public_source(entry.actor_id),
                        "victim_id": entry.victim_id,
                        "base_halves": entry.base_halves,
                        "bounty_halves": entry.bounty_halves,
                        "passive_halves": entry.passive_halves,
                        "total_halves": entry.total_halves,
                    }
                    for entry_id, entry in enumerate(
                        state.economy.history[-128:], start=max(1, len(state.economy.history) - 127)
                    )
                    if (entry.kind != "PURCHASE" or entry.side is viewer.side)
                    and entry.actor_id not in concealed
                    and entry.victim_id not in concealed
                ],
            },
            "lightning": {
                "charges": [
                    {
                        "caster_id": public_source(charge.caster_id),
                        "target_id": charge.target_id,
                        "count": charge.count,
                        "expires_after_turn": charge.expires_after_turn,
                    }
                    for charge in lightning.aggregate_charges()
                    if charge.caster_id not in concealed and charge.target_id not in concealed
                ],
                "pulses": [
                    {
                        "caster_id": public_source(pulse.caster_id),
                        "target_id": pulse.target_id,
                        "turn": pulse.turn,
                        "square": square(pulse.square),
                        "kind": pulse.kind,
                    }
                    for pulse in lightning.pulses[-128:]
                    if pulse.caster_id not in concealed | disguised
                    and pulse.target_id not in concealed | disguised
                ],
            },
            "terrain": {
                "clouds": [
                    {
                        "caster_id": public_source(cloud.source_id),
                        "center": square(cloud.center),
                        "cast_turn": cloud.cast_turn,
                        "expires_after_turn": cloud.expires_after_turn,
                        "cells": [
                            square(Position(r, c))
                            for r in range(
                                max(0, cloud.center.row - 1), min(7, cloud.center.row + 1) + 1
                            )
                            for c in range(
                                max(0, cloud.center.column - 1), min(7, cloud.center.column + 1) + 1
                            )
                        ],
                    }
                    for cloud in faun.clouds
                ],
                "mud": [
                    {
                        "caster_id": public_source(cell.owner_id),
                        "square": square(position),
                        "kind": cell.kind,
                        "expires_after_turn": cell.expires_after_turn,
                    }
                    for position, cell in terrain.cells
                ],
                "mines": [
                    {
                        "caster_id": public_source(mine.owner_id),
                        "square": square(position),
                        "planted_turn": mine.planted_turn,
                        "revealed": sides.get(mine.owner_id) is not viewer.side,
                        "revealed_by_sight": sides.get(mine.owner_id) is not viewer.side
                        and not reveals(unassisted, viewer.side, position, "MINE"),
                    }
                    for position, mine in mines.cells
                    if sides.get(mine.owner_id) is viewer.side
                    or reveals(context, viewer.side, position, "MINE")
                ],
                "blasts": [
                    {
                        "caster_id": public_source(blast.owner_id),
                        "turn": blast.turn,
                        "landing": square(blast.landing),
                        "corner": square(blast.corner),
                        "size": blast.size,
                        "cells": [
                            square(Position(r, c))
                            for r in range(blast.corner.row, blast.corner.row + blast.size)
                            for c in range(blast.corner.column, blast.corner.column + blast.size)
                        ],
                    }
                    for blast in mines.blasts[-128:]
                ],
            },
            "life": {
                "vines": [
                    {
                        "source_id": public_source(vine.source),
                        "cast_turn": vine.cast_turn,
                        "expires_after_turn": vine.until,
                        "cells": [square(p) for p in vine.cells],
                    }
                    for vine in leshy.vines
                ],
                "trees": [
                    {
                        "source_id": public_source(tree.source),
                        "target_id": tree.target,
                        "cast_turn": tree.cast_turn,
                        "expires_after_turn": tree.until,
                        "square": square(tree.square),
                    }
                    for tree in leshy.trees
                    if tree.target not in concealed
                ],
                "yagas": [
                    {
                        "piece_id": record.id,
                        "source_id": public_source(record.source_id),
                        "born_turn": record.born_turn,
                        "expires_after_turn": record.transforms_after_turn,
                        "transformed": record.transformed,
                    }
                    for record in summons.records
                    if record.id not in concealed
                    and record.source_id not in concealed | disguised
                    and pieces[record.id].status.value == "BOARD"
                ],
                "eggs": [
                    {
                        "piece_id": piece_id,
                        "hero_id": incubation.hero,
                        "body": incubation.body.value,
                        "hatch_after_turn": incubation.until,
                    }
                    for piece_id, incubation in phoenix.eggs
                    if piece_id not in concealed and pieces[piece_id].status.value == "BOARD"
                ],
            },
            "final": {
                "borrowed_slots": [
                    {
                        "piece_id": identity,
                        "ability_id": slot.ability_id,
                        "source_id": public_source(slot.source_id),
                        "copied_turn": slot.copied_turn,
                        "ready": slot.ready(state.turn_number),
                    }
                    for identity, slot in spells.borrowed
                    if pieces[identity].side is viewer.side
                ],
                "boxes": [
                    {"piece_id": p.id, "expires_after_turn": p.boxed_through_turn}
                    for p in state.pieces
                    if p.position is not None and p.id not in concealed and p.boxed_through_turn > 0
                ],
                "illusions": [
                    {
                        "piece_id": i.id,
                        "source_id": i.source_id,
                        "born_at": square(i.born_at),
                        "born_turn": i.born_turn,
                        "expires_after_turn": i.expires_after_turn,
                        "extended": i.extended,
                    }
                    for i in clown.illusions
                    if pieces[i.id].side is viewer.side and pieces[i.id].status not in REMOVED
                ],
                "temporary_forms": [
                    {
                        "piece_id": identity,
                        "original_body": form.original.value,
                        "chosen_body": form.chosen.value,
                        "expires_after_turn": form.until,
                    }
                    for identity, form in wukong.forms
                    if identity not in concealed and identity not in disguised
                ],
                "lotuses": [
                    {
                        "piece_id": lotus.id,
                        "source_id": public_source(lotus.source),
                        "cast_turn": lotus.turn,
                        "expires_after_turn": lotus.until,
                        "radius": lotus.radius,
                        "square": square(lotus.square),
                        "cells": [
                            square(Position(r, c))
                            for r in range(
                                max(0, lotus.square.row - lotus.radius),
                                min(7, lotus.square.row + lotus.radius) + 1,
                            )
                            for c in range(
                                max(0, lotus.square.column - lotus.radius),
                                min(7, lotus.square.column + lotus.radius) + 1,
                            )
                        ],
                    }
                    for lotus in shiva.lotuses
                    if lotus.id not in concealed and lotus.source not in concealed | disguised
                ],
                "births": [
                    {
                        "piece_id": birth.id,
                        "caster_id": 0
                        if birth.caster in concealed
                        else public_source(birth.caster),
                        "corpse_id": birth.corpse if birth.corpse not in concealed else None,
                        "born_turn": birth.turn,
                        "hero_id": birth.hero_id,
                        "body": birth.body.value,
                        "square": square(birth.square),
                    }
                    for birth in creation.births
                    if birth.id not in concealed and birth.caster not in disguised
                ],
                "pending_skip": None
                if turn_flow.pending is None
                else {
                    "source_id": turn_flow.pending.source
                    if turn_flow.pending.source not in concealed | disguised
                    else None,
                    "turn": turn_flow.pending.turn,
                    "side": turn_flow.pending.side.value,
                },
            },
            "clock": {
                "white_ns": state.clock.white_ns,
                "black_ns": state.clock.black_ns,
                "running_side": state.clock.running_side.value
                if state.clock.running_side is not None
                else None,
            },
            "outcome": {
                "finished": state.outcome.finished,
                "winner": state.outcome.winner.value if state.outcome.winner else None,
                "reason": state.outcome.reason,
            },
        }
        payload["items"] = item_view(state, viewer.side, context)
        if identities is not None:
            identities.project(payload, viewer.side)
        return payload
