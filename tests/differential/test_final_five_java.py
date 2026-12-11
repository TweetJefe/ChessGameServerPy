"""Independent differential replay of observations emitted by the real Java engine.

Only representation differences are normalized: nullable ongoing reason, position
objects and event field names. Piece IDs and event order remain unchanged.
"""

import json
from dataclasses import asdict, fields, is_dataclass
from itertools import groupby
from pathlib import Path

import pytest
from mobachess_core.core.game import Game
from mobachess_core.creation.state import CREATION
from mobachess_core.economy.income import TURN_INCOME, TurnIncomeRules
from mobachess_core.economy.rules import ECONOMY_RULES, LEGACY_ECONOMY
from mobachess_core.hero.bolotnik.terrain import TERRAIN
from mobachess_core.hero.clownganger.definition import definition as clown_definition
from mobachess_core.hero.clownganger.mechanic import CLOWN
from mobachess_core.hero.clownganger.rules import ClowngangerRules
from mobachess_core.hero.faun.mechanic import FAUN
from mobachess_core.hero.ginseng.definition import definition as ginseng_definition
from mobachess_core.hero.ginseng.rules import GinsengRules
from mobachess_core.hero.izba.definition import definition as izba_definition
from mobachess_core.hero.izba.rules import IzbaRules
from mobachess_core.hero.leshy.definition import definition as leshy_definition
from mobachess_core.hero.leshy.mechanic import LESHY
from mobachess_core.hero.leshy.rules import LeshyRules
from mobachess_core.hero.moleminer.mines import MINES
from mobachess_core.hero.phoenix.mechanic import PHOENIX
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.shiva.definition import definition as shiva_definition
from mobachess_core.hero.shiva.mechanic import SHIVA, ShivaState, reveals
from mobachess_core.hero.shiva.rules import ShivaRules
from mobachess_core.hero.sunwukong.mechanic import WUKONG, WukongState
from mobachess_core.hero.supernova.mechanic import SUPERNOVA, SupernovaState
from mobachess_core.hero.zeus.lightning import LIGHTNING
from mobachess_core.history.positions import POSITION_HISTORY
from mobachess_core.mechanic.spells import SPELLS
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonState
from mobachess_core.state.models import Body, GameMode, Piece, PieceStatus, Position, Side
from mobachess_core.turn.state import TURN_FLOW
from support.legacy_heroes import legacy_ebisu_registry


def default_registry():
    # Исторический эталон до первого плейтеста: КД 3, без стартовой перезарядки.
    return HeroRegistry(
        tuple(
            ginseng_definition(GinsengRules(3, 2, starts_on_cooldown=False))
            if d.id == "GINSENG"
            else clown_definition(ClowngangerRules(mobile_boxes=False, independent_box_moves=False))
            if d.id == "CLOWNGANGER"
            else shiva_definition(ShivaRules(lotus_cooldown=3, dispel=False))
            if d.id == "SHIVA"
            else leshy_definition(LeshyRules(vine_turns=3, ultimate_captures=1))
            if d.id == "LESHY"
            else izba_definition(IzbaRules(lifetime_turns=3))
            if d.id == "IZBA"
            else d
            for d in legacy_ebisu_registry().definitions
        )
    )


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/final_five_java_commands.ndjson"
ROWS = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8-sig").splitlines()]
SCENARIOS = [(name, list(rows)) for name, rows in groupby(ROWS, key=lambda row: row["scenario"])]


def square(value):
    if value is None:
        return None
    if isinstance(value, str):
        return Position(int(value[1]) - 1, ord(value[0]) - ord("a"))
    return Position(*value)


def coordinates(value):
    return None if value is None else [value.row, value.column]


