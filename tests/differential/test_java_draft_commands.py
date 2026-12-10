"""New MatchDraft states and ordered transcript, observed from Java 86d2dba."""

import json
from pathlib import Path

import pytest
from mobachess_core.draft.session import MatchDraft
from mobachess_core.draft.state import LEGACY_DRAFT_RULES
from mobachess_core.state.models import Position, Side

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/java_draft_commands.ndjson"
OBSERVATIONS = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8-sig").splitlines()]
SCENARIOS = tuple(dict.fromkeys(row["scenario"] for row in OBSERVATIONS))


def assignments(values):
    return [{"row": p.row, "column": p.column, "hero": hero} for p, hero in sorted(values.items())]


def state(draft):
    s = draft.snapshot()
    return {
        "phase": s.phase.value,
        "step": s.step,
        "expected": None
        if s.expected is None
        else {"side": s.expected.side.value, "kind": s.expected.kind.value},
        "bans": list(s.bans),
        "rosters": {side.value: list(heroes) for side, heroes in s.rosters.items()},
        "reserve_ns": {side.value: ns for side, ns in s.reserve_ns.items()},
        "action_ns": s.action_ns,
        "preparation_ns": s.preparation_ns,
        "assignments": assignments(s.assignments),
        "actions": [
            {
                "index": a.index,
                "side": a.side.value,
                "kind": a.kind.value,
                "hero": a.hero,
                "automatic": a.automatic,
                "elapsed_ns": a.elapsed_ns,
            }
            for a in s.actions
        ],
        "catalog": list(s.catalog.heroes),
        "available": list(draft.available_heroes()),
        "placement_targets": {
            side.value: {
                hero: [[p.row, p.column] for p in draft.placement_targets(side, hero)]
                for hero in s.catalog.heroes
            }
            for side in Side
        },
    }


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_legacy_match_draft_matches_java(scenario, monkeypatch):
    # Frozen Java fixtures describe the historical 15-second preparation contract.
    # The current 60-second default is checked separately by core and online tests.
    monkeypatch.setattr("mobachess_core.draft.session.PREPARATION_NS", 15_000_000_000)
    now = [0]
    draft = None
    retained = []
    for observation in (row for row in OBSERVATIONS if row["scenario"] == scenario):
        now[0] = observation["time_ns"]
        command = observation["command"]
        op = command["op"]
        code = completed = None
        if op == "reset":
            draft = MatchDraft(clock=lambda: now[0], rules_version=LEGACY_DRAFT_RULES)
        elif op == "tick":
            draft.tick()
        elif op in ("ban", "pick"):
            result = getattr(draft, op)(Side(command["side"]), command["hero"])
            code = result.code
            assert result.accepted == (observation["code"] == "SUCCESS"), observation["name"]
        elif op == "place":
            result = draft.place(
                Side(command["side"]), command["hero"], Position(command["row"], command["column"])
            )
            code = result.code
            assert result.accepted == (observation["code"] == "SUCCESS"), observation["name"]
        elif op == "clear":
            result = draft.clear_placement(Side(command["side"]), command["hero"])
            code = result.code
            assert result.accepted == (observation["code"] == "SUCCESS"), observation["name"]
        elif op == "completed":
            try:
                final = draft.completed_draft()
                # Legacy Java export orders bans by side rounds; ban membership is semantic
                # here. The actual chronology is compared exactly in state.actions above.
                completed = {
                    "bans": sorted(final.bans),
                    "rosters": {side.value: list(heroes) for side, heroes in final.rosters.items()},
                    "assignments": assignments(final.assignments),
                }
                code = "SUCCESS"
            except ValueError:
                code = "NOT_COMPLETE"
        else:
            raise AssertionError(f"Unsupported oracle operation: {op}")
        assert code == observation["code"], observation["name"]
        assert completed == observation["completed"], observation["name"]
        assert state(draft) == observation["state"], observation["name"]
        for snapshot, original_actions in retained:
            assert snapshot.actions == original_actions, (
                f"mutated historical snapshot: {observation['name']}"
            )
        snap = draft.snapshot()
        retained.append((snap, snap.actions))
        now[0] += 1
        assert draft.snapshot() == snap, f"impure snapshot: {observation['name']}"
        now[0] -= 1
