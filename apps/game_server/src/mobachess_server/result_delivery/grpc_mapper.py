"""Translate immutable local facts to the versioned RPC contract."""

from datetime import datetime
from typing import cast
from uuid import UUID

from google.protobuf.timestamp_pb2 import Timestamp
from mobachess_rpc.v1 import match_results_pb2 as pb

from .domain import DeliveryBlocked, FinalMatchResult


def _timestamp(value: str | None) -> Timestamp:
    if value is None:
        raise ValueError("Missing timestamp")
    # Timestamp.FromJsonString preserves nanoseconds, so precision cannot be lost
    # by datetime's microsecond parser before it is checked.
    parsed = Timestamp()
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.utcoffset() is None:
        raise ValueError("Timestamp requires an explicit offset")
    parsed.FromJsonString(value)
    if parsed.nanos % 1000:
        raise ValueError("Submicrosecond precision is unsupported")
    return parsed


def _nonempty(value: str | None) -> str:
    if not value or len(value) > 128 or any(c.isspace() for c in value):
        raise ValueError("Missing metadata")
    return value


def _unsigned(value: int, maximum: int = 2**63 - 1) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("Invalid unsigned integer")
    return value


def to_submit_request(result: FinalMatchResult) -> pb.SubmitResultRequest:
    """Block legacy/incomplete facts locally; never invent backend metadata."""
    try:
        return _map_result(result)
    except (ValueError, TypeError, OverflowError, AttributeError) as error:
        raise DeliveryBlocked("INVALID_LOCAL_RESULT") from error


def _map_result(result: FinalMatchResult) -> pb.SubmitResultRequest:
    match_id = str(UUID(result.match_id))
    white, black = str(UUID(result.white_player)), str(UUID(result.black_player))
    if white == black or result.schema_version != 1 or result.mode != "MOBA":
        raise ValueError("Invalid identity, schema or mode")
    reason = pb.FinalResult.Reason.Value(result.reason)
    if not reason:
        raise ValueError("Unspecified reason")
    winner = None if result.winner is None else pb.Participant.Side.Value(result.winner)
    decisive = result.reason in {"CHECKMATE", "RESIGNATION", "TIMEOUT"}
    if decisive != (winner is not None) or winner == pb.Participant.SIDE_UNSPECIFIED:
        raise ValueError("Winner contradicts reason")
    started, finished = _timestamp(result.started_at), _timestamp(result.finished_at)
    if (finished.seconds, finished.nanos) < (started.seconds, started.nanos):
        raise ValueError("Finish precedes start")
    if result.clock_initial_ms is None or result.clock_initial_ms <= 0:
        raise ValueError("Missing clock settings")
    message = pb.FinalResult(
        match_id=match_id,
        schema_version=1,
        mode=pb.FinalResult.MOBA,
        reason=result.reason,
        started_at=started,
        finished_at=finished,
        clock=pb.ClockSettings(
            initial_ms=_unsigned(result.clock_initial_ms),
            increment_ms=_unsigned(result.clock_increment_ms),
        ),
        rules_version=_nonempty(result.rules_version),
        catalog_version=_nonempty(result.catalog_version),
        balance_version=_nonempty(result.balance_version),
    )
    if winner is not None:
        message.winner = cast("pb.Participant.Side", winner)
    for player_id, player_side in ((white, pb.Participant.WHITE), (black, pb.Participant.BLACK)):
        outcome = (
            pb.Participant.DRAW
            if winner is None
            else pb.Participant.WIN
            if winner == player_side
            else pb.Participant.LOSS
        )
        message.players.add(player_id=player_id, side=player_side, outcome=outcome)
    draft = result.draft
    if draft is None:
        raise ValueError("Missing draft availability")
    if draft.status == "UNAVAILABLE":
        if (
            not draft.unavailable_reason
            or not draft.unavailable_reason.strip()
            or len(draft.unavailable_reason) > 512
            or draft.actions
            or draft.lineups
        ):
            raise ValueError("Invalid unavailable draft")
        message.draft.status = pb.Draft.UNAVAILABLE
        message.draft.unavailable_reason = draft.unavailable_reason
    elif draft.status == "COMPLETE":
        if (
            draft.unavailable_reason is not None
            or len(draft.actions) != 16
            or len(draft.lineups) != 2
        ):
            raise ValueError("Incomplete draft facts")
        message.draft.status = pb.Draft.COMPLETE
        for action in draft.actions:
            side = pb.Participant.Side.Value(action.side)
            kind = pb.DraftAction.Kind.Value(action.kind)
            if not side or not kind or type(action.automatic) is not bool:
                raise ValueError("Invalid draft action")
            message.draft.actions.add(
                index=_unsigned(action.index, 15),
                side=side,
                kind=kind,
                hero_id=_nonempty(action.hero_id),
                automatic=action.automatic,
                elapsed_ns=_unsigned(action.elapsed_ns),
            )
        sides: set[int] = set()
        for lineup in draft.lineups:
            side = pb.Participant.Side.Value(lineup.side)
            if not side or side in sides or len(lineup.heroes) != 5:
                raise ValueError("Invalid lineup")
            sides.add(side)
            mapped = message.draft.lineups.add(side=side)
            for hero in lineup.heroes:
                mapped.heroes.add(
                    hero_id=_nonempty(hero.hero_id), x=_unsigned(hero.x, 7), y=_unsigned(hero.y, 7)
                )
    else:
        raise ValueError("Unknown draft status")
    return pb.SubmitResultRequest(result=message)
