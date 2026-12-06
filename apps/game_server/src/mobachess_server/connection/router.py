import asyncio
import contextlib
import time
from collections import deque
from typing import Any

from anyio import BrokenResourceError, ClosedResourceError
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from starlette.websockets import WebSocketState

from ..room.runtime import Runtime
from ..settings import Settings
from .admission import TicketVerifier
from .protocol import Authenticate, Envelope, message
from .session import Connection


async def writer(connection: Connection) -> None:
    while True:
        event = await connection.outgoing.get()
        # The reader or overflow guard may already have sent a protocol close.
        if connection.websocket.application_state is WebSocketState.DISCONNECTED:
            return
        await connection.websocket.send_json(event)


async def overflow_guard(connection: Connection) -> None:
    await connection.overflow.wait()
    await connection.websocket.close(code=1013, reason="Outgoing queue limit")


def create_connection_router(
    runtime: Runtime, settings: Settings, verifier: TicketVerifier, path: str = "/ws"
) -> APIRouter:
    router = APIRouter()

    async def receive(websocket: WebSocket) -> Envelope:
        incoming = await websocket.receive()
        if incoming["type"] == "websocket.disconnect":
            raise WebSocketDisconnect(incoming.get("code", 1000), incoming.get("reason", ""))
        raw = incoming.get("text")
        if not isinstance(raw, str):
            raise ValueError("Only text frames are supported")
        if len(raw.encode("utf-8")) > settings.max_message_bytes:
            raise ValueError("Message too large")
        envelope = Envelope.model_validate_json(raw)
        if not envelope.valid_ids():
            raise ValueError("Invalid identifier")
        return envelope

    @router.websocket(path)
    async def endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        connection: Connection | None = None
        tasks: list[asyncio.Task[Any]] = []
        try:
            command = await asyncio.wait_for(receive(websocket), settings.auth_timeout)
            if (
                command.type != "Authenticate"
                or command.match_id is not None
                or command.expected_version is not None
            ):
                await websocket.close(code=4401, reason="Authenticate first")
                return
            payload = Authenticate.model_validate(command.payload)
            assert verifier is not None
            principal = verifier.verify(payload.ticket)
            if principal is None:
                await websocket.close(code=4401, reason="Invalid admission")
                return
            connection, previous = await runtime.attach(principal, websocket)
            # No await between attach and greeting: tick may publish to the new socket.
            connection.enqueue(
                message(
                    "Authenticated",
                    {
                        "player_id": principal.player_id,
                        "active_match_id": runtime.active_match_id(principal.player_id),
                    },
                    request_id=command.request_id,
                )
            )
            if previous is not None:
                with contextlib.suppress(
                    RuntimeError, WebSocketDisconnect, ClosedResourceError, BrokenResourceError
                ):
                    await previous.websocket.close(code=4409, reason="Connection replaced")
            tasks = [
                asyncio.create_task(writer(connection)),
                asyncio.create_task(overflow_guard(connection)),
            ]

            async def reader() -> None:
                arrivals: deque[float] = deque()
                while True:
                    try:
                        envelope = await receive(websocket)
                    except (ValidationError, ValueError):
                        connection.enqueue(message("ProtocolError", {"code": "INVALID_MESSAGE"}))
                        await websocket.close(code=4400, reason="Invalid message")
                        return
                    now = time.monotonic()
                    while arrivals and arrivals[0] <= now - 1:
                        arrivals.popleft()
                    arrivals.append(now)
                    if len(arrivals) > settings.max_messages_per_second:
                        await websocket.close(code=4429, reason="Rate limit")
                        return
                    await runtime.handle(connection, envelope)

            tasks.append(asyncio.create_task(reader()))
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (ValidationError, ValueError, TimeoutError):
            with contextlib.suppress(
                RuntimeError, WebSocketDisconnect, ClosedResourceError, BrokenResourceError
            ):
                await websocket.close(code=4401, reason="Invalid admission message")
        except WebSocketDisconnect:
            pass
        finally:
            for task in tasks:
                task.cancel()
            try:
                # task.result() above preserves the worker failure; draining must not
                # stop at that same exception before detaching the queued player.
                await asyncio.gather(*tasks, return_exceptions=True)
            finally:
                if connection is not None:
                    await runtime.detach(connection)

    return router
