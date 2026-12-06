"""Полное сравнение адресных команд с независимым executable Java oracle."""

import json
from itertools import groupby
from pathlib import Path

import pytest
from test_final_five_java import test_final_five_match_executable_java as compare_commands

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/interactions_java_commands.ndjson"
ROWS = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines()]
SCENARIOS = [(name, list(rows)) for name, rows in groupby(ROWS, key=lambda row: row["scenario"])]


@pytest.mark.parametrize(("scenario", "observations"), SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_interactions_match_frozen_java(scenario, observations):
    compare_commands(scenario, observations)


def test_oracle_has_real_positive_branches_and_explicit_rejections():
    assert 12 <= len(SCENARIOS) <= 18
    assert all(not str(row["code"]).startswith("JAVA_EXCEPTION") for row in ROWS)
    successful = {
        row["action"]["ability_id"]
        for row in ROWS
        if row["accepted"] and row["action"].get("borrowed")
    }
    assert {"SWALLOW", "CLAY_POT", "leshy.forest", "phoenix.rebirth", "shiva.rebirth"} <= successful
    scenarios = dict(SCENARIOS)
    final = {name: rows[-1]["state"] for name, rows in SCENARIOS}
    assert any(
        e["effect_type"] == "legacy.counter_capture"
        for e in final["borrow_swallow_release"]["events"]
    )
    assert any(row["code"] == "POTTED" for row in scenarios["borrow_pot_blocks_capture"])
    forest_after_death = next(
        row for row in scenarios["borrow_forest_caster_death"] if row["name"] == "g8_g2"
    )["state"]
    copier = next(p for p in forest_after_death["pieces"] if p["hero_id"] == "GINSENG")
    assert copier["status"] == "CAPTURED"
    assert sum(t["source"] == copier["id"] for t in forest_after_death["leshy"]["trees"]) == 2
    assert any(
        e["effect_type"] == "legacy.mine_capture" for e in final["grapple_hostile_mine"]["events"]
    )
    for name in ("illusion_hostile_mud", "illusion_hostile_ambush"):
        contact = next(row for row in scenarios[name] if row["name"] in ("e4_f6", "e4_g5"))
        assert contact["accepted"]
        fake = next(p for p in contact["state"]["pieces"] if p["hero_id"] == "ILLUSION")
        assert fake["status"] == "BOARD"
        assert any(cell["square"] == fake["position"] for cell in contact["state"]["terrain"])
    assert any(
        pulse["kind"] == "DISCHARGE"
        for pulse in final["illusion_zeus_fake_hit"]["lightning"]["pulses"]
    )
    for name in ("charged_illusion_source_death", "charged_illusion_natural_expiry"):
        state = final[name]
        fake = next(p for p in state["pieces"] if p["hero_id"] == "ILLUSION")
        assert fake["status"] == "DISSOLVED"
        assert all(charge["target_id"] != fake["id"] for charge in state["lightning"]["charges"])
    changed = next(
        row for row in scenarios["borrow_phoenix_source_changed"] if row["action"].get("borrowed")
    )
    assert changed["accepted"]
    assert any(
        p["hero_id"] == "SUPERNOVA" and p["side"] == "BLACK" for p in changed["state"]["pieces"]
    )
    for name in ("borrow_phoenix_hatch", "borrow_phoenix_source_changed"):
        assert sum(p["hero_id"] == "SUPERNOVA" for p in final[name]["pieces"]) == 2
    births = [
        birth
        for _, birth in final["shiva_corpses_unique_between_casters"]["final_five"]["creation"][
            "births"
        ]
    ]
    assert len(births) == 2 and len({birth["corpse"] for birth in births}) == 2
    lotus = next(
        row for row in scenarios["lotus_mine_and_invisibility"] if row["name"] == "shiva.lotus"
    )
    detected = {
        (r["viewer"], r["kind"]) for r in lotus["state"]["revealed_squares"] if r["squares"]
    }
    assert {("WHITE", "MINE"), ("WHITE", "INVISIBILITY")} <= detected
    assert lotus["state"]["faun"]["invisible"] and lotus["state"]["mines"]["cells"]
    for kind, at in (("MINE", [4, 4]), ("INVISIBILITY", [4, 5])):
        assert at in next(
            r["squares"]
            for r in lotus["state"]["revealed_squares"]
            if r["viewer"] == "WHITE" and r["kind"] == kind
        )
    assert all(
        not r["squares"] for r in lotus["state"]["revealed_squares"] if r["kind"] == "ILLUSION"
    )
    skipped = final["skip_queued_wukong_expiry"]
    assert any(e["effect_type"] == "turnFlow.skipped" for e in skipped["events"])
    assert not skipped["final_five"]["wukong"]["forms"]
    assert skipped["active"] == "WHITE" and skipped["turn_number"] == 4
