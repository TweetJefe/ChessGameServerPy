from dataclasses import dataclass, field
from typing import Any

from mobachess_core.core.game import Game
from mobachess_core.replay.engine import ReplayRecorder
from mobachess_core.state.models import Side

from ..draft.service import DraftService
from ..match.identities import RecipientIdentities
from ..match.visibility import RecipientEventHistory
from ..result_delivery.domain import FinalMatchResult

DRAFT_RECONNECT_NS = 45_000_000_000


@dataclass(frozen=True)
class DraftCancellation:
    reason: str
    player_side: Side
    version: int


@dataclass
class Room:
    id: str
    white: str
    black: str
    game: Game | None
    draft: DraftService | None = None
    draft_storage_failed: bool = False
    cancellation: DraftCancellation | None = None
    reconnect_deadlines: dict[Side, int] = field(default_factory=dict)
    rules_scope: str = ""
    replay: ReplayRecorder | None = None
    receipts: dict[tuple[str, str], tuple[str, dict[str, Any]]] = field(default_factory=dict)
    final_result: FinalMatchResult | None = None
    locally_saved: bool = False
    event_history: RecipientEventHistory = field(default_factory=RecipientEventHistory)
    identities: RecipientIdentities = field(default_factory=RecipientIdentities)
    started_at: str | None = None
    clock_initial_ms: int | None = None
    balance_version: str | None = None
    player_names: dict[str, str] = field(default_factory=dict)

    @property
    def version(self) -> int:
        if self.cancellation is not None:
            return self.cancellation.version
        if self.game is not None:
            return self.game.snapshot().version
        assert self.draft is not None
        return self.draft.version

    def side(self, player: str) -> Side:
        if player == self.white:
            return Side.WHITE
        if player == self.black:
            return Side.BLACK
        raise ValueError("Not a participant")
