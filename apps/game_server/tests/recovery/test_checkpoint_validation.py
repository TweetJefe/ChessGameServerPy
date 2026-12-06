from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest
from mobachess_core.core.game import Game
from mobachess_core.draft.session import MatchDraft
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.state.models import GameMode, Position, Side
from mobachess_server.draft.domain import DraftTranscript
from mobachess_server.draft.service import DraftService
from mobachess_server.recovery.checkpoint import export_room, restore_room
from mobachess_server.recovery.store import RecoveryError
from mobachess_server.result_delivery.domain import FinalMatchResult
from mobachess_server.room.models import Room
from support.scenarios import illusion_game


class Transcripts:
    def save(self, transcript: DraftTranscript) -> None:
        pass

    def load(self, match_id: str) -> None:
        return None


def checkpoint() -> dict[str, Any]:
    game = Game(clock=lambda: 0)
    assert game.move(Side.WHITE, 9, Position(2, 0)).accepted
    assert game.resign(Side.WHITE).accepted
    room = Room(str(uuid4()), "alice", "bob", game, rules_scope="ordinary-v1")
    room.event_history.observe(game.snapshot())
    outcome = game.snapshot().outcome
    room.final_result = FinalMatchResult(
        room.id,
        "alice",
        "bob",
        "BLACK",
        outcome.reason or "UNKNOWN",
        "legacy timestamp",
        rules_scope=room.rules_scope,
    )
    return export_room(room, room.rules_scope)


def test_result_mismatch_is_rejected_even_before_local_result_saved() -> None:
    data = checkpoint()
    assert not data["locally_saved"]
    data["final_result"]["white_player"] = "mallory"
    with pytest.raises(RecoveryError):
        restore_room(data, Transcripts(), lambda: 0)


def test_history_high_water_cannot_hide_future_events() -> None:
    data = checkpoint()
    history = decode_value(data["history"])
    history["high_water"] = 10**9
    data["history"] = encode_value(history)
    with pytest.raises(RecoveryError):
        restore_room(data, Transcripts(), lambda: 0)


@pytest.mark.parametrize("saved", [False, True])
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("match_id", "bad"),
        ("match_id", str(uuid4())),
        ("white_player", "mallory"),
        ("black_player", "alice"),
        ("winner", "WHITE"),
        ("winner", None),
        ("winner", True),
        ("reason", "CHECKMATE"),
        ("reason", []),
        ("rules_scope", "other-v1"),
        ("rules_scope", False),
        ("schema_version", True),
        ("schema_version", 1.0),
        ("schema_version", 2),
        ("mode", True),
        ("mode", "unknown"),
        ("finished_at", ""),
        ("finished_at", None),
        ("draft_transcript", []),
    ],
)
def test_result_fields_fail_closed(field: str, value: Any, saved: bool) -> None:
    data = checkpoint()
    data["locally_saved"] = saved
    data["final_result"][field] = value
    with pytest.raises(RecoveryError):
        restore_room(data, Transcripts(), lambda: 0)


@pytest.mark.parametrize("result", [[], "bad", {}, {"unknown": True}])
def test_result_shape_fail_closed(result: Any) -> None:
    data = checkpoint()
    data["final_result"] = result
    with pytest.raises(RecoveryError):
        restore_room(data, Transcripts(), lambda: 0)


def test_result_requires_terminal_game_even_when_not_locally_saved() -> None:
    data = checkpoint()
    data["game"] = encode_value(Game(clock=lambda: 0).export_state())
    with pytest.raises(RecoveryError):
        restore_room(data, Transcripts(), lambda: 0)


def test_result_legacy_mode_default_is_valid_for_classic_game() -> None:
    data = checkpoint()
    game = Game(mode=GameMode.CLASSIC, clock=lambda: 0)
    assert game.resign(Side.WHITE).accepted
    data["game"] = encode_value(game.export_state())
    data["history"] = encode_value({"high_water": 0, "white": (), "black": ()})
    del data["final_result"]["mode"]
    restored = restore_room(data, Transcripts(), lambda: 0)
    assert restored.final_result is not None
    assert restored.final_result.mode == "MOBA"
    assert restored.final_result.finished_at == "legacy timestamp"


@pytest.mark.parametrize("value", [True, -1, 0.0, "0", None, 10**9])
def test_invalid_high_water(value: Any) -> None:
    data = checkpoint()
    data["history"]["value"]["$map"][0][1] = value
    with pytest.raises(RecoveryError):
        restore_room(data, Transcripts(), lambda: 0)


@pytest.mark.parametrize(
    "case",
    ["list", "entry", "duplicate", "descending", "foreign", "above_water", "limit", "fields"],
)
def test_history_sequence_validation(case: str) -> None:
    data = checkpoint()
    history = decode_value(data["history"])
    event = history["white"][0]
    if case == "list":
        history["white"] = list(history["white"])
    elif case == "entry":
        history["white"] = (None,)
    elif case == "duplicate":
        history["white"] = (event, event)
    elif case == "descending":
        history["white"] = tuple(reversed(history["white"])) + (event,)
    elif case == "foreign":
        history["white"] = (replace(event, id=10**8),)
    elif case == "above_water":
        history["high_water"] = 0
    elif case == "limit":
        history["white"] = (event,) * 129
    else:
        history["unknown"] = 0
    data["history"] = encode_value(history)
    with pytest.raises(RecoveryError):
        restore_room(data, Transcripts(), lambda: 0)


