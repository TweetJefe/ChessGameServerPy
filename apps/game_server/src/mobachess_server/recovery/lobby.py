"""Restore recent lobby replies; unmatched searches require a live connection."""

from collections import OrderedDict
from typing import Any

from mobachess_core.persistence.codec import decode_value

from .store import RecoveryError

type LobbyKey = tuple[str, str]
type LobbyReply = tuple[str, dict[str, Any]]


def restore_lobby(
    checkpoint: dict[str, Any], bindings: dict[str, str], limit: int, *, previous_players: set[str]
) -> tuple[OrderedDict[LobbyKey, LobbyReply], dict[str, set[str]]]:
    decoded = decode_value(checkpoint["lobby_receipts"])
    if not isinstance(decoded, dict):
        raise RecoveryError("Invalid lobby receipts")
    replies: OrderedDict[LobbyKey, LobbyReply] = OrderedDict()
    for key, entry in decoded.items():
        if (
            type(key) is not tuple
            or len(key) != 2
            or not all(isinstance(part, str) for part in key)
            or type(entry) is not tuple
            or len(entry) != 2
            or not isinstance(entry[0], str)
            or not isinstance(entry[1], dict)
            or entry[1].get("request_id") != key[1]
            or not isinstance(entry[1].get("payload"), dict)
        ):
            raise RecoveryError("Invalid lobby receipt")
        if entry[1]["payload"].get("code") != "LOCAL_STORAGE_UNAVAILABLE":
            replies[key] = entry

    waiting: set[LobbyKey] = set()
    if "waiting_requests" in checkpoint:
        keys = checkpoint["waiting_requests"]
        if not isinstance(keys, list):
            raise RecoveryError("Invalid waiting requests")
        for pair in keys:
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not all(type(v) is str for v in pair)
            ):
                raise RecoveryError("Invalid waiting request")
            key = pair[0], pair[1]
            if (
                key[0] in bindings
                or key not in replies
                or replies[key][1]["payload"].get("code") != "QUEUED"
            ):
                raise RecoveryError("Invalid waiting request owner or receipt")
            waiting.add(key)
    else:
        # For a returning player the old format cannot distinguish the matched
        # join from a rematch request. A fresh request ID disambiguates it.
        closed = previous_players | set(bindings)
        for key in reversed(list(replies)):
            code = replies[key][1]["payload"].get("code")
            if code == "QUEUE_LEFT":
                closed.add(key[0])
            elif code == "QUEUED" and key[0] not in closed:
                waiting.add(key)

    while len(replies) > limit:
        replies.popitem(last=False)
    open_requests: dict[str, set[str]] = {}
    for player, request_id in waiting.intersection(replies):
        open_requests.setdefault(player, set()).add(request_id)
    return replies, open_requests
