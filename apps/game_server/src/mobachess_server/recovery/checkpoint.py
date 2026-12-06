"""Полное состояние комнаты; приватные данные не являются сетевым PlayerView."""

import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from typing import Any
from uuid import UUID

from mobachess_core.core.game import Game
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.recovery import GameState
from mobachess_core.replay.engine import ReplayRecorder

from mobachess_server.draft.ports import DraftTranscriptStore

from ..draft.domain import DraftTranscript
from ..draft.local_store import LocalDraftTranscriptStore, document
from ..draft.service import DraftService
from ..infrastructure.files import atomic_write_json
from ..match.identities import RecipientIdentities
from ..match.visibility import RecipientEventHistory
from ..room.models import Room
from .store import RecoveryError
from .validation import final_result, visibility_metadata


def export_room(room: "Room", rules_scope: str) -> dict[str, Any]:
    identities = room.identities
    return {
        "id": room.id,
        "white": room.white,
        "black": room.black,
        "rules_scope": rules_scope,
        "started_at": room.started_at,
        "clock_initial_ms": room.clock_initial_ms,
        "balance_version": room.balance_version,
        "replay": room.replay.export_state() if room.replay is not None else None,
        "game": encode_value(room.game.export_state()) if room.game is not None else None,
        "draft": encode_value(room.draft.export_state()) if room.draft is not None else None,
        "receipts": encode_value(room.receipts),
        "final_result": asdict(room.final_result) if room.final_result is not None else None,
        "locally_saved": room.locally_saved,
        "history": encode_value(
            {
                "high_water": room.event_history.high_water,
                "white": room.event_history.white,
                "black": room.event_history.black,
            }
        ),
        "identities": encode_value(
            {
                "observed": frozenset(identities.observed),
                "aliases": identities.aliases,
                "allocated": frozenset(identities.allocated),
                "since": identities.since,
                "event_views": identities.event_views,
            }
        ),
    }


def restore_room(
    data: dict[str, Any], draft_store: DraftTranscriptStore, clock: Callable[[], int]
) -> "Room":

    required = {
        "id",
        "white",
        "black",
        "rules_scope",
        "game",
        "draft",
        "receipts",
        "final_result",
        "locally_saved",
        "history",
        "identities",
    }
    optional = {"replay", "started_at", "clock_initial_ms", "balance_version"}
    if not required <= data.keys() or data.keys() - required - optional:
        raise RecoveryError("Unexpected room fields")
    started_at, initial_ms = data.get("started_at"), data.get("clock_initial_ms")
    balance = data.get("balance_version")
    if started_at is not None:
        if type(started_at) is not str:
            raise RecoveryError("Invalid match start time")
        try:
            timestamp = datetime.fromisoformat(started_at)
            if timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise ValueError("Missing timezone")
        except ValueError as error:
            raise RecoveryError("Invalid match start time") from error
    if initial_ms is not None and (type(initial_ms) is not int or initial_ms <= 0):
        raise RecoveryError("Invalid initial clock")
    if balance is not None and (type(balance) is not str or not balance or len(balance) > 128):
        raise RecoveryError("Invalid balance version")
    UUID(data["id"])
    if (
        not all(isinstance(data[k], str) and data[k] for k in ("white", "black", "rules_scope"))
        or data["white"] == data["black"]
        or type(data["locally_saved"]) is not bool
    ):
        raise RecoveryError("Invalid room identity")
    game_state = decode_value(data["game"]) if data["game"] is not None else None
    if game_state is not None and not isinstance(game_state, GameState):
        raise RecoveryError("Invalid game checkpoint")
    draft_data = decode_value(data["draft"]) if data["draft"] is not None else None
    if draft_data is not None and not isinstance(draft_data, dict):
        raise RecoveryError("Invalid draft checkpoint")
    draft = (
        DraftService.restore_state(draft_data, draft_store, clock=clock)
        if draft_data is not None
        else None
    )
    if draft is not None and draft.match_id != data["id"]:
        raise RecoveryError("Draft belongs to another room")
    if game_state is None and draft is None:
        raise RecoveryError("Room has no game or draft")
    try:
        receipts = decode_value(data["receipts"])
        history = decode_value(data["history"])
        identities = decode_value(data["identities"])
    except ValueError as error:
        raise RecoveryError("Cannot decode room metadata") from error
    if (
        not isinstance(receipts, dict)
        or not isinstance(history, dict)
        or not isinstance(identities, dict)
    ):
        raise RecoveryError("Invalid room metadata")
    for (player, request), (_, receipt) in receipts.items():
        UUID(request)
        if player not in (data["white"], data["black"]) or receipt.get("match_id") != data["id"]:
            raise RecoveryError("Invalid receipt owner")
    game = Game.restore_state(game_state, clock=clock) if game_state is not None else None
    snapshot = game.snapshot() if game is not None else None
    visibility_metadata(history, identities, snapshot)
    identities["observed"] = set(identities["observed"])
    identities["allocated"] = set(identities["allocated"])
    result = final_result(data["final_result"], data, snapshot)
    room = Room(
        id=data["id"],
        white=data["white"],
        black=data["black"],
        game=game,
        draft=draft,
        receipts=receipts,
        final_result=result,
        locally_saved=data["locally_saved"],
        event_history=RecipientEventHistory(**history),
        identities=RecipientIdentities(**identities),
        rules_scope=data["rules_scope"],
        started_at=started_at,
        clock_initial_ms=initial_ms,
        balance_version=balance,
    )
    replay_data = data.get("replay")
    if room.game is None:
        if replay_data is not None:
            raise RecoveryError("Draft room contains game replay")
    elif replay_data is None:
        # Older checkpoints contain no executable command history.
        room.replay = ReplayRecorder.begin(room.game, origin_kind="RECOVERED_CHECKPOINT")
    elif isinstance(replay_data, dict):
        room.replay = ReplayRecorder.restore_state(replay_data, room.game)
    else:
        raise RecoveryError("Invalid replay checkpoint")
    if room.locally_saved and (
        room.game is None or not room.game.snapshot().outcome.finished or result is None
    ):
        raise RecoveryError("Invalid completed room")
    return room


def reconcile_transcript(store: DraftTranscriptStore, transcript: DraftTranscript) -> None:
    """Checkpoint — источник подтверждённых действий, архив может содержать незавершённый tail."""
    if isinstance(store, LocalDraftTranscriptStore):
        path = store.directory / f"{transcript.match_id}.json"
        if path.exists():
            old = json.loads(path.read_text(encoding="utf-8"))
            committed = document(transcript)
            if (
                set(old) == set(committed)
                and all(
                    old[key] == committed[key]
                    for key in committed
                    if key not in {"actions", "phase"}
                )
                and old["actions"][: len(committed["actions"])] == committed["actions"]
            ):
                atomic_write_json(path, committed)
                return
    store.save(transcript)