def identity_fixture() -> tuple[dict[str, Any], dict[str, Any], int]:
    data = checkpoint()
    identities = decode_value(data["identities"])
    event_id = decode_value(data["history"])["white"][0].id
    identities["observed"] = frozenset({1})
    identities["allocated"] = frozenset({100_001, 100_002})
    identities["aliases"][Side.WHITE] = {1: 100_001}
    identities["since"][Side.WHITE] = {1: 1}
    identities["event_views"][Side.WHITE] = {event_id: (100_002, 0, (("source", "100002"),))}
    return data, identities, event_id


@pytest.mark.parametrize(
    "case",
    [
        "observed_list",
        "observed_bool",
        "observed_missing",
        "allocated_list",
        "allocated_bool",
        "allocated_low",
        "allocated_high",
        "aliases_list",
        "aliases_string_side",
        "aliases_side_value",
        "alias_canonical",
        "alias_token",
        "alias_duplicate",
        "alias_bool",
        "since_missing",
        "since_bool",
        "since_zero",
        "since_future",
        "since_string_key",
        "event_id",
        "event_list",
        "event_width",
        "actor_bool",
        "actor_negative",
        "actor_unknown",
        "attributes_list",
        "attribute_pair",
        "attribute_value",
        "fields",
    ],
)
def test_identity_types_and_references_fail_closed(case: str) -> None:
    data, identities, event_id = identity_fixture()
    aliases, since, views = identities["aliases"], identities["since"], identities["event_views"]
    if case == "observed_list":
        identities["observed"] = [1]
    elif case == "observed_bool":
        identities["observed"] = frozenset({True})
    elif case == "observed_missing":
        identities["observed"] = frozenset({999})
    elif case == "allocated_list":
        identities["allocated"] = [100_001]
    elif case == "allocated_bool":
        identities["allocated"] = frozenset({True})
    elif case == "allocated_low":
        identities["allocated"] = frozenset({100_000})
    elif case == "allocated_high":
        identities["allocated"] = frozenset({2**31})
    elif case == "aliases_list":
        identities["aliases"] = []
    elif case == "aliases_string_side":
        identities["aliases"] = {"WHITE": {}, "BLACK": {}}
    elif case == "aliases_side_value":
        aliases[Side.BLACK] = []
    elif case == "alias_canonical":
        aliases[Side.WHITE] = {999: 100_001}
        since[Side.WHITE] = {999: 1}
    elif case == "alias_token":
        aliases[Side.WHITE] = {1: 100_003}
    elif case == "alias_duplicate":
        aliases[Side.BLACK] = {2: 100_001}
        since[Side.BLACK] = {2: 1}
    elif case == "alias_bool":
        aliases[Side.WHITE] = {True: 100_001}
    elif case == "since_missing":
        since[Side.WHITE] = {}
    elif case == "since_bool":
        since[Side.WHITE] = {1: True}
    elif case == "since_zero":
        since[Side.WHITE] = {1: 0}
    elif case == "since_future":
        since[Side.WHITE] = {1: 10**6}
    elif case == "since_string_key":
        since[Side.WHITE] = {"1": 1}
    elif case == "event_id":
        views[Side.WHITE] = {999: (None, None, ())}
    elif case == "event_list":
        views[Side.WHITE][event_id] = [None, None, ()]
    elif case == "event_width":
        views[Side.WHITE][event_id] = (None, ())
    elif case == "actor_bool":
        views[Side.WHITE][event_id] = (True, None, ())
    elif case == "actor_negative":
        views[Side.WHITE][event_id] = (-1, None, ())
    elif case == "actor_unknown":
        views[Side.WHITE][event_id] = (999, None, ())
    elif case == "attributes_list":
        views[Side.WHITE][event_id] = (None, None, [])
    elif case == "attribute_pair":
        views[Side.WHITE][event_id] = (None, None, (("source",),))
    elif case == "attribute_value":
        views[Side.WHITE][event_id] = (None, None, (("source", 1),))
    else:
        identities["unknown"] = None
    data["identities"] = encode_value(identities)
    with pytest.raises(RecoveryError):
        restore_room(data, Transcripts(), lambda: 0)


def test_retired_tokens_and_past_event_projection_are_preserved() -> None:
    data, identities, _ = identity_fixture()
    data["identities"] = encode_value(identities)
    # observed references an existing piece, not an active illusion. Cached event
    # uses a retired token, and 0 is an intentional hidden-identity sentinel.
    restored = restore_room(data, Transcripts(), lambda: 0)
    assert restored.identities.observed == {1}
    assert restored.identities.allocated == {100_001, 100_002}
    assert restored.identities.event_views == identities["event_views"]


def test_old_checkpoint_without_replay_and_filtered_past_events_restores() -> None:
    game = illusion_game()
    room = Room(str(uuid4()), "alice", "bob", game, rules_scope="final_five_demo-v1")
    room.identities.observe(game.snapshot())
    room.event_history.observe(game.snapshot())
    data = export_room(room, room.rules_scope)
    del data["replay"]
    restored = restore_room(data, Transcripts(), lambda: 0)
    assert restored.identities.aliases == room.identities.aliases
    assert restored.event_history == room.event_history


@pytest.mark.parametrize("case", ["valid", "history", "result"])
def test_draft_metadata_without_game(case: str) -> None:
    room = Room(str(uuid4()), "alice", "bob", None, rules_scope="draft-v1")
    room.draft = DraftService(room.id, MatchDraft(clock=lambda: 0), Transcripts())
    data = export_room(room, room.rules_scope)
    if case == "history":
        data["history"] = encode_value({"high_water": 1, "white": (), "black": ()})
    elif case == "result":
        data["final_result"] = checkpoint()["final_result"]
        data["final_result"]["match_id"] = room.id
    if case == "valid":
        assert restore_room(data, Transcripts(), lambda: 0).game is None
    else:
        with pytest.raises(RecoveryError):
            restore_room(data, Transcripts(), lambda: 0)
