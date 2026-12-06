"""Полное состояние комнаты; приватные данные не являются сетевым PlayerView."""

import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from time import monotonic_ns
from typing import Any
from uuid import UUID

from mobachess_core.core.game import Game
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.persistence.recovery import GameState
from mobachess_core.replay.engine import ReplayRecorder
from mobachess_core.state.models import Side

from mobachess_server.draft.ports import DraftTranscriptStore

from ..draft.domain import DraftTranscript
from ..draft.local_store import LocalDraftTranscriptStore, document
from ..draft.service import DraftService
from ..infrastructure.files import atomic_write_json
from ..match.identities import RecipientIdentities
from ..match.visibility import RecipientEventHistory
from ..room.models import DRAFT_RECONNECT_NS, DraftCancellation, Room
from .store import RecoveryError
from .validation import final_result, visibility_metadata


def export_room(
    room: "Room",
    rules_scope: str,
    now: int | None = None,
    *,
    encoders: dict[str, StateEncoder] | None = None,
) -> dict[str, Any]:
    now = monotonic_ns() if now is None else now

    def encode(value: object, scope: str) -> Any:
        if encoders is None:
            return encode_value(value)
        if scope not in encoders:
            encoders[scope] = StateEncoder()
        return encoders[scope].encode(value)

    identities = room.identities
    return {
        "id": room.id,
        "white": room.white,
        "black": room.black,
        "rules_scope": rules_scope,
        "cancellation": None
        if room.cancellation is None
        else {
            "reason": room.cancellation.reason,
            "player_side": room.cancellation.player_side.value,
            "version": room.cancellation.version,
        },
        "reconnect_remaining_ns": {
            side.value: max(0, deadline - now)
            for side, deadline in room.reconnect_deadlines.items()
        },
        "started_at": room.started_at,
        "clock_initial_ms": room.clock_initial_ms,
        "balance_version": room.balance_version,
        "player_names": dict(room.player_names),
        "replay": room.replay.export_state(shared=encoders is not None)
        if room.replay is not None
        else None,
        "game": encode(room.game.export_state(), "game") if room.game is not None else None,
        "draft": encode(room.draft.export_state(), "draft") if room.draft is not None else None,
        "receipts": encode(room.receipts, "receipts"),
        "final_result": asdict(room.final_result) if room.final_result is not None else None,
        "locally_saved": room.locally_saved,
        "history": encode(
            {
                "high_water": room.event_history.high_water,
                "white": room.event_history.white,
                "black": room.event_history.black,
            },
            "history",
        ),
        "identities": encode(
            {
                "observed": frozenset(identities.observed),
                "aliases": identities.aliases,
                "allocated": frozenset(identities.allocated),
                "since": identities.since,
                "event_views": identities.event_views,
            },
            "identities",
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
    optional = {
        "replay",
        "started_at",
        "clock_initial_ms",
        "balance_version",
        "cancellation",
        "reconnect_remaining_ns",
        "player_names",
    }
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
    names = data.get("player_names", {})
    if type(names) is not dict or any(
        player not in (data["white"], data["black"])
        or type(name) is not str
        or not name
        or len(name) > 128
        for player, name in names.items()
    ):
        raise RecoveryError("Invalid player names")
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
        player_names=dict(names),
    )
    cancellation = data.get("cancellation")
    if cancellation is not None:
        if (
            type(cancellation) is not dict
            or set(cancellation) != {"reason", "player_side", "version"}
            or cancellation["reason"]
            not in {"DRAFT_RESIGNED", "DRAFT_RESIGNED_PENALTY", "RECONNECT_TIMEOUT"}
            or cancellation["player_side"] not in {"WHITE", "BLACK"}
            or type(cancellation["version"]) is not int
            or draft is None
            or game is not None
            or cancellation["version"] != draft.version + 1
            or (cancellation["reason"] == "DRAFT_RESIGNED_PENALTY" and result is None)
        ):
            raise RecoveryError("Invalid draft cancellation")
        room.cancellation = DraftCancellation(
            cancellation["reason"], Side(cancellation["player_side"]), cancellation["version"]
        )
    remaining = data.get("reconnect_remaining_ns", {})
    if (
        type(remaining) is not dict
        or any(
            key not in {"WHITE", "BLACK"}
            or type(value) is not int
            or not 0 <= value <= DRAFT_RECONNECT_NS
            for key, value in remaining.items()
        )
        or (remaining and (game is not None or room.cancellation is not None))
    ):
        raise RecoveryError("Invalid draft reconnect state")
    if game is None and room.cancellation is None:
        # Process downtime does not consume grace. Every restored participant
        # must reattach; an already disconnected side keeps its saved remainder.
        now = clock()
        room.reconnect_deadlines = {
            side: now + remaining.get(side.value, DRAFT_RECONNECT_NS) for side in Side
        }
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
        result is None
        or (
            room.cancellation is None
            and (room.game is None or not room.game.snapshot().outcome.finished)
        )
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
