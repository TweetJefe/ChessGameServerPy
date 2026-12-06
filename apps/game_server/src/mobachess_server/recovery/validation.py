"""Validate persisted recipient metadata without reinterpreting past visibility."""

from typing import Any

from mobachess_core.state.models import GameEvent, GameMode, GameSnapshot, Side

from ..result_delivery.codec import result_from_dict
from ..result_delivery.domain import FinalMatchResult
from .store import RecoveryError


def final_result(
    value: Any, room: dict[str, Any], state: GameSnapshot | None
) -> FinalMatchResult | None:
    if value is None:
        return None
    required = {"match_id", "white_player", "black_player", "winner", "reason", "finished_at"}
    optional = {
        "mode",
        "schema_version",
        "rules_scope",
        "draft_transcript",
        "started_at",
        "clock_initial_ms",
        "clock_increment_ms",
        "rules_version",
        "catalog_version",
        "balance_version",
        "draft",
    }
    if (
        type(value) is not dict
        or not required <= value.keys()
        or value.keys() - required - optional
    ):
        raise RecoveryError("Invalid final result fields")
    if (
        any(type(value[key]) is not str or not value[key] for key in required - {"winner"})
        or (value["winner"] is not None and type(value["winner"]) is not str)
        or type(value.get("mode", "MOBA")) is not str
        or value.get("mode", "MOBA") not in {mode.value for mode in GameMode}
        or type(value.get("schema_version", 1)) is not int
        or value.get("schema_version", 1) != 1
        or type(value.get("rules_scope", "ordinary-pieces-v1")) is not str
        or (
            value.get("draft_transcript") is not None and type(value["draft_transcript"]) is not str
        )
    ):
        raise RecoveryError("Invalid final result types")
    cancellation = room.get("cancellation")
    draft_penalty = (
        state is None
        and type(cancellation) is dict
        and cancellation.get("reason") == "DRAFT_RESIGNED_PENALTY"
        and cancellation.get("player_side") in {"WHITE", "BLACK"}
    )
    if not draft_penalty and (state is None or not state.outcome.finished):
        raise RecoveryError("Final result requires a terminal game or draft penalty")
    winner: str | None
    reason: str | None
    if draft_penalty:
        assert isinstance(cancellation, dict)
        winner = "BLACK" if cancellation["player_side"] == "WHITE" else "WHITE"
        reason = "RESIGNATION"
    else:
        assert state is not None
        winner = state.outcome.winner.value if state.outcome.winner else None
        reason = state.outcome.reason
    if (
        value["match_id"] != room["id"]
        or value["white_player"] != room["white"]
        or value["black_player"] != room["black"]
        or value["winner"] != winner
        or value["reason"] != reason
        or value.get("rules_scope", "ordinary-pieces-v1") != room["rules_scope"]
    ):
        raise RecoveryError("Final result contradicts room or outcome")
    try:
        result = result_from_dict(value)
    except (ValueError, TypeError) as error:
        raise RecoveryError("Invalid final result") from error
    if draft_penalty and (
        result.draft is None
        or result.draft.status != "UNAVAILABLE"
        or result.draft.actions
        or result.draft.lineups
    ):
        raise RecoveryError("Draft penalty cannot contain completed draft facts")
    for field in ("started_at", "clock_initial_ms", "balance_version"):
        if room.get(field) is not None and getattr(result, field) != room[field]:
            raise RecoveryError("Final result contradicts immutable match metadata")
    return result


def visibility_metadata(history: Any, identities: Any, state: GameSnapshot | None) -> None:
    if type(history) is not dict or set(history) != {"high_water", "white", "black"}:
        raise RecoveryError("Invalid event history fields")
    events = {event.id for event in state.events} if state is not None else set()
    high_water = history["high_water"]
    if type(high_water) is not int or not 0 <= high_water <= max(events, default=0):
        raise RecoveryError("Invalid event history high water")
    for key in ("white", "black"):
        values = history[key]
        if type(values) is not tuple or len(values) > 128:
            raise RecoveryError("Invalid recipient event history")
        previous = 0
        for event in values:
            if (
                type(event) is not GameEvent
                or type(event.id) is not int
                or not previous < event.id <= high_water
                or event.id not in events
            ):
                raise RecoveryError("Invalid recipient event sequence")
            previous = event.id
    if type(identities) is not dict or set(identities) != {
        "observed",
        "allocated",
        "aliases",
        "since",
        "event_views",
    }:
        raise RecoveryError("Invalid identity fields")
    pieces = {piece.id for piece in state.pieces} if state is not None else set()
    for key in ("observed", "allocated"):
        values = identities[key]
        if type(values) not in (set, frozenset) or any(
            type(v) is not int or v <= 0 for v in values
        ):
            raise RecoveryError("Invalid identity set")
    if not identities["observed"] <= pieces or any(
        not 100_001 <= token <= 2**31 - 1 for token in identities["allocated"]
    ):
        raise RecoveryError("Invalid identity references")
    for key in ("aliases", "since", "event_views"):
        value = identities[key]
        if (
            type(value) is not dict
            or set(value) != set(Side)
            or any(type(side) is not Side for side in value)
            or any(type(item) is not dict for item in value.values())
        ):
            raise RecoveryError("Invalid recipient identity maps")
    tokens: set[int] = set()
    for side in Side:
        aliases, since = identities["aliases"][side], identities["since"][side]
        if set(aliases) != set(since) or any(type(key) is not int for key in since):
            raise RecoveryError("Alias epochs do not match aliases")
        for canonical, token in aliases.items():
            if (
                type(canonical) is not int
                or canonical not in pieces
                or type(token) is not int
                or token not in identities["allocated"]
                or token in pieces
                or token in tokens
                or type(since[canonical]) is not int
                or not 1 <= since[canonical] <= (state.turn_number if state else 0)
            ):
                raise RecoveryError("Invalid alias mapping")
            tokens.add(token)
        for event_id, view in identities["event_views"][side].items():
            if (
                type(event_id) is not int
                or event_id not in events
                or type(view) is not tuple
                or len(view) != 3
            ):
                raise RecoveryError("Invalid projected event")
            actor, target, attributes = view
            if any(
                value is not None
                and (
                    type(value) is not int
                    or value < 0
                    or (value != 0 and value not in pieces and value not in identities["allocated"])
                )
                for value in (actor, target)
            ):
                raise RecoveryError("Invalid projected event identity")
            if type(attributes) is not tuple or any(
                type(pair) is not tuple
                or len(pair) != 2
                or any(type(value) is not str for value in pair)
                for pair in attributes
            ):
                raise RecoveryError("Invalid projected event attributes")
