import asyncio
import json
import logging
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from time import monotonic_ns
from typing import Any
from uuid import uuid4

from fastapi import WebSocket
from mobachess_core.core.game import Game
from mobachess_core.draft.session import MatchDraft
from mobachess_core.draft.state import Phase
from mobachess_core.mechanic.spells import SPELLS
from mobachess_core.persistence.codec import encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder
from mobachess_core.state.models import ActionResult, Body, Position, Side
from pydantic import ValidationError

from mobachess_server.draft.commands import DraftHero, PlaceHero
from mobachess_server.draft.ports import DraftTranscriptStore
from mobachess_server.match.commands import (
    AbilityQuery,
    BuyItem,
    CastAbility,
    DestroySight,
    ItemQuery,
    MovePiece,
    PieceQuery,
    UseItem,
)
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.matchmaking.commands import QueueJoin
from mobachess_server.recovery.ports import RoomStateStore
from mobachess_server.result_delivery.domain import (
    FinalMatchResult,
    ResultDraft,
    ResultDraftAction,
    ResultLineup,
    ResultPlacement,
)
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.result_delivery.ports import DurableResultStore

from ..connection.admission import Principal
from ..connection.protocol import Empty, Envelope, message
from ..connection.session import Connection
from ..draft.domain import DraftTranscript
from ..draft.local_store import LocalDraftTranscriptStore
from ..draft.service import DraftService
from ..draft.views import draft_view
from ..infrastructure.async_tasks import complete_before_cancel
from ..match.scenarios import create_game
from ..match.views import ViewerContext
from ..match.visibility import public_rejection
from ..recovery.checkpoint import export_room, reconcile_transcript, restore_room
from ..recovery.lobby import LobbyKey, LobbyReply, restore_lobby
from ..recovery.store import LocalRoomStateStore, RecoveryError, SharedCheckpoint
from ..settings import Settings
from .models import DRAFT_RECONNECT_NS, DraftCancellation, Room

logger = logging.getLogger(__name__)


