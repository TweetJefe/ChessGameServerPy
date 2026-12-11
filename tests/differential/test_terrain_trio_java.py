"""Independent differential replay of observations emitted by the real Java engine.

Only representation differences are normalized: nullable ongoing reason, position
objects and event field names. Piece IDs and event order remain unchanged.
"""

import json
from dataclasses import asdict
from itertools import groupby
from pathlib import Path

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.income import TURN_INCOME, TurnIncomeRules
from mobachess_core.economy.rules import ECONOMY_RULES, LEGACY_ECONOMY
from mobachess_core.hero.ares.definition import definition as ares
from mobachess_core.hero.ares.rules import AresRules
from mobachess_core.hero.bolotnik.definition import definition as bolotnik
from mobachess_core.hero.bolotnik.rules import BolotnikRules
from mobachess_core.hero.bolotnik.terrain import TERRAIN
from mobachess_core.hero.bountycrow.definition import definition as crow
from mobachess_core.hero.bountycrow.rules import BountyCrowRules
from mobachess_core.hero.chronomlin.definition import definition as chronomlin
from mobachess_core.hero.faun.definition import definition as faun
from mobachess_core.hero.faun.mechanic import FAUN
from mobachess_core.hero.faun.rules import FaunRules
from mobachess_core.hero.kikimora.definition import definition as kikimora
from mobachess_core.hero.kikimora.rules import KikimoraRules
from mobachess_core.hero.lumeshard.definition import definition as lumeshard
from mobachess_core.hero.moleminer.definition import definition as moleminer
from mobachess_core.hero.moleminer.mines import MINES
from mobachess_core.hero.moleminer.rules import MoleminerRules
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.zeus.definition import definition as zeus
from mobachess_core.hero.zeus.lightning import LIGHTNING
from mobachess_core.hero.zeus.rules import ZeusRules
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonState
from mobachess_core.state.models import Body, GameMode, Piece, PieceStatus, Position, Side
from support.legacy_heroes import LEGACY_EBISU as EBISU

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/terrain_trio_java_commands.ndjson"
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
            }
        )
    return {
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
def test_terrain_trio_match_executable_java(scenario, observations):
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
        )
        for p in initial["state"]["pieces"]
    )
    custom = initial["action"]["rules_profile"] == "custom"
    registry = HeroRegistry(
        (
            EBISU,
            lumeshard(),
            crow(BountyCrowRules(bounty_cooldown=3)),
            ares(AresRules(spear_cooldown=3, stun_on_ground_collision=False)),
            zeus(ZeusRules(lightning_cooldown=1, permanent_charges=False)),
            chronomlin(),
            kikimora(KikimoraRules(yarn_cooldown=3, adjacent_yarn=False)),
            faun(
                FaunRules(1, 1, 1, 1, diamond_cast=False)
                if custom
                else FaunRules(diamond_cast=False)
            ),
            bolotnik(
                BolotnikRules(1, 1, 1, random_ambush=False)
                if custom
                else BolotnikRules(mud_cooldown=4, ultimate_captures=2, random_ambush=False)
            ),
            moleminer(MoleminerRules(1, 1) if custom else MoleminerRules()),
        )
    )
    # The frozen Java baseline predates periodic income.
    game = Game.from_pieces(
        pieces,
        registry=registry,
        mechanics=MechanicStates()
        .with_state(TURN_INCOME, TurnIncomeRules(enabled=False))
        .with_state(ECONOMY_RULES, LEGACY_ECONOMY)
        .with_state(SUMMONS, SummonState(True, 1234567)),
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
            )
        elif action["op"] == "move":
            result = game.move(Side(action["side"]), action["actor_id"], square(action["to"]))
        elif action["op"] == "end_turn":
            result = game.end_turn(Side(action["side"]))
        context = f"{scenario}/{expected['name']}"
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
            )
            assert readiness.code == query["code"], (context, query)
            targets = game.ability_targets(frozen.active, query["actor_id"], query["ability_id"])
            assert sorted(map(coordinates, targets)) == query["targets"], (context, query)
        assert game.snapshot() == frozen, f"Queries mutated state: {context}"
        now[0] += 1
        assert game.snapshot() == frozen, f"Snapshot advanced the clock: {context}"
        now[0] -= 1


def test_java_oracle_covers_actual_reactions_and_rejection_priorities():
    final = {name: observations[-1] for name, observations in SCENARIOS}
    assert final["mine_entry"]["code"] == "SUCCESS"
    assert len(final["mine_entry"]["state"]["mines"]["triggers"]) == 1
    assert len(final["mine_persists_after_owner_death"]["state"]["mines"]["triggers"]) == 1
    assert final["mine_king_rollback"]["code"] == "KING_IMMUNE"
    assert final["ambush_king_rollback"]["code"] == "KING_IMMUNE"
    assert final["blast_king_rollback"]["code"] == "KING_IMMUNE"
    assert final["mud_restricts_pudge_hook"]["code"] == "MUD_BLOCKED"
    assert final["mud_restricts_chronomlin"]["code"] == "MUD_BLOCKED"
    assert final["mine_replant_occupied"]["code"] == "TERRAIN_OCCUPIED"
    assert final["cloud_survives_caster_death"]["state"]["faun"]["clouds"]
    for name in (name for name in final if name.startswith("invisible_target_")):
        assert final[name]["code"] == "TARGET_INVISIBLE"
    for name in (name for name in final if name.startswith("blast_seeded_")):
        state = final[name]["state"]
        assert final[name]["code"] == "SUCCESS"
        assert state["mines"]["blasts"][0]["size"] == 1
        assert state["random_state"] == 1234567
        assert any(
            p["hero_id"] == "MOLEMINER" and p["status"] == "DESTROYED" for p in state["pieces"]
        )
    assert all(not str(row["code"]).startswith("JAVA_EXCEPTION") for row in ROWS)
