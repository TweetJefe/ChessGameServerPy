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
from mobachess_core.hero.izba.definition import BABA_YAGA
from mobachess_core.hero.izba.definition import definition as izba
from mobachess_core.hero.izba.rules import IzbaRules
from mobachess_core.hero.kikimora.definition import definition as kikimora
from mobachess_core.hero.kikimora.rules import KikimoraRules
from mobachess_core.hero.leshy.definition import definition as leshy
from mobachess_core.hero.leshy.mechanic import LESHY
from mobachess_core.hero.leshy.rules import LeshyRules
from mobachess_core.hero.lumeshard.definition import definition as lumeshard
from mobachess_core.hero.moleminer.definition import definition as moleminer
from mobachess_core.hero.moleminer.mines import MINES
from mobachess_core.hero.phoenix.definition import definition as phoenix
from mobachess_core.hero.phoenix.mechanic import PHOENIX
from mobachess_core.hero.phoenix.rules import PhoenixRules
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.supernova.definition import definition as supernova
from mobachess_core.hero.supernova.mechanic import SUPERNOVA, SupernovaState
from mobachess_core.hero.supernova.rules import SupernovaRules
from mobachess_core.hero.zeus.definition import definition as zeus
from mobachess_core.hero.zeus.lightning import LIGHTNING
from mobachess_core.hero.zeus.rules import ZeusRules
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonState
from mobachess_core.state.models import Body, GameMode, Piece, PieceStatus, Position, Side
from support.legacy_heroes import LEGACY_EBISU as EBISU

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/life_trio_java_commands.ndjson"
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
            "eggs": [[key, asdict(value)] for key, value in snapshot.mechanics.get(PHOENIX).eggs],
            "shells": [
                [key, asdict(value)] for key, value in snapshot.mechanics.get(PHOENIX).shells
            ],
            "origins": [list(value) for value in snapshot.mechanics.get(PHOENIX).origins],
        },
        "supernova": asdict(snapshot.mechanics.get(SUPERNOVA)),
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
def test_life_trio_match_executable_java(scenario, observations):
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
            faun(FaunRules(diamond_cast=False)),
            bolotnik(BolotnikRules(mud_cooldown=4, ultimate_captures=2, random_ambush=False)),
            moleminer(),
            izba(IzbaRules(1, 1) if custom else IzbaRules(lifetime_turns=3)),
            BABA_YAGA,
            leshy(
                LeshyRules(1, 1, 1, 1, 1)
                if custom
                else LeshyRules(vine_turns=3, ultimate_captures=1)
            ),
            # Зафиксированный Java-эталон предшествует КД пассивки после первого плейтеста.
            phoenix(
                PhoenixRules(1, 1, return_cooldown=0)
                if custom
                else PhoenixRules(1, 2, return_cooldown=0)
            ),
            supernova(SupernovaRules(1, 0, 2, 3, 2) if custom else SupernovaRules()),
        )
    )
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
        for query in expected["moves"]:
            targets = game.legal_moves(frozen.active, query["actor_id"])
            assert sorted(map(coordinates, targets)) == query["targets"], (context, query)
        assert game.snapshot() == frozen, f"Queries mutated state: {context}"
        now[0] += 1
        assert game.snapshot() == frozen, f"Snapshot advanced the clock: {context}"
        now[0] -= 1


def test_java_oracle_covers_lifecycle_and_reaction_order():
    final = {name: observations[-1] for name, observations in SCENARIOS}
    assert all(not str(row["code"]).startswith("JAVA_EXCEPTION") for row in ROWS)
    for name in ("izba_ultimate_maturity", "izba_black_maturity", "izba_death"):
        assert final[name]["state"]["summons"][0]["transformed"]
    for name in ("izba_replacement_IZBA", "izba_replacement_ARES", "izba_replacement_PUDGE"):
        state = final[name]["state"]
        assert len(state["summons"]) == 1
        assert sum(p["status"] == "REPLACED" for p in state["pieces"]) == 1
        assert not state["economy"]["history"]
    assert final["vine_king_rollback"]["code"] == "KING_IMMUNE"
    assert final["forest_mixed_expiry"]["state"]["leshy"]["trees"][0]["until"] == 0
    assert final["forest_source_death"]["state"]["leshy"]["trees"]
    hatch = final["phoenix_hatch_archbishop"]["state"]
    assert any(p["body"] == "ARCHBISHOP" and p["hero_id"] == "SUPERNOVA" for p in hatch["pieces"])
    assert hatch["phoenix"]["origins"] and not hatch["phoenix"]["eggs"]
    assert final["egg_captured"]["state"]["economy"]["black_halves"] == 6
    assert not final["egg_captured"]["state"]["phoenix"]["eggs"]
    assert not any(
        e["effect_type"] == "phoenix.return"
        for e in final["phoenix_mine_before_return"]["state"]["events"]
    )
    assert final["supernova_pull"]["code"] == "SUCCESS"
    assert final["supernova_shuffle"]["code"] == "SUCCESS"
    assert final["supernova_shuffle"]["state"]["supernova"]["random"] != 7654321