class Runtime:
    """Один последовательный контур первого процесса, без ожидания сети под lock."""

    def __init__(
        self,
        settings: Settings,
        store: DurableResultStore,
        clock: Callable[[], int] | None = None,
        draft_store: DraftTranscriptStore | None = None,
        room_store: RoomStateStore | None = None,
        delivery_enabled: bool = False,
    ) -> None:
        self.settings = settings
        self.store = store
        self.delivery_enabled = delivery_enabled
        self.clock = clock
        self.draft_store = draft_store or LocalDraftTranscriptStore(settings.draft_directory)
        self.room_store = room_store or LocalRoomStateStore(settings.room_directory)
        self.recovery_pending = False
        self.lock = asyncio.Lock()
        self.connections: dict[str, Connection] = {}
        self.queue: OrderedDict[str, None] = OrderedDict()
        self._open_search_requests: dict[str, set[str]] = {}
        self.rooms: dict[str, Room] = {}
        self.player_rooms: dict[str, str] = {}
        self.draft_leavers: set[str] = set()
        self.lobby_receipts: OrderedDict[LobbyKey, LobbyReply] = OrderedDict()
        self._published_finals: set[str] = set()
        self._staged_finals: set[str] = set()
        self._pending_transitions: dict[Connection, list[dict[str, Any]]] = {}
        self.views = PlayerViewBuilder()
        self._checkpoint_encoders: dict[str, dict[str, StateEncoder]] = {}
        self._terminal_checkpoints: dict[str, tuple[Room, dict[str, Any]]] = {}
        self.storage_healthy = True

    def active_match_id(self, player: str) -> str | None:
        room_id = self.player_rooms.get(player)
        if room_id is None:
            return None
        room = self.rooms[room_id]
        return None if room.locally_saved or room.cancellation is not None else room_id

    def _export_checkpoint(self) -> dict[str, Any]:
        return SharedCheckpoint(
            {
                "rooms": [self._export_room_checkpoint(room) for room in self.rooms.values()],
                "player_rooms": dict(self.player_rooms),
                "draft_leavers": sorted(self.draft_leavers),
                "lobby_receipts": encode_value(dict(self.lobby_receipts)),
                "waiting_requests": [
                    [player, request_id]
                    for player, requests in self._open_search_requests.items()
                    for request_id in sorted(requests)
                ],
            }
        )

    def _export_room_checkpoint(self, room: Room) -> dict[str, Any]:
        # Terminal rooms still belong in every durable checkpoint. Reuse their
        # private read-only JSON until a command/publication changes that room.
        cached = self._terminal_checkpoints.get(room.id)
        if room.id in self._published_finals and cached is not None and cached[0] is room:
            return cached[1]
        checkpoint = export_room(
            room,
            self._rules_scope(room),
            (self.clock or monotonic_ns)(),
            encoders=self._checkpoint_encoders.setdefault(room.id, {}),
        )
        if room.id in self._published_finals:
            self._terminal_checkpoints[room.id] = (room, checkpoint)
        return checkpoint

    @complete_before_cancel
    async def restore(self) -> None:
        data = await asyncio.to_thread(self.room_store.load)
        if data is None:
            return
        try:
            required = {"rooms", "player_rooms", "lobby_receipts"}
            if not required <= data.keys() or data.keys() - required - {
                "waiting_requests",
                "draft_leavers",
            }:
                raise RecoveryError("Unexpected runtime checkpoint fields")
            rooms: dict[str, Room] = {}
            for room_data in data["rooms"]:
                room = restore_room(room_data, self.draft_store, self.clock or monotonic_ns)
                if room.id in rooms:
                    raise RecoveryError("Duplicate room")
                rooms[room.id] = room
            bindings = data["player_rooms"]
            if not isinstance(bindings, dict) or any(
                not isinstance(player, str)
                or room_id not in rooms
                or player not in (rooms[room_id].white, rooms[room_id].black)
                for player, room_id in bindings.items()
            ):
                raise RecoveryError("Invalid player room bindings")
            for room in rooms.values():
                if room.cancellation is None and (
                    room.game is None or not room.game.snapshot().outcome.finished
                ):
                    if any(bindings.get(player) != room.id for player in (room.white, room.black)):
                        raise RecoveryError("Active room is missing participant bindings")
            lobby = restore_lobby(
                data,
                bindings,
                self.settings.command_cache_size,
                previous_players={p for room in rooms.values() for p in (room.white, room.black)},
            )
            for room in rooms.values():
                if room.draft is not None:
                    transcript = room.draft.transcript or DraftTranscript.capture(
                        room.id, room.draft.snapshot()
                    )
                    await asyncio.to_thread(reconcile_transcript, self.draft_store, transcript)
            leavers = data.get("draft_leavers", [])
            if type(leavers) is not list or any(type(p) is not str or not p for p in leavers):
                raise RecoveryError("Invalid draft departure history")
            self.draft_leavers = set(leavers)
            self.rooms, self.player_rooms = rooms, dict(bindings)
            self._terminal_checkpoints.clear()
            self._checkpoint_encoders.clear()
            self._published_finals = {room.id for room in rooms.values() if room.locally_saved}
            self.lobby_receipts, self._open_search_requests = lobby
            self._refresh_storage_health()
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise RecoveryError("Cannot restore authoritative runtime") from error

    def _stage_messages(self) -> None:
        for connection in self.connections.values():
            connection.staged = []

    def _finish_messages(self, publish: bool) -> None:
        for connection in self.connections.values():
            pending, connection.staged = connection.staged or [], None
            if publish:
                for event in pending:
                    connection.enqueue(event)
            elif pending:
                # Ordinary snapshots are rebuilt on tick. These phase changes are emitted once.
                transitions = [
                    event
                    for event in pending
                    if event["type"] in {"MatchFound", "MatchStarted", "MatchCancelled"}
                    or (
                        event["type"] == "DraftSnapshot" and event["payload"]["phase"] == "COMPLETE"
                    )
                ]
                if transitions:
                    self._pending_transitions[connection] = transitions
        if publish:
            self._published_finals.update(self._staged_finals)
        self._staged_finals.clear()

    async def _write_checkpoint(self) -> None:
        state = self._export_checkpoint()
        await asyncio.to_thread(self.room_store.save, state)

    def _recovery_failed(self) -> None:
        self.recovery_pending = True
        self.storage_healthy = False
        self._finish_messages(False)
        for connection in self.connections.values():
            connection.enqueue(
                message(
                    "StorageStatus",
                    {
                        "storage": "UNAVAILABLE",
                        "scope": "ROOM_STATE",
                        "backend_confirmed": False,
                    },
                    match_id=self.player_rooms.get(connection.principal.player_id),
                )
            )

    async def _persist(self) -> bool:
        try:
            await self._write_checkpoint()
        except (OSError, ValueError, TypeError):
            logger.exception("Room checkpoint persistence failed")
            self._recovery_failed()
            return False
        self.recovery_pending = False
        self._refresh_storage_health()
        for connection, events in self._pending_transitions.items():
            if self.connections.get(connection.principal.player_id) is connection:
                for event in events:
                    connection.enqueue(event)
        self._pending_transitions.clear()
        return True

    @complete_before_cancel
    async def attach(
        self,
        principal: Principal,
        websocket: WebSocket,
    ) -> tuple[Connection, Connection | None]:
        async with self.lock:
            connection = Connection(
                principal,
                websocket,
                asyncio.Queue(self.settings.outgoing_queue_size),
            )
            old = self.connections.get(principal.player_id)
            self.connections[principal.player_id] = connection
            room_id = self.player_rooms.get(principal.player_id)
            if room_id is not None:
                room = self.rooms[room_id]
                username = getattr(principal, "username", None)
                if username:
                    room.player_names[principal.player_id] = username
                if room.game is None and room.cancellation is None:
                    # An expired grace cannot be reset by reconnecting before tick.
                    self._expire_draft(room)
                    if room.cancellation is None:
                        assert room.draft is not None
                        if room.reconnect_deadlines:
                            await room.draft.hold_clock()
                        room.reconnect_deadlines.pop(room.side(principal.player_id), None)
                    await self._persist()
            return connection, old

    @complete_before_cancel
    async def detach(self, connection: Connection) -> None:
        async with self.lock:
            player = connection.principal.player_id
            self._pending_transitions.pop(connection, None)
            if self.connections.get(player) is connection:
                self.connections.pop(player)
                self.queue.pop(player, None)
                room_id = self.player_rooms.get(player)
                if room_id is not None:
                    room = self.rooms[room_id]
                    if room.game is None and room.cancellation is None:
                        self._stage_messages()
                        assert room.draft is not None
                        try:
                            if room.reconnect_deadlines:
                                await room.draft.hold_clock()
                            else:
                                # Charge only the time before the first disconnect.
                                # A boundary may complete the aggregate, but Game
                                # cannot start while a participant is absent.
                                await room.draft.tick()
                        except (OSError, ValueError):
                            logger.exception(
                                "Draft disconnect clock sampling failed",
                                extra={"match_id": room.id},
                            )
                            self._draft_storage_error(room)
                        room.reconnect_deadlines[room.side(player)] = (
                            self.clock or monotonic_ns
                        )() + DRAFT_RECONNECT_NS
                        await self._publish(room)
                        if await self._persist():
                            self._finish_messages(True)

    def _emit(self, player: str, event: dict[str, Any]) -> None:
        if connection := self.connections.get(player):
            connection.enqueue(event)

    def _receipt(
        self, command: Envelope, accepted: bool, code: str, version: int | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"accepted": accepted, "code": code}
        if version is not None:
            payload["applied_version"] = version
        return message(
            "CommandResult",
            payload,
            request_id=command.request_id,
            match_id=command.match_id,
            state_version=version,
        )

    def _cancel_draft(self, room: Room, reason: str, side: Side) -> None:
        self._terminal_checkpoints.pop(room.id, None)
        if room.cancellation is None:
            room.cancellation = DraftCancellation(reason, side, room.version + 1)
            room.reconnect_deadlines.clear()

    def _expire_draft(self, room: Room) -> None:
        now = (self.clock or monotonic_ns)()
        expired = [
            (deadline, 0 if side is Side.WHITE else 1, side)
            for side, deadline in room.reconnect_deadlines.items()
            if now >= deadline
        ]
        if expired and room.cancellation is None:
            self._cancel_draft(room, "RECONNECT_TIMEOUT", min(expired)[2])

    def _publish_presence(self, room: Room) -> None:
        now = (self.clock or monotonic_ns)()
        for side in Side:
            deadline = room.reconnect_deadlines.get(side)
            payload = {
                "player_side": side.value,
                "connected": deadline is None,
                "reconnect_remaining_ms": (
                    None if deadline is None else max(0, deadline - now) // 1_000_000
                ),
            }
            for player in (room.white, room.black):
                self._emit(
                    player,
                    message("DraftPresence", payload, match_id=room.id, state_version=room.version),
                )

    async def _publish(self, room: Room) -> None:
        self._terminal_checkpoints.pop(room.id, None)
        if room.cancellation is not None:
            if room.final_result is not None and not await self._save_result(room):
                return
            for player in (room.white, room.black):
                if self.player_rooms.get(player) == room.id:
                    self._emit(
                        player,
                        message(
                            "MatchCancelled",
                            {
                                "reason": room.cancellation.reason,
                                "player_side": room.cancellation.player_side.value,
                            },
                            match_id=room.id,
                            state_version=room.version,
                        ),
                    )
            self._staged_finals.add(room.id)
            return
        game = room.game
        if game is None:
            self._publish_presence(room)
            assert room.draft is not None
            for player in (room.white, room.black):
                self._emit(
                    player,
                    message(
                        "DraftSnapshot",
                        {
                            **draft_view(room.draft, room.side(player)),
                            "resign_counts_as_loss": player in self.draft_leavers,
                            "player_names": self._player_names(room),
                        },
                        match_id=room.id,
                        state_version=room.draft.version,
                    ),
                )
            return
        state = game.snapshot()
        if state.outcome.finished and not room.locally_saved:
            if room.final_result is None:
                room.final_result = FinalMatchResult(
                    match_id=room.id,
                    white_player=room.white,
                    black_player=room.black,
                    winner=state.outcome.winner.value if state.outcome.winner else None,
                    reason=state.outcome.reason or "UNKNOWN",
                    rules_scope=self._rules_scope(room),
                    finished_at=datetime.now(UTC).isoformat(),
                    started_at=room.started_at,
                    clock_initial_ms=room.clock_initial_ms,
                    clock_increment_ms=0,
                    rules_version=(
                        room.draft.transcript.rules_version
                        if room.draft and room.draft.transcript
                        else None
                    ),
                    catalog_version=(
                        room.draft.transcript.catalog_version
                        if room.draft and room.draft.transcript
                        else None
                    ),
                    balance_version=room.balance_version,
                    draft_transcript=room.id if room.draft else None,
                    draft=self._result_draft(room),
                )
            self.draft_leavers.difference_update((room.white, room.black))
            if not await self._save_result(room):
                return
        self._refresh_storage_health()
        room.event_history.observe(state)
        room.identities.observe(state)
        delivery = await self._delivery_state(room.id) if room.locally_saved else None
        for player in (room.white, room.black):
            payload = self._game_view(room, player)
            payload["player_names"] = self._player_names(room)
            if delivery is not None:
                payload["result_storage"] = (
                    "BACKEND_CONFIRMED" if delivery == "CONFIRMED" else "LOCAL_ONLY"
                )
                payload["backend_confirmed"] = delivery == "CONFIRMED"
                if self.delivery_enabled:
                    payload["delivery_state"] = delivery
            if self.player_rooms.get(player) == room.id:
                self._emit(
                    player,
                    message("Snapshot", payload, match_id=room.id, state_version=state.version),
                )
        if room.locally_saved:
            self._staged_finals.add(room.id)

    @staticmethod
    def _player_names(room: Room) -> dict[str, str]:
        return {room.side(player).value: name for player, name in room.player_names.items()}

    async def _save_result(self, room: Room) -> bool:
        if room.locally_saved:
            return True
        assert room.final_result is not None
        await self._write_checkpoint()
        try:
            await asyncio.to_thread(self.store.save, room.final_result)
        except (OSError, ValueError):
            logger.exception("Local result persistence failed", extra={"match_id": room.id})
            self.storage_healthy = False
            for player in (room.white, room.black):
                self._emit(
                    player,
                    message(
                        "StorageStatus",
                        {
                            "storage": "UNAVAILABLE",
                            "backend_confirmed": False,
                        },
                        match_id=room.id,
                    ),
                )
            return False
        room.locally_saved = True
        return True

    def _game_view(self, room: Room, player: str) -> dict[str, Any]:
        game = room.game
        assert game is not None
        state = game.snapshot()
        payload = self.views.build(
            state,
            ViewerContext(player, room.side(player)),
            room.event_history.for_side(room.side(player)),
            room.identities,
            hero_definition=game.hero_definition,
            context=game.hero_context(),
        )
        pending_availability: list[tuple[dict[str, Any], tuple[int, str, bool]]] = []
        for piece_view in payload["pieces"]:
            definition = (
                game.hero_definition(piece_view["hero_id"])
                if piece_view["hero_id"] is not None
                else None
            )
            if definition is None:
                continue
            piece_view["hero_name"] = definition.display_name
            piece_view["abilities"] = []
            owned = piece_view["side"] == room.side(player).value
            entries = [(ability, False) for ability in definition.abilities]
            if owned:
                copied = dict(state.mechanics.get(SPELLS).borrowed).get(piece_view["id"])
                copied_definition = game.ability_definition(copied.ability_id) if copied else None
                if copied_definition is not None:
                    entries.append((copied_definition, True))
            for ability, borrowed in entries:
                ability_view = {
                    "id": ability.id,
                    "display_name": ability.display_name,
                    "selection": ability.selection,
                    "borrowed": borrowed,
                    "available": False,
                    "code": "WRONG_FIGURE_COLOR",
                }
                piece_view["abilities"].append(ability_view)
                if owned:
                    pending_availability.append(
                        (ability_view, (piece_view["id"], ability.id, borrowed))
                    )
        readiness = game.visible_ability_availability_batch(
            room.side(player), tuple(query for _, query in pending_availability)
        )
        for (ability_view, _), ready in zip(pending_availability, readiness, strict=True):
            ability_view["available"] = ready.accepted
            ability_view["code"] = ready.code
        if room.draft is not None:
            draft = room.draft.snapshot()
            payload["draft"] = {
                "bans": list(draft.bans),
                "rosters": {side.value: list(draft.rosters[side]) for side in Side},
                "assignments": [
                    {"hero_id": hero, "square": {"row": square.row, "column": square.column}}
                    for square, hero in sorted(draft.assignments.items())
                ],
            }
        return payload

    @staticmethod
    def _result_draft(room: Room) -> ResultDraft:
        transcript = room.draft.transcript if room.draft else None
        if room.draft is None or transcript is None or transcript.phase is not Phase.COMPLETE:
            return ResultDraft("UNAVAILABLE", "Complete historical draft is unavailable")
        snapshot = room.draft.snapshot()
        assignments = {hero: square for square, hero in snapshot.assignments.items()}
        return ResultDraft(
            "COMPLETE",
            actions=tuple(
                ResultDraftAction(
                    a.index, a.side.value, a.kind.value, a.hero, a.automatic, a.elapsed_ns
                )
                for a in transcript.actions
            ),
            lineups=tuple(
                ResultLineup(
                    side.value,
                    tuple(
                        ResultPlacement(hero, assignments[hero].column, assignments[hero].row)
                        for hero in snapshot.rosters[side]
                    ),
                )
                for side in Side
            ),
        )

    async def _delivery_state(self, match_id: str) -> str:
        if isinstance(self.store, LocalResultStore):
            return await asyncio.to_thread(self.store.status, match_id)
        return "LOCAL_ONLY"

    async def delivery_status(self, result: FinalMatchResult, state: str) -> None:
        """The worker calls this only after recording the delivery state durably."""
        async with self.lock:
            event = message(
                "StorageStatus",
                {
                    "storage": "BACKEND_CONFIRMED" if state == "CONFIRMED" else "LOCAL_ONLY",
                    "backend_confirmed": state == "CONFIRMED",
                    "delivery_state": state,
                },
                match_id=result.match_id,
            )
            for player in (result.white_player, result.black_player):
                self._emit(player, event)

    def _rules_scope(self, room: Room) -> str:
        return room.rules_scope or (
            "draft-v1" if room.draft is not None else f"{self.settings.game_setup}-v1"
        )

    def _refresh_storage_health(self) -> None:
        self.storage_healthy = not self.recovery_pending and all(
            not candidate.draft_storage_failed
            and (candidate.final_result is None or candidate.locally_saved)
            and (
                candidate.game is None
                or not candidate.game.snapshot().outcome.finished
                or candidate.locally_saved
            )
            for candidate in self.rooms.values()
        )

    def _match_started(self, room: Room, player: str) -> None:
        self._emit(
            player,
            message(
                "MatchStarted",
                {
                    "side": room.side(player).value,
                    "rules_scope": self._rules_scope(room),
                    "draft_version": room.draft.version if room.draft else None,
                },
                match_id=room.id,
                state_version=room.version,
            ),
        )

    def _draft_storage_error(self, room: Room) -> None:
        room.draft_storage_failed = True
        self._refresh_storage_health()
        for player in (room.white, room.black):
            self._emit(
                player,
                message(
                    "StorageStatus",
                    {"storage": "UNAVAILABLE", "scope": "DRAFT", "backend_confirmed": False},
                    match_id=room.id,
                ),
            )

    def _record_game(self, room: Room, command: ReplayCommand) -> ActionResult:
        self._terminal_checkpoints.pop(room.id, None)
        assert room.game is not None
        if room.replay is None:
            room.replay = ReplayRecorder.begin(room.game, origin_kind="RECOVERED_CHECKPOINT")
        return room.replay.record(room.game, command)

    async def _advance_room(self, room: Room) -> bool:
        if room.cancellation is not None:
            return True
        if room.game is None:
            self._expire_draft(room)
            if room.cancellation is not None:
                return True
        if room.game is not None:
            self._record_game(room, ReplayCommand("TICK"))
            return True
        assert room.draft is not None
        try:
            if room.draft_storage_failed:
                await room.draft.checkpoint()
            snapshot = (
                await room.draft.hold_clock()
                if room.reconnect_deadlines
                else await room.draft.tick()
            )
        except (OSError, ValueError):
            logger.exception("Local draft persistence failed", extra={"match_id": room.id})
            self._draft_storage_error(room)
            return False
        room.draft_storage_failed = False
        self._refresh_storage_health()
        if snapshot.phase is Phase.COMPLETE and not room.reconnect_deadlines:
            # The completed transcript is durable before exposing the new match.
            await self._publish(room)
            room.game = Game(
                seconds=self.settings.seconds,
                clock=self.clock or monotonic_ns,
                hero_assignments=snapshot.assignments,
            )
            room.started_at = datetime.now(UTC).isoformat()
            room.clock_initial_ms = self.settings.seconds * 1000
            room.balance_version = self.settings.balance_version
            room.replay = ReplayRecorder.begin(room.game, origin_kind="DRAFT_COMPLETED")
            for player in (room.white, room.black):
                self._match_started(room, player)
        return True

    @complete_before_cancel
    async def tick(self) -> None:
        async with self.lock:
            if self.recovery_pending and not await self._persist():
                return
            ticking_rooms = [
                room for room in self.rooms.values() if room.id not in self._published_finals
            ]
            if not ticking_rooms:
                return
            self._stage_messages()
            try:
                for room in ticking_rooms:
                    if await self._advance_room(room):
                        await self._publish(room)
                if await self._persist():
                    self._finish_messages(True)
            except (OSError, ValueError, TypeError):
                logger.exception("Room tick persistence failed")
                self._recovery_failed()

    @complete_before_cancel
    async def handle(self, connection: Connection, command: Envelope) -> None:
        async with self.lock:
            player = connection.principal.player_id
            if self.connections.get(player) is not connection:
                connection.enqueue(self._receipt(command, False, "CONNECTION_REPLACED"))
                return
            if self.recovery_pending and not await self._persist():
                connection.enqueue(self._receipt(command, False, "LOCAL_STORAGE_UNAVAILABLE"))
                return
            self._stage_messages()
            try:
                try:
                    await self._handle(connection, command)
                except ValidationError:
                    connection.enqueue(self._receipt(command, False, "INVALID_PAYLOAD"))
                if await self._persist():
                    self._finish_messages(True)
                else:
                    connection.enqueue(self._receipt(command, False, "LOCAL_STORAGE_UNAVAILABLE"))
            except (OSError, ValueError, TypeError):
                logger.exception("Room command persistence failed")
                self._recovery_failed()
                connection.enqueue(self._receipt(command, False, "LOCAL_STORAGE_UNAVAILABLE"))

    async def _handle(self, connection: Connection, command: Envelope) -> None:
        player = connection.principal.player_id
        room_id = self.player_rooms.get(player)
        if command.type in {"QueueJoin", "QueueLeave"}:
            await self._lobby(connection, command)
            return
        if command.match_id is not None and command.match_id != room_id:
            previous_room = self.rooms.get(command.match_id)
            if previous_room is not None and player in (previous_room.white, previous_room.black):
                previous_receipt = previous_room.receipts.get((player, command.request_id))
                if previous_receipt is not None:
                    fingerprint = json.dumps(command.model_dump(), sort_keys=True)
                    connection.enqueue(
                        previous_receipt[1]
                        if previous_receipt[0] == fingerprint
                        else self._receipt(command, False, "REQUEST_ID_CONFLICT")
                    )
                    return
        if command.match_id is None or command.match_id != room_id:
            connection.enqueue(self._receipt(command, False, "NOT_A_PARTICIPANT"))
            return
        room = self.rooms[command.match_id]
        self._terminal_checkpoints.pop(room.id, None)
        if room.game is None:
            self._expire_draft(room)
        mutations = {
            "DraftBan",
            "DraftPick",
            "PlaceHero",
            "ClearHeroPlacement",
            "MovePiece",
            "EndTurn",
            "Resign",
            "CastAbility",
            "BuyItem",
            "UseItem",
            "DestroySight",
        }
        if command.type in mutations:
            fingerprint = json.dumps(command.model_dump(), sort_keys=True)
            previous = room.receipts.get((player, command.request_id))
            if previous is not None:
                connection.enqueue(
                    previous[1]
                    if previous[0] == fingerprint
                    else self._receipt(command, False, "REQUEST_ID_CONFLICT")
                )
                if await self._advance_room(room):
                    await self._publish(room)
                return
        if room.cancellation is not None:
            if command.type == "ResumeMatch":
                Empty.model_validate(command.payload)
                connection.enqueue(self._receipt(command, True, "RESUMED", room.version))
            else:
                connection.enqueue(self._receipt(command, False, "MATCH_CANCELLED", room.version))
            await self._publish(room)
            return
        if command.type == "Resign" and room.game is None:
            Empty.model_validate(command.payload)
            if len(room.receipts) >= self.settings.command_cache_size:
                connection.enqueue(self._receipt(command, False, "COMMAND_LIMIT_REACHED"))
                return
            if command.expected_version is None or command.expected_version != room.version:
                receipt = self._receipt(command, False, "STALE_VERSION", room.version)
            else:
                penalty = player in self.draft_leavers
                self.draft_leavers.add(player)
                self._cancel_draft(
                    room,
                    "DRAFT_RESIGNED_PENALTY" if penalty else "DRAFT_RESIGNED",
                    room.side(player),
                )
                if penalty:
                    assert room.draft is not None
                    transcript = DraftTranscript.capture(room.id, room.draft.snapshot())
                    finished = datetime.now(UTC).isoformat()
                    room.final_result = FinalMatchResult(
                        match_id=room.id,
                        white_player=room.white,
                        black_player=room.black,
                        winner=(
                            Side.BLACK if room.side(player) is Side.WHITE else Side.WHITE
                        ).value,
                        reason="RESIGNATION",
                        finished_at=finished,
                        started_at=room.started_at or finished,
                        clock_initial_ms=room.clock_initial_ms or self.settings.seconds * 1000,
                        balance_version=room.balance_version or self.settings.balance_version,
                        rules_scope=self._rules_scope(room),
                        rules_version=transcript.rules_version,
                        catalog_version=transcript.catalog_version,
                        draft_transcript=room.id,
                        draft=ResultDraft(
                            "UNAVAILABLE",
                            "Draft ended before completion: repeated voluntary departure",
                        ),
                    )
                receipt = self._receipt(command, True, "MATCH_CANCELLED", room.version)
            room.receipts[(player, command.request_id)] = (
                json.dumps(command.model_dump(), sort_keys=True),
                receipt,
            )
            connection.enqueue(receipt)
            await self._publish(room)
            return
        if command.type == "ResumeMatch":
            Empty.model_validate(command.payload)
            if not await self._advance_room(room):
                connection.enqueue(self._receipt(command, False, "LOCAL_STORAGE_UNAVAILABLE"))
                return
            connection.enqueue(self._receipt(command, True, "RESUMED", room.version))
            if room.game is not None:
                self._match_started(room, player)
            await self._publish(room)
            return
        if command.type in {"DraftBan", "DraftPick", "PlaceHero", "ClearHeroPlacement"}:
            await self._draft_command(connection, room, command)
            return
        if room.game is None:
            receipt = self._receipt(command, False, "MATCH_NOT_STARTED", room.version)
            if command.type in mutations:
                if len(room.receipts) >= self.settings.command_cache_size:
                    connection.enqueue(self._receipt(command, False, "COMMAND_LIMIT_REACHED"))
                    return
                room.receipts[(player, command.request_id)] = (
                    json.dumps(command.model_dump(), sort_keys=True),
                    receipt,
                )
            connection.enqueue(receipt)
            return
        game = room.game
        if command.type == "GetTargets":
            query = PieceQuery.model_validate(command.payload)
            self._record_game(room, ReplayCommand("TICK"))
            state = game.snapshot()
            targets = game.visible_legal_moves(room.side(player), query.piece_id)
            connection.enqueue(
                message(
                    "Targets",
                    {
                        "piece_id": query.piece_id,
                        "targets": [{"row": item.row, "column": item.column} for item in targets],
                    },
                    request_id=command.request_id,
                    match_id=room.id,
                    state_version=state.version,
                )
            )
            await self._publish(room)
            return
        if command.type == "GetSightTargets":
            query_sight = PieceQuery.model_validate(command.payload)
            self._record_game(room, ReplayCommand("TICK"))
            targets = game.visible_sight_targets(room.side(player), query_sight.piece_id)
            connection.enqueue(
                message(
                    "SightTargets",
                    {
                        "piece_id": query_sight.piece_id,
                        "targets": [{"row": p.row, "column": p.column} for p in targets],
                    },
                    request_id=command.request_id,
                    match_id=room.id,
                    state_version=game.snapshot().version,
                )
            )
            await self._publish(room)
            return
        if command.type == "GetItemTargets":
            query_item = ItemQuery.model_validate(command.payload)
            self._record_game(room, ReplayCommand("TICK"))
            targets = game.visible_item_targets(
                room.side(player), query_item.piece_id, query_item.slot
            )
            connection.enqueue(
                message(
                    "ItemTargets",
                    {
                        "piece_id": query_item.piece_id,
                        "slot": query_item.slot,
                        "targets": [{"row": p.row, "column": p.column} for p in targets],
                    },
                    request_id=command.request_id,
                    match_id=room.id,
                    state_version=game.snapshot().version,
                )
            )
            await self._publish(room)
            return
        if command.type == "GetAbilityTargets":
            query = AbilityQuery.model_validate(command.payload)
            self._record_game(room, ReplayCommand("TICK"))
            state = game.snapshot()
            target = Position(query.target.row, query.target.column) if query.target else None
            requests = game.visible_ability_requests(
                room.side(player), query.piece_id, query.ability_id, query.borrowed
            )
            targets = tuple(sorted({r.target for r in requests if r.target is not None}))
            destinations = (
                sorted(
                    {
                        r.destination
                        for r in requests
                        if r.target == target and r.destination is not None
                    }
                )
                if target
                else []
            )
            connection.enqueue(
                message(
                    "AbilityTargets",
                    {
                        "piece_id": query.piece_id,
                        "ability_id": query.ability_id,
                        "borrowed": query.borrowed,
                        "target": {"row": target.row, "column": target.column} if target else None,
                        "destinations": [{"row": p.row, "column": p.column} for p in destinations],
                        "targets": [
                            {"row": target.row, "column": target.column} for target in targets
                        ],
                    },
                    request_id=command.request_id,
                    match_id=room.id,
                    state_version=state.version,
                )
            )
            await self._publish(room)
            return
        if command.type not in {
            "MovePiece",
            "EndTurn",
            "Resign",
            "CastAbility",
            "BuyItem",
            "UseItem",
            "DestroySight",
        }:
            connection.enqueue(self._receipt(command, False, "UNKNOWN_COMMAND"))
            return
        move = None
        cast = None
        buy = None
        use = None
        strike = None
        if command.type == "MovePiece":
            move = MovePiece.model_validate(command.payload)
        elif command.type == "CastAbility":
            cast = CastAbility.model_validate(command.payload)
        elif command.type == "BuyItem":
            buy = BuyItem.model_validate(command.payload)
        elif command.type == "UseItem":
            use = UseItem.model_validate(command.payload)
        elif command.type == "DestroySight":
            strike = DestroySight.model_validate(command.payload)
        else:
            Empty.model_validate(command.payload)
        key = (player, command.request_id)
        fingerprint = json.dumps(command.model_dump(), sort_keys=True)
        self._record_game(room, ReplayCommand("TICK"))
        if previous := room.receipts.get(key):
            old_fingerprint, receipt = previous
            connection.enqueue(
                receipt
                if fingerprint == old_fingerprint
                else self._receipt(command, False, "REQUEST_ID_CONFLICT")
            )
            await self._publish(room)
            return
        if len(room.receipts) >= self.settings.command_cache_size:
            connection.enqueue(self._receipt(command, False, "COMMAND_LIMIT_REACHED"))
            await self._publish(room)
            return
        state = game.snapshot()
        if command.expected_version is None or command.expected_version != state.version:
            receipt = self._receipt(command, False, "STALE_VERSION", state.version)
        else:
            side = room.side(player)
            actor_query_id = next(
                (query.piece_id for query in (move, cast, buy, use, strike) if query is not None),
                None,
            )
            if actor_query_id is not None and room.identities.private_actor(side, actor_query_id):
                result = ActionResult(False, "EMPTY_SOURCE")
            elif move is not None:
                result = self._record_game(
                    room,
                    ReplayCommand(
                        "MOVE",
                        side=side,
                        piece_id=move.piece_id,
                        target=Position(move.destination.row, move.destination.column),
                        promotion=Body(move.promotion) if move.promotion else None,
                    ),
                )
            elif cast is not None:
                result = self._record_game(
                    room,
                    ReplayCommand(
                        "CAST",
                        side=side,
                        piece_id=cast.piece_id,
                        ability_id=cast.ability_id,
                        target=Position(cast.target.row, cast.target.column)
                        if cast.target
                        else None,
                        destination=Position(cast.destination.row, cast.destination.column)
                        if cast.destination
                        else None,
                        borrowed=cast.borrowed,
                    ),
                )
            elif buy is not None:
                result = self._record_game(
                    room,
                    ReplayCommand(
                        "BUY_ITEM",
                        side=side,
                        piece_id=buy.piece_id,
                        item_id=buy.item_id,
                    ),
                )
            elif use is not None:
                result = self._record_game(
                    room,
                    ReplayCommand(
                        "USE_ITEM",
                        side=side,
                        piece_id=use.piece_id,
                        slot=use.slot,
                        target=Position(use.target.row, use.target.column) if use.target else None,
                    ),
                )
            elif strike is not None:
                result = self._record_game(
                    room,
                    ReplayCommand(
                        "DESTROY_SIGHT",
                        side=side,
                        piece_id=strike.piece_id,
                        target=Position(strike.target.row, strike.target.column),
                    ),
                )
            elif command.type == "EndTurn":
                result = self._record_game(room, ReplayCommand("END_TURN", side=side))
            else:
                result = self._record_game(room, ReplayCommand("RESIGN", side=side))
            receipt = self._receipt(
                command,
                result.accepted,
                public_rejection(
                    result.code,
                    state,
                    side,
                    move.piece_id if move else None,
                    Position(move.destination.row, move.destination.column) if move else None,
                ),
                game.snapshot().version,
            )
        room.receipts[key] = (fingerprint, receipt)
        connection.enqueue(receipt)
        await self._publish(room)

    async def _draft_command(self, connection: Connection, room: Room, command: Envelope) -> None:
        query = (
            PlaceHero.model_validate(command.payload)
            if command.type == "PlaceHero"
            else DraftHero.model_validate(command.payload)
        )
        player = connection.principal.player_id
        key = (player, command.request_id)
        fingerprint = json.dumps(command.model_dump(), sort_keys=True)
        if len(room.receipts) >= self.settings.command_cache_size:
            connection.enqueue(self._receipt(command, False, "COMMAND_LIMIT_REACHED"))
            return
        if not await self._advance_room(room):
            # Transient storage failures are retryable with the original request ID.
            connection.enqueue(self._receipt(command, False, "LOCAL_STORAGE_UNAVAILABLE"))
            return
        if room.cancellation is not None:
            receipt = self._receipt(command, False, "MATCH_CANCELLED", room.version)
        elif room.game is not None:
            receipt = self._receipt(command, False, "DRAFT_FINISHED", room.version)
        elif room.reconnect_deadlines:
            receipt = self._receipt(command, False, "DRAFT_PAUSED", room.version)
        elif command.expected_version is None or command.expected_version != room.version:
            receipt = self._receipt(command, False, "STALE_VERSION", room.version)
        else:
            assert room.draft is not None
            side = room.side(player)
            try:
                if command.type == "DraftBan":
                    result = await room.draft.ban(side, query.hero_id)
                elif command.type == "DraftPick":
                    result = await room.draft.pick(side, query.hero_id)
                elif isinstance(query, PlaceHero):
                    result = await room.draft.place(
                        side, query.hero_id, Position(query.square.row, query.square.column)
                    )
                else:
                    result = await room.draft.clear_placement(side, query.hero_id)
            except (OSError, ValueError):
                logger.exception("Draft command persistence failed", extra={"match_id": room.id})
                self._draft_storage_error(room)
                connection.enqueue(self._receipt(command, False, "LOCAL_STORAGE_UNAVAILABLE"))
                return
            receipt = self._receipt(command, result.accepted, result.code, room.version)
        room.receipts[key] = (fingerprint, receipt)
        connection.enqueue(receipt)
        # A command at the preparation deadline may complete the aggregate itself.
        if await self._advance_room(room):
            await self._publish(room)

    async def _lobby(self, connection: Connection, command: Envelope) -> None:
        player = connection.principal.player_id
        if command.match_id is not None or command.expected_version is not None:
            connection.enqueue(self._receipt(command, False, "INVALID_ENVELOPE"))
            return
        if command.type == "QueueJoin":
            QueueJoin.model_validate(command.payload)
        else:
            Empty.model_validate(command.payload)
        key = (player, command.request_id)
        fingerprint = json.dumps(command.model_dump(), sort_keys=True)
        if previous := self.lobby_receipts.get(key):
            if previous[0] != fingerprint:
                connection.enqueue(self._receipt(command, False, "REQUEST_ID_CONFLICT"))
                return
            # Reattach an interrupted search only while its original intent is open.
            if player in self.queue or command.request_id not in self._open_search_requests.get(
                player, ()
            ):
                connection.enqueue(previous[1])
                return
        previous_room_id = self.player_rooms.get(player)
        if previous_room_id is not None and (
            command.type != "QueueJoin"
            or not (
                self.rooms[previous_room_id].locally_saved
                or self.rooms[previous_room_id].cancellation is not None
            )
        ):
            receipt = self._receipt(command, False, "ALREADY_IN_MATCH")
        elif command.type == "QueueLeave":
            self.queue.pop(player, None)
            self._open_search_requests.pop(player, None)
            receipt = self._receipt(command, True, "QUEUE_LEFT")
        elif not self.storage_healthy:
            connection.enqueue(self._receipt(command, False, "LOCAL_STORAGE_UNAVAILABLE"))
            return
        else:
            self.player_rooms.pop(player, None)
            self.queue[player] = None
            self._open_search_requests.setdefault(player, set()).add(command.request_id)
            receipt = self._receipt(command, True, "QUEUED")
        self.lobby_receipts[key] = (fingerprint, receipt)
        if len(self.lobby_receipts) > self.settings.command_cache_size:
            (owner, expired_id), _ = self.lobby_receipts.popitem(last=False)
            if requests := self._open_search_requests.get(owner):
                requests.discard(expired_id)
                if not requests:
                    del self._open_search_requests[owner]
        connection.enqueue(receipt)
        if len(self.queue) >= 2:
            white, _ = self.queue.popitem(last=False)
            black, _ = self.queue.popitem(last=False)
            match_id = str(uuid4())
            if self.settings.game_setup == "draft":
                draft = DraftService(
                    match_id, MatchDraft(clock=self.clock or monotonic_ns), self.draft_store
                )
                room = Room(match_id, white, black, None, draft=draft)
            else:
                room = Room(match_id, white, black, create_game(self.settings, self.clock))
            if room.game is not None:
                room.started_at = datetime.now(UTC).isoformat()
                room.clock_initial_ms = self.settings.seconds * 1000
                room.balance_version = self.settings.balance_version
                room.replay = ReplayRecorder.begin(room.game, origin_kind="NEW_MATCH")
            room.rules_scope = (
                "draft-v1" if room.draft is not None else f"{self.settings.game_setup}-v1"
            )
            for participant in (white, black):
                peer = self.connections.get(participant)
                username = getattr(peer.principal, "username", None) if peer else None
                if username:
                    room.player_names[participant] = username
            self.rooms[room.id] = room
            for participant in (white, black):
                self._open_search_requests.pop(participant, None)
                self.player_rooms[participant] = room.id
                self._emit(
                    participant,
                    message(
                        "MatchFound",
                        {
                            "side": room.side(participant).value,
                            "rules_scope": self._rules_scope(room),
                            "phase": "SELECTION" if room.draft else "MATCH",
                        },
                        match_id=room.id,
                    ),
                )
            if await self._advance_room(room):
                await self._publish(room)
