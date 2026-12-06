import datetime

from google.protobuf import timestamp_pb2 as _timestamp_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class SubmitResultRequest(_message.Message):
    __slots__ = ("result",)
    RESULT_FIELD_NUMBER: _ClassVar[int]
    result: FinalResult
    def __init__(self, result: _Optional[_Union[FinalResult, _Mapping]] = ...) -> None: ...

class SubmitResultResponse(_message.Message):
    __slots__ = ("match_id", "status")
    class Status(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        STATUS_UNSPECIFIED: _ClassVar[SubmitResultResponse.Status]
        STORED: _ClassVar[SubmitResultResponse.Status]
        ALREADY_STORED: _ClassVar[SubmitResultResponse.Status]
    STATUS_UNSPECIFIED: SubmitResultResponse.Status
    STORED: SubmitResultResponse.Status
    ALREADY_STORED: SubmitResultResponse.Status
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    match_id: str
    status: SubmitResultResponse.Status
    def __init__(self, match_id: _Optional[str] = ..., status: _Optional[_Union[SubmitResultResponse.Status, str]] = ...) -> None: ...

class Participant(_message.Message):
    __slots__ = ("player_id", "side", "outcome")
    class Side(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        SIDE_UNSPECIFIED: _ClassVar[Participant.Side]
        WHITE: _ClassVar[Participant.Side]
        BLACK: _ClassVar[Participant.Side]
    SIDE_UNSPECIFIED: Participant.Side
    WHITE: Participant.Side
    BLACK: Participant.Side
    class Outcome(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        OUTCOME_UNSPECIFIED: _ClassVar[Participant.Outcome]
        WIN: _ClassVar[Participant.Outcome]
        LOSS: _ClassVar[Participant.Outcome]
        DRAW: _ClassVar[Participant.Outcome]
    OUTCOME_UNSPECIFIED: Participant.Outcome
    WIN: Participant.Outcome
    LOSS: Participant.Outcome
    DRAW: Participant.Outcome
    PLAYER_ID_FIELD_NUMBER: _ClassVar[int]
    SIDE_FIELD_NUMBER: _ClassVar[int]
    OUTCOME_FIELD_NUMBER: _ClassVar[int]
    player_id: str
    side: Participant.Side
    outcome: Participant.Outcome
    def __init__(self, player_id: _Optional[str] = ..., side: _Optional[_Union[Participant.Side, str]] = ..., outcome: _Optional[_Union[Participant.Outcome, str]] = ...) -> None: ...

class ClockSettings(_message.Message):
    __slots__ = ("initial_ms", "increment_ms")
    INITIAL_MS_FIELD_NUMBER: _ClassVar[int]
    INCREMENT_MS_FIELD_NUMBER: _ClassVar[int]
    initial_ms: int
    increment_ms: int
    def __init__(self, initial_ms: _Optional[int] = ..., increment_ms: _Optional[int] = ...) -> None: ...

class DraftAction(_message.Message):
    __slots__ = ("index", "side", "kind", "hero_id", "automatic", "elapsed_ns")
    class Kind(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        KIND_UNSPECIFIED: _ClassVar[DraftAction.Kind]
        BAN: _ClassVar[DraftAction.Kind]
        PICK: _ClassVar[DraftAction.Kind]
    KIND_UNSPECIFIED: DraftAction.Kind
    BAN: DraftAction.Kind
    PICK: DraftAction.Kind
    INDEX_FIELD_NUMBER: _ClassVar[int]
    SIDE_FIELD_NUMBER: _ClassVar[int]
    KIND_FIELD_NUMBER: _ClassVar[int]
    HERO_ID_FIELD_NUMBER: _ClassVar[int]
    AUTOMATIC_FIELD_NUMBER: _ClassVar[int]
    ELAPSED_NS_FIELD_NUMBER: _ClassVar[int]
    index: int
    side: Participant.Side
    kind: DraftAction.Kind
    hero_id: str
    automatic: bool
    elapsed_ns: int
    def __init__(self, index: _Optional[int] = ..., side: _Optional[_Union[Participant.Side, str]] = ..., kind: _Optional[_Union[DraftAction.Kind, str]] = ..., hero_id: _Optional[str] = ..., automatic: _Optional[bool] = ..., elapsed_ns: _Optional[int] = ...) -> None: ...

class Placement(_message.Message):
    __slots__ = ("hero_id", "x", "y")
    HERO_ID_FIELD_NUMBER: _ClassVar[int]
    X_FIELD_NUMBER: _ClassVar[int]
    Y_FIELD_NUMBER: _ClassVar[int]
    hero_id: str
    x: int
    y: int
    def __init__(self, hero_id: _Optional[str] = ..., x: _Optional[int] = ..., y: _Optional[int] = ...) -> None: ...

class Lineup(_message.Message):
    __slots__ = ("side", "heroes")
    SIDE_FIELD_NUMBER: _ClassVar[int]
    HEROES_FIELD_NUMBER: _ClassVar[int]
    side: Participant.Side
    heroes: _containers.RepeatedCompositeFieldContainer[Placement]
    def __init__(self, side: _Optional[_Union[Participant.Side, str]] = ..., heroes: _Optional[_Iterable[_Union[Placement, _Mapping]]] = ...) -> None: ...

class Draft(_message.Message):
    __slots__ = ("status", "unavailable_reason", "actions", "lineups")
    class Status(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        DRAFT_STATUS_UNSPECIFIED: _ClassVar[Draft.Status]
        COMPLETE: _ClassVar[Draft.Status]
        UNAVAILABLE: _ClassVar[Draft.Status]
    DRAFT_STATUS_UNSPECIFIED: Draft.Status
    COMPLETE: Draft.Status
    UNAVAILABLE: Draft.Status
    STATUS_FIELD_NUMBER: _ClassVar[int]
    UNAVAILABLE_REASON_FIELD_NUMBER: _ClassVar[int]
    ACTIONS_FIELD_NUMBER: _ClassVar[int]
    LINEUPS_FIELD_NUMBER: _ClassVar[int]
    status: Draft.Status
    unavailable_reason: str
    actions: _containers.RepeatedCompositeFieldContainer[DraftAction]
    lineups: _containers.RepeatedCompositeFieldContainer[Lineup]
    def __init__(self, status: _Optional[_Union[Draft.Status, str]] = ..., unavailable_reason: _Optional[str] = ..., actions: _Optional[_Iterable[_Union[DraftAction, _Mapping]]] = ..., lineups: _Optional[_Iterable[_Union[Lineup, _Mapping]]] = ...) -> None: ...

class FinalResult(_message.Message):
    __slots__ = ("match_id", "schema_version", "mode", "players", "winner", "reason", "started_at", "finished_at", "clock", "rules_version", "catalog_version", "balance_version", "draft")
    class Mode(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        MODE_UNSPECIFIED: _ClassVar[FinalResult.Mode]
        MOBA: _ClassVar[FinalResult.Mode]
    MODE_UNSPECIFIED: FinalResult.Mode
    MOBA: FinalResult.Mode
    class Reason(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
        __slots__ = ()
        REASON_UNSPECIFIED: _ClassVar[FinalResult.Reason]
        CHECKMATE: _ClassVar[FinalResult.Reason]
        RESIGNATION: _ClassVar[FinalResult.Reason]
        TIMEOUT: _ClassVar[FinalResult.Reason]
        STALEMATE: _ClassVar[FinalResult.Reason]
        INSUFFICIENT_MATERIAL: _ClassVar[FinalResult.Reason]
        FIVEFOLD_REPETITION: _ClassVar[FinalResult.Reason]
        SEVENTY_FIVE_MOVE_RULE: _ClassVar[FinalResult.Reason]
        TIMEOUT_DRAW: _ClassVar[FinalResult.Reason]
        RESIGNATION_DRAW: _ClassVar[FinalResult.Reason]
    REASON_UNSPECIFIED: FinalResult.Reason
    CHECKMATE: FinalResult.Reason
    RESIGNATION: FinalResult.Reason
    TIMEOUT: FinalResult.Reason
    STALEMATE: FinalResult.Reason
    INSUFFICIENT_MATERIAL: FinalResult.Reason
    FIVEFOLD_REPETITION: FinalResult.Reason
    SEVENTY_FIVE_MOVE_RULE: FinalResult.Reason
    TIMEOUT_DRAW: FinalResult.Reason
    RESIGNATION_DRAW: FinalResult.Reason
    MATCH_ID_FIELD_NUMBER: _ClassVar[int]
    SCHEMA_VERSION_FIELD_NUMBER: _ClassVar[int]
    MODE_FIELD_NUMBER: _ClassVar[int]
    PLAYERS_FIELD_NUMBER: _ClassVar[int]
    WINNER_FIELD_NUMBER: _ClassVar[int]
    REASON_FIELD_NUMBER: _ClassVar[int]
    STARTED_AT_FIELD_NUMBER: _ClassVar[int]
    FINISHED_AT_FIELD_NUMBER: _ClassVar[int]
    CLOCK_FIELD_NUMBER: _ClassVar[int]
    RULES_VERSION_FIELD_NUMBER: _ClassVar[int]
    CATALOG_VERSION_FIELD_NUMBER: _ClassVar[int]
    BALANCE_VERSION_FIELD_NUMBER: _ClassVar[int]
    DRAFT_FIELD_NUMBER: _ClassVar[int]
    match_id: str
    schema_version: int
    mode: FinalResult.Mode
    players: _containers.RepeatedCompositeFieldContainer[Participant]
    winner: Participant.Side
    reason: FinalResult.Reason
    started_at: _timestamp_pb2.Timestamp
    finished_at: _timestamp_pb2.Timestamp
    clock: ClockSettings
    rules_version: str
    catalog_version: str
    balance_version: str
    draft: Draft
    def __init__(self, match_id: _Optional[str] = ..., schema_version: _Optional[int] = ..., mode: _Optional[_Union[FinalResult.Mode, str]] = ..., players: _Optional[_Iterable[_Union[Participant, _Mapping]]] = ..., winner: _Optional[_Union[Participant.Side, str]] = ..., reason: _Optional[_Union[FinalResult.Reason, str]] = ..., started_at: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping]] = ..., finished_at: _Optional[_Union[datetime.datetime, _timestamp_pb2.Timestamp, _Mapping]] = ..., clock: _Optional[_Union[ClockSettings, _Mapping]] = ..., rules_version: _Optional[str] = ..., catalog_version: _Optional[str] = ..., balance_version: _Optional[str] = ..., draft: _Optional[_Union[Draft, _Mapping]] = ...) -> None: ...
