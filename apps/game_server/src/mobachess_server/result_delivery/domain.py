from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class ResultDraftAction:
    index: int
    side: str
    kind: str
    hero_id: str
    automatic: bool
    elapsed_ns: int


@dataclass(frozen=True)
class ResultPlacement:
    hero_id: str
    x: int
    y: int


@dataclass(frozen=True)
class ResultLineup:
    side: str
    heroes: tuple[ResultPlacement, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "heroes", tuple(self.heroes))


@dataclass(frozen=True)
class ResultDraft:
    status: str
    unavailable_reason: str | None = None
    actions: tuple[ResultDraftAction, ...] = ()
    lineups: tuple[ResultLineup, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "actions", tuple(self.actions))
        object.__setattr__(self, "lineups", tuple(self.lineups))


@dataclass(frozen=True)
class FinalMatchResult:
    match_id: str
    white_player: str
    black_player: str
    winner: str | None
    reason: str
    finished_at: str
    mode: str = "MOBA"
    schema_version: int = 1
    rules_scope: str = "ordinary-pieces-v1"
    draft_transcript: str | None = None
    started_at: str | None = None
    clock_initial_ms: int | None = None
    clock_increment_ms: int = 0
    rules_version: str | None = None
    catalog_version: str | None = None
    balance_version: str | None = None
    draft: ResultDraft | None = None

    def __post_init__(self) -> None:
        UUID(self.match_id)


class DeliveryRetryable(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class DeliveryBlocked(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)
