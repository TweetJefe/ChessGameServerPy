import asyncio
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from .admission import Principal


@dataclass(eq=False)
class Connection:
    principal: Principal
    websocket: WebSocket
    outgoing: asyncio.Queue[dict[str, Any]]
    overflow: asyncio.Event = field(default_factory=asyncio.Event)

    staged: list[dict[str, Any]] | None = None

    def enqueue(self, event: dict[str, Any]) -> None:
        if self.staged is not None:
            self.staged.append(event)
            return
        try:
            self.outgoing.put_nowait(event)
        except asyncio.QueueFull:
            self.overflow.set()
