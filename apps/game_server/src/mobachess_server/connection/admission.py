from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class Principal:
    player_id: str


class TicketVerifier(Protocol):
    def verify(self, ticket: str) -> Principal | None: ...


class LocalTicketVerifier:
    """Тестовые личности включаются только явной настройкой локального режима."""

    def __init__(self, player_ids: dict[str, UUID] | None = None) -> None:
        self._players = {
            f"{name}-local": str(player_ids[name]) if player_ids else name
            for name in ("alice", "bob")
        }

    def verify(self, ticket: str) -> Principal | None:
        players = self._players
        player = players.get(ticket)
        return Principal(player) if player else None