def plain(value):
    if isinstance(value, Position):
        return coordinates(value)
    if is_dataclass(value):
        return {f.name: plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    return value


def final_states(snapshot):
    states = snapshot.mechanics
    spells = plain(states.get(SPELLS))
    for _, borrowed in spells["borrowed"]:
        borrowed["ability"] = borrowed.pop("ability_id")
    clown = plain(states.get(CLOWN))
    assert clown.pop("box_moves") == []  # Archived boxes never spent independent moves.
    clown["illusions"] = [[v["id"], v] for v in sorted(clown["illusions"], key=lambda v: v["id"])]
    shiva = plain(states.get(SHIVA))
    shiva["random"] = shiva.pop("random_state")
    shiva["lotuses"] = [[v["id"], v] for v in sorted(shiva["lotuses"], key=lambda v: v["id"])]
    creation = plain(states.get(CREATION))
    for birth in creation["births"]:
        birth["hero"] = birth.pop("hero_id") or "NONE"
        birth["ability"] = birth.pop("ability_id")
        if birth["starting_color"] is not None:
            birth["starting_color"] = "DARK" if birth["starting_color"] == 0 else "LIGHT"
        if birth["evolution"]:
            birth["evolution"]["hero"] = birth["evolution"].pop("hero_id")
    creation["births"] = [[v["id"], v] for v in sorted(creation["births"], key=lambda v: v["id"])]
    history = plain(states.get(POSITION_HISTORY))
    history["frames"] = [[v["turn"], v] for v in sorted(history["frames"], key=lambda v: v["turn"])]
    for _, frame in history["frames"]:
        frame["positions"].sort(key=lambda v: v[0])
    return {
        "spells": spells,
        "clown": clown,
        "wukong": plain(states.get(WUKONG)),
        "shiva": shiva,
        "creation": creation,
        "position_history": history,
        "turn_flow": plain(states.get(TURN_FLOW)),
    }


def projection(snapshot, initial_side):
    pieces = {piece.id: piece for piece in snapshot.pieces}
    events = []
    for event in snapshot.events:
        actor = pieces.get(event.actor_id)
        side = (
            actor.side
            if actor
            else (initial_side if event.turn_number % 2 else initial_side.opponent)
        )
        if event.effect_type == "turnFlow.skipped":
            side = dict(event.effect_attributes)["side"]
        events.append(
            {
                "sequence": event.id,
                "turn": event.turn_number,
                "kind": event.canonical_kind,
                "side": side,
                "actor_id": event.actor_id,
                "target_id": event.target_id,
                "from": coordinates(event.from_position),
                "to": coordinates(event.to_position),
                "ability_id": event.ability_id,
                "effect_type": event.effect_type,
                "effect_attributes": dict(event.effect_attributes) if event.effect_type else None,
                "borrowed": event.borrowed,
                "copied_ability": event.copied_ability_id,
            }
        )
    context = default_registry().context(
        {p.id: p for p in snapshot.pieces},
        snapshot.turn_number,
        snapshot.mechanics,
        snapshot.active,
    )
    revealed_squares = [
        {
            "viewer": viewer,
            "kind": kind,
            "squares": [
                [r, c]
                for r in range(8)
                for c in range(8)
                if reveals(context, viewer, Position(r, c), kind)
            ],
        }
        for viewer in (Side.WHITE, Side.BLACK)
        for kind in ("INVISIBILITY", "MINE", "ILLUSION")
    ]
    return {
        "revealed_squares": revealed_squares,
        "version": snapshot.version,
        "active": snapshot.active,
        "turn_number": snapshot.turn_number,
        "move_used": snapshot.move_used,
        "ability_used": snapshot.ability_used,
        "castling_rights": sorted(
            [side, king_side] for side, king_side in snapshot.castling_rights
        ),
        "en_passant_target": coordinates(snapshot.en_passant_target),
        "pieces": [
            {
                "id": piece.id,
                "side": piece.side,
                "body": piece.body,
                "position": coordinates(piece.position),
                "status": piece.status,
                "hero_id": piece.hero_id,
                "cooldown": piece.cooldown,
                "ultimate_charge": piece.ultimate_charge,
                "stored_piece_id": piece.stored_piece_id,
                "blind_turns": piece.blind_turns,
                "starting_color": None
                if piece.starting_color is None
                else ("DARK" if piece.starting_color == 0 else "LIGHT"),
                "stunned_through_turn": piece.stunned_through_turn,
                "potted": piece.potted,
                "boxed_through_turn": piece.boxed_through_turn,
            }
            for piece in sorted(snapshot.pieces, key=lambda piece: piece.id)
        ],
        "economy": {
            "white_halves": snapshot.white_halves,
            "black_halves": snapshot.black_halves,
            "marks": [asdict(m) for m in snapshot.economy.marks],
            "history": [asdict(h) for h in snapshot.economy.history],
        },
        "clock": {
            "white_ns": snapshot.clock.white_ns,
            "black_ns": snapshot.clock.black_ns,
            "running_side": snapshot.clock.running_side,
        },
        "events": events,
        "faun": {
            "clouds": [
                {**asdict(c), "center": coordinates(c.center)}
                for c in snapshot.mechanics.get(FAUN).clouds
            ],
            "invisible": [
                {"piece_id": key, **asdict(value)}
                for key, value in sorted(snapshot.mechanics.get(FAUN).invisible)
            ],
        },
        "terrain": [
            {"square": coordinates(key), **asdict(value)}
            for key, value in sorted(
                snapshot.mechanics.get(TERRAIN).cells, key=lambda e: (e[0].row, e[0].column)
            )
        ],
        "mines": {
            "cells": [
                {"square": coordinates(key), **asdict(value)}
                for key, value in sorted(
                    snapshot.mechanics.get(MINES).cells, key=lambda e: (e[0].row, e[0].column)
                )
            ],
            "triggers": [
                {**asdict(t), "square": coordinates(t.square)}
                for t in snapshot.mechanics.get(MINES).triggers
            ],
            "blasts": [
                {**asdict(b), "landing": coordinates(b.landing), "corner": coordinates(b.corner)}
                for b in snapshot.mechanics.get(MINES).blasts
            ],
        },
        "summons": [
            {**asdict(r), "born_at": coordinates(r.born_at)}
            for r in sorted(snapshot.mechanics.get(SUMMONS).records, key=lambda r: r.id)
        ],
        "leshy": {
            "vines": [
                {**asdict(v), "cells": [coordinates(p) for p in v.cells]}
                for v in snapshot.mechanics.get(LESHY).vines
            ],
            "trees": [
                {**asdict(t), "square": coordinates(t.square)}
                for t in sorted(snapshot.mechanics.get(LESHY).trees, key=lambda t: t.target)
            ],
        },
        "phoenix": {
            "eggs": [
                [key, asdict(value)] for key, value in sorted(snapshot.mechanics.get(PHOENIX).eggs)
            ],
            "shells": [
                [key, asdict(value)]
                for key, value in sorted(snapshot.mechanics.get(PHOENIX).shells)
            ],
            "origins": [list(value) for value in sorted(snapshot.mechanics.get(PHOENIX).origins)],
        },
        "supernova": asdict(snapshot.mechanics.get(SUPERNOVA)),
        "final_five": final_states(snapshot),
        "random_state": snapshot.mechanics.get(SUMMONS).random_state,
        "lightning": {
            "charges": [
                asdict(c)
                for c in sorted(
                    snapshot.mechanics.get(LIGHTNING).charges,
                    key=lambda c: (c.caster_id, c.target_id),
                )
            ],
            "pulses": [
                {**asdict(p), "square": coordinates(p.square)}
                for p in snapshot.mechanics.get(LIGHTNING).pulses
            ],
        },
        "outcome": {
            "winner": snapshot.outcome.winner,
            "reason": snapshot.outcome.reason or "IN_PROGRESS",
            "finished": snapshot.outcome.finished,
        },
    }


def differences(actual, expected, path=""):
    if isinstance(actual, dict) and isinstance(expected, dict):
        for key in actual.keys() | expected.keys():
            yield from differences(actual.get(key), expected.get(key), f"{path}/{key}")
    elif isinstance(actual, list) and isinstance(expected, list) and len(actual) == len(expected):
        for index, (left, right) in enumerate(zip(actual, expected, strict=True)):
            yield from differences(left, right, f"{path}/{index}")
    elif actual != expected:
        yield f"{path}: Python={actual!r}; Java={expected!r}"


@pytest.mark.parametrize(("scenario", "observations"), SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_final_five_match_executable_java(scenario, observations):
    now = [0]
    initial = observations[0]
    initial_side = Side(initial["action"]["active"])
    pieces = tuple(
        Piece(
            id=p["id"],
            side=Side(p["side"]),
            body=Body(p["body"]),
            position=square(p["position"]),
            hero_id=p["hero_id"],
            cooldown=p["cooldown"],
            ultimate_charge=p["ultimate_charge"],
            stored_piece_id=p["stored_piece_id"],
            status=PieceStatus(p["status"]),
            blind_turns=p["blind_turns"],
            starting_color=None
            if p["starting_color"] is None
            else (0 if p["starting_color"] == "DARK" else 1),
            stunned_through_turn=p["stunned_through_turn"],
            potted=p["potted"],
            boxed_through_turn=p["boxed_through_turn"],
        )
        for p in initial["state"]["pieces"]
    )
    registry = default_registry()
    # The frozen Java baseline predates periodic income.
    game = Game.from_pieces(
        pieces,
        registry=registry,
        mechanics=(
            MechanicStates()
            .with_state(TURN_INCOME, TurnIncomeRules(enabled=False))
            .with_state(ECONOMY_RULES, LEGACY_ECONOMY)
            .with_state(SUMMONS, SummonState(True, 1234567))
            .with_state(SUPERNOVA, SupernovaState(7654321, 7654321))
            .with_state(WUKONG, WukongState(314159, 314159))
            .with_state(SHIVA, ShivaState(271828, 271828))
        ),
        active=initial_side,
        mode=GameMode.MOBA,
        seconds=600,
        clock=lambda: now[0],
        castling_rights=frozenset(
            (Side(side), king_side) for side, king_side in initial["state"]["castling_rights"]
        ),
        en_passant_target=square(initial["state"]["en_passant_target"]),
    )
    for expected in observations:
        action = expected["action"]
        now[0] = action.get("time_ns", 0)
        result = None
        if action["op"] == "cast":
            result = game.cast(
                Side(action["side"]),
                action["actor_id"],
                action["ability_id"],
                square(action["to"]),
                destination=square(action.get("destination")),
                borrowed=action.get("borrowed", False),
            )
        elif action["op"] == "move":
            result = game.move(Side(action["side"]), action["actor_id"], square(action["to"]))
        elif action["op"] == "end_turn":
            result = game.end_turn(Side(action["side"]))
        context = f"{scenario}/{expected['name']}/turn{expected['state']['turn_number']}"
        if result is not None:
            assert result.accepted == expected["accepted"], context
            assert result.code == expected["code"], context
        actual = projection(game.snapshot(), initial_side)
        if actual != expected["state"]:
            pytest.fail(context + "\n" + "\n".join(differences(actual, expected["state"])))
        frozen = game.snapshot()
        for query in expected["queries"]:
            readiness = game.ability_availability(
                frozen.active,
                query["actor_id"],
                query["ability_id"],
                borrowed=query["borrowed"],
            )
            assert readiness.code == query["code"], (context, query)
            targets = game.ability_targets(
                frozen.active, query["actor_id"], query["ability_id"], borrowed=query["borrowed"]
            )
            assert sorted(map(coordinates, targets)) == query["targets"], (context, query)
            for destination_query in query["destinations"]:
                destinations = game.ability_destinations(
                    frozen.active,
                    query["actor_id"],
                    query["ability_id"],
                    square(destination_query["target"]),
                    borrowed=query["borrowed"],
                )
                assert (
                    sorted(map(coordinates, destinations)) == destination_query["destinations"]
                ), (context, query)
        for query in expected["moves"]:
            targets = game.legal_moves(frozen.active, query["actor_id"])
            assert sorted(map(coordinates, targets)) == query["targets"], (context, query)
        assert game.snapshot() == frozen, f"Queries mutated state: {context}"
        now[0] += 1
        assert game.snapshot() == frozen, f"Snapshot advanced the clock: {context}"
        now[0] -= 1


def test_java_oracle_exercises_final_five_contracts():
    assert all(not str(row["code"]).startswith("JAVA_EXCEPTION") for row in ROWS)
    successful = {
        row["action"]["ability_id"]
        for row in ROWS
        if row["action"]["op"] == "cast" and row["accepted"] and row["action"].get("borrowed")
    }
    assert {
        "SPEAR",
        "DISPLACE",
        "ILLUSION",
        "BOX",
        "shiva.rebirth",
        "shiva.lotus",
        "strix.timeSkip",
        "sunwukong.shapeshift",
        "sunwukong.clone",
        "phoenix.rebirth",
        "supernova.pull",
        "supernova.shuffle",
        "EVOLVE",
        "SUMMON_YAGA",
        "CLOUD",
        "INVISIBILITY",
        "YARN",
        "HOOK",
        "LASER",
        "PLANT_MINE",
        "CHAIN_LIGHTNING",
        "MUD",
        "AMBUSH",
        "BOUNTY",
        "TELEPORT",
    } <= successful
    final = {name: observations[-1] for name, observations in SCENARIOS}
    revival = final["shiva_revival"]["state"]
    assert len(revival["final_five"]["creation"]["births"]) >= 3
    assert revival["economy"]["history"]
    assert any(
        row["code"] == "MOVE_ALREADY_USED"
        for row in ROWS
        if row["scenario"] == "illusion_group_moves"
    )
    decoy = final["copy_illusion_decoy"]["state"]["final_five"]["spells"]
    assert not decoy["borrowed"]
    skip = final["time_skip"]["state"]
    assert any(event["effect_type"] == "turnFlow.skipped" for event in skip["events"])
    assert final["final_five_timeout"]["state"]["outcome"]["finished"]
    assert any(
        row["action"]["op"] == "cast"
        and row["action"]["ability_id"] == "INVISIBILITY"
        and row["accepted"]
        for row in ROWS
        if row["scenario"] == "lotus_detection"
    )
    assert all(
        not entry["squares"]
        for row in ROWS
        for entry in row["state"]["revealed_squares"]
        if entry["kind"] == "ILLUSION"
    )
