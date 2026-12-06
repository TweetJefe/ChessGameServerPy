"""Повреждённый архив — отказ хранилища, а не исключение формы JSON из ticker."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from mobachess_core.draft.state import Action, Kind, Phase
from mobachess_core.state.models import Side
from mobachess_server.app import create_app
from mobachess_server.draft.domain import DraftTranscript
from mobachess_server.draft.local_store import LocalDraftTranscriptStore, document
from mobachess_server.result_delivery.domain import FinalMatchResult
from mobachess_server.settings import Settings
from support.draft import draft_join
from support.ws import until

CASES = [
    "empty_object",
    "array",
    "null",
    "string",
    "invalid_json",
    "unknown_field",
    *("missing_" + key for key in document(DraftTranscript(str(uuid4()), (), Phase.SELECTION, ()))),
    "match_null",
    "match_invalid",
    "match_other",
    "schema_bool",
    "schema_float",
    "schema_new",
    "catalog_version_list",
    "rules_version_null",
    "catalog_ids_string",
    "catalog_entry_number",
    "actions_object",
    "action_null",
    "action_missing_kind",
    "action_unknown_field",
    "index_bool",
    "index_float",
    "index_negative",
    "index_gap",
    "side_object",
    "side_unknown",
    "kind_bool",
    "kind_unknown",
    "hero_list",
    "automatic_int",
    "elapsed_bool",
    "elapsed_float",
    "elapsed_negative",
    "phase_null",
    "phase_object",
    "phase_unknown",
]


def transcript() -> DraftTranscript:
    return DraftTranscript(
        str(uuid4()),
        (Action(0, Side.WHITE, Kind.BAN, "PUDGE", False, 0),),
        Phase.SELECTION,
        ("PUDGE", "CUSTOM_герой"),
        catalog_version="custom-catalog-v2",
        rules_version="custom-rules-v3",
    )


def malformed(case: str, original: DraftTranscript) -> str:
    value = deepcopy(document(original))
    if case == "invalid_json":
        return "{"
    if case in ("empty_object", "array", "null", "string"):
        return json.dumps(
            {"empty_object": {}, "array": [], "null": None, "string": "archive"}[case]
        )
    if case.startswith("missing_"):
        del value[case.removeprefix("missing_")]
    elif case == "unknown_field":
        value["unexpected"] = 1
    else:
        top: dict[str, tuple[str, object]] = {
            "match_null": ("match_id", None),
            "match_invalid": ("match_id", "not-uuid"),
            "match_other": ("match_id", str(uuid4())),
            "schema_bool": ("schema_version", True),
            "schema_float": ("schema_version", 1.0),
            "schema_new": ("schema_version", 2),
            "catalog_version_list": ("catalog_version", []),
            "rules_version_null": ("rules_version", None),
            "catalog_ids_string": ("catalog_ids", "PUDGE"),
            "catalog_entry_number": ("catalog_ids", [4]),
            "actions_object": ("actions", {}),
            "phase_null": ("phase", None),
            "phase_object": ("phase", {}),
            "phase_unknown": ("phase", "UNKNOWN"),
        }
        if case in top:
            key, replacement = top[case]
            value[key] = replacement
        elif case == "action_null":
            value["actions"] = [None]
        elif case == "action_missing_kind":
            del value["actions"][0]["kind"]
        elif case == "action_unknown_field":
            value["actions"][0]["unexpected"] = 1
        else:
            fields: dict[str, tuple[str, object]] = {
                "index_bool": ("index", False),
                "index_float": ("index", 0.0),
                "index_negative": ("index", -1),
                "index_gap": ("index", 1),
                "side_object": ("side", {}),
                "side_unknown": ("side", "NEUTRAL"),
                "kind_bool": ("kind", True),
                "kind_unknown": ("kind", "MOVE"),
                "hero_list": ("hero", []),
                "automatic_int": ("automatic", 0),
                "elapsed_bool": ("elapsed_ns", False),
                "elapsed_float": ("elapsed_ns", 0.0),
                "elapsed_negative": ("elapsed_ns", -1),
            }
            key, replacement = fields[case]
            value["actions"][0][key] = replacement
    return json.dumps(value, ensure_ascii=False)


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("operation", ["save", "load"])
def test_malformed_archive_fails_with_value_error_and_is_not_overwritten(
    tmp_path: Path, case: str, operation: str
) -> None:
    store = LocalDraftTranscriptStore(tmp_path)
    original = transcript()
    path = tmp_path / f"{original.match_id}.json"
    broken = malformed(case, original)
    path.write_text(broken, encoding="utf-8")
    with pytest.raises(ValueError):
        if operation == "save":
            store.save(original)
        else:
            store.load(original.match_id)
    assert path.read_text(encoding="utf-8") == broken


def test_valid_catalog_metadata_chronology_and_existing_bytes_remain_unchanged(
    tmp_path: Path,
) -> None:
    store = LocalDraftTranscriptStore(tmp_path)
    initial = transcript()
    path = tmp_path / f"{initial.match_id}.json"
    # Existing valid whitespace and Unicode spelling need not be rewritten on an equal save.
    raw = json.dumps(document(initial), ensure_ascii=False, indent=3).encode("utf-8")
    path.write_bytes(raw)
    assert store.load(initial.match_id) == initial
    store.save(initial)
    assert path.read_bytes() == raw
    next_action = Action(1, Side.BLACK, Kind.PICK, "CUSTOM_герой", True, 80_123_456_789)
    updated = DraftTranscript(
        initial.match_id,
        (*initial.actions, next_action),
        Phase.PREPARATION,
        initial.catalog_ids,
        initial.catalog_version,
        initial.rules_version,
    )
    store.save(updated)
    assert store.load(initial.match_id) == updated
    assert json.loads(path.read_text(encoding="utf-8")) == document(updated)


class MemoryRooms:
    def save(self, state: dict[str, Any]) -> None:
        self.state = state

    def load(self) -> None:
        return None


class MemoryResults:
    def save(self, result: FinalMatchResult) -> None:
        pass


def test_live_runtime_tick_survives_corrupt_archive_and_resumes_after_repair(
    tmp_path: Path,
) -> None:
    now = [0]
    app = create_app(
        Settings(
            local_mode=True,
            game_setup="draft",
            tick_seconds=1,
            draft_directory=tmp_path / "drafts",
            result_directory=tmp_path / "results",
        ),
        store=MemoryResults(),
        clock=lambda: now[0],
    )
    runtime = app.state.runtime
    runtime.room_store = MemoryRooms()
    with (
        TestClient(app) as client,
        client.websocket_connect("/ws") as alice,
        client.websocket_connect("/ws") as bob,
    ):
        match, _, _ = draft_join(alice, bob)
        draft = runtime.rooms[match].draft
        before, version = draft.snapshot(), draft.version
        path = tmp_path / "drafts" / f"{match}.json"
        valid = path.read_bytes()
        path.write_text("{}", encoding="utf-8")
        now[0] = 80_000_000_000  # The failed candidate must attempt an automatic action + save.
        assert client.portal is not None
        client.portal.call(runtime.tick)
        assert draft.snapshot() == before and draft.version == version
        assert client.get("/health/ready").status_code == 503
        for socket in (alice, bob):
            assert until(socket, "StorageStatus")["payload"]["scope"] == "DRAFT"
        assert path.read_text(encoding="utf-8") == "{}"
        path.write_bytes(valid)
        client.portal.call(runtime.tick)
        assert client.get("/health/ready").status_code == 200
        assert draft.version == version + 1 and len(draft.snapshot().actions) == 1
        assert draft.snapshot().actions[0].automatic
        assert LocalDraftTranscriptStore(path.parent).load(match) == draft.transcript
