"""Memory-only private training rooms, sharing ordinary game command validation."""

import json
from typing import Literal
from uuid import uuid4

from mobachess_core.sandbox import editor
from mobachess_core.state.models import Body, Position, Side
from pydantic import ValidationError

from mobachess_server.connection.protocol import Empty, Envelope, Square, StrictModel, message
from mobachess_server.connection.session import Connection
from mobachess_server.room.models import Room
from mobachess_server.room.runtime import Runtime


class SandboxPlace(StrictModel):
    body: Literal["PAWN", "KNIGHT", "BISHOP", "ROOK", "QUEEN", "KING"]
    hero_id: str | None = None
    side: Literal["WHITE", "BLACK"]
    position: Square


class SandboxRoom(Room):
    def side(self, player: str) -> Side:
        if player != self.white:
            raise ValueError("Not a participant")
        assert self.game is not None
        return self.game.snapshot().active


class SandboxRuntime(Runtime):
    async def _persist(self) -> bool:
        # Training rooms never enter authoritative match checkpoints or result delivery.
        return True

    async def _advance_room(self, room: Room) -> bool:
        return True

    async def _publish(self, room: Room) -> None:
        assert room.game is not None
        state = room.game.snapshot()
        room.event_history.observe(state)
        room.identities.observe(state)
        payload = self._game_view(room, room.white)
        payload["sandbox"] = {"enabled": True, "unlimited": True, "catalog": editor.catalog()}
        payload["clock"]["running_side"] = None
        self._emit(
            room.white, message("Snapshot", payload, match_id=room.id, state_version=state.version)
        )

    async def handle(self, connection: Connection, command: Envelope) -> None:
        async with self.lock:
            player = connection.principal.player_id
            if self.connections.get(player) is not connection:
                connection.enqueue(self._receipt(command, False, "CONNECTION_REPLACED"))
                return
            try:
                if command.type == "SandboxJoin":
                    Empty.model_validate(command.payload)
                    if command.match_id is not None or command.expected_version is not None:
                        connection.enqueue(self._receipt(command, False, "INVALID_PAYLOAD"))
                        return
                    room_id = self.player_rooms.get(player)
                    if room_id is None:
                        room_id = str(uuid4())
                        self.rooms[room_id] = SandboxRoom(
                            room_id, player, player, editor.create_sandbox()
                        )
                        self.player_rooms[player] = room_id
                    room = self.rooms[room_id]
                    connection.enqueue(self._receipt(command, True, "SANDBOX_JOINED", room.version))
                    connection.enqueue(
                        message(
                            "MatchFound",
                            {
                                "phase": "MATCH",
                                "side": room.side(player).value,
                                "mode": "MOBA",
                                "opponent": player,
                            },
                            request_id=command.request_id,
                            match_id=room.id,
                            state_version=room.version,
                        )
                    )
                    await self._publish(room)
                elif command.type in {"SandboxPlace", "SandboxClear", "SandboxResetResources"}:
                    await self._edit(connection, command)
                elif command.type in {
                    "QueueJoin",
                    "QueueLeave",
                    "DraftBan",
                    "DraftPick",
                    "PlaceHero",
                    "ClearHeroPlacement",
                }:
                    connection.enqueue(self._receipt(command, False, "UNSUPPORTED_ACTION"))
                else:
                    await self._handle(connection, command)
            except ValidationError:
                connection.enqueue(self._receipt(command, False, "INVALID_PAYLOAD"))

    async def _edit(self, connection: Connection, command: Envelope) -> None:
        player = connection.principal.player_id
        room_id = self.player_rooms.get(player)
        if command.match_id is None or command.match_id != room_id:
            connection.enqueue(self._receipt(command, False, "NOT_A_PARTICIPANT"))
            return
        room = self.rooms[room_id]
        assert room.game is not None
        key = (player, command.request_id)
        fingerprint = json.dumps(command.model_dump(), sort_keys=True)
        if previous := room.receipts.get(key):
            connection.enqueue(
                previous[1]
                if previous[0] == fingerprint
                else self._receipt(command, False, "REQUEST_ID_CONFLICT")
            )
            await self._publish(room)
            return
        query = (
            SandboxPlace.model_validate(command.payload) if command.type == "SandboxPlace" else None
        )
        if query is None:
            Empty.model_validate(command.payload)
        if len(room.receipts) >= self.settings.command_cache_size:
            connection.enqueue(self._receipt(command, False, "COMMAND_LIMIT_REACHED"))
            return
        accepted, code = False, "STALE_VERSION"
        if command.expected_version == room.version:
            try:
                if query is not None:
                    candidate = editor.place(
                        room.game,
                        Body(query.body),
                        query.hero_id,
                        Side(query.side),
                        Position(query.position.row, query.position.column),
                    )
                elif command.type == "SandboxClear":
                    candidate = editor.clear(room.game)
                else:
                    candidate = editor.reset_resources(room.game)
                room.game = candidate
                # An editor action starts a fresh replay origin; game command effects are native.
                room.replay = None
                accepted, code = True, "SUCCESS"
            except ValueError as error:
                code = (
                    str(error)
                    if str(error) in {"OCCUPIED", "NOT_IN_CATALOG"}
                    else "INVALID_PLACEMENT"
                )
        receipt = self._receipt(command, accepted, code, room.version)
        room.receipts[key] = (fingerprint, receipt)
        connection.enqueue(receipt)
        await self._publish(room)
