"""Immutable gold wallets, bounty identities, and audited transfers."""

from dataclasses import dataclass, replace

from mobachess_core.mechanic.storage import MechanicKey
from mobachess_core.state.models import Side


@dataclass(frozen=True)
class BountyMark:
    source_id: int
    target_id: int
    expires_after_turn: int

    def __post_init__(self) -> None:
        if (
            min(self.source_id, self.target_id, self.expires_after_turn) <= 0
            or self.source_id == self.target_id
        ):
            raise ValueError("Invalid bounty mark")


@dataclass(frozen=True)
class GoldChange:
    turn: int
    kind: str
    side: Side
    actor_id: int
    victim_id: int | None
    base_halves: int
    bounty_halves: int = 0
    passive_halves: int = 0

    def __post_init__(self) -> None:
        if (
            self.turn <= 0
            or not isinstance(self.side, Side)
            or self.actor_id < 0
            or (self.kind != "INCOME" and self.actor_id == 0)
            or self.kind not in ("CAPTURE", "STEAL", "PURCHASE", "INCOME")
            or not 0 <= self.base_halves <= 2000
            or not 0 <= self.bounty_halves <= 3
            or not 0 <= self.passive_halves <= 1
        ):
            raise ValueError("Invalid gold transaction")
        if self.kind == "INCOME":
            if (
                self.actor_id != 0
                or self.victim_id is not None
                or self.base_halves != 4
                or self.bounty_halves
                or self.passive_halves
            ):
                raise ValueError("Invalid turn income")
        elif self.kind == "CAPTURE":
            if self.victim_id is None or self.victim_id <= 0:
                raise ValueError("Capture needs a victim")
        elif self.kind == "PURCHASE":
            if (
                self.victim_id is not None
                or not self.base_halves
                or self.bounty_halves
                or self.passive_halves
            ):
                raise ValueError("Invalid purchase")
        elif (
            self.victim_id is not None
            or not 1 <= self.base_halves <= 4
            or self.bounty_halves
            or self.passive_halves
        ):
            raise ValueError("Invalid theft transaction")

    @property
    def total_halves(self) -> int:
        if self.kind == "PURCHASE":
            return -self.base_halves
        return self.base_halves + self.bounty_halves + self.passive_halves


@dataclass(frozen=True)
class GoldState:
    enabled: bool = True
    white_halves: int = 0
    black_halves: int = 0
    marks: tuple[BountyMark, ...] = ()
    history: tuple[GoldChange, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "marks", tuple(self.marks))
        object.__setattr__(self, "history", tuple(self.history))
        if len(self.marks) > 32 or len(self.history) > 100_000:
            raise ValueError("Economy state too large")
        if min(self.white_halves, self.black_halves) < 0 or len(
            {m.target_id for m in self.marks}
        ) != len(self.marks):
            raise ValueError("Invalid economy")
        if not self.enabled and (
            self.white_halves or self.black_halves or self.marks or self.history
        ):
            raise ValueError("Disabled economy has state")

    def balance(self, side: Side) -> int:
        return self.white_halves if side is Side.WHITE else self.black_halves

    def apply(self, change: GoldChange) -> "GoldState":
        if not self.enabled:
            raise ValueError("Economy disabled")
        delta = change.total_halves
        white, black = self.white_halves, self.black_halves
        if change.side is Side.WHITE:
            white += delta
            if change.kind == "STEAL":
                black -= delta
        else:
            black += delta
            if change.kind == "STEAL":
                white -= delta
        return replace(
            self, white_halves=white, black_halves=black, history=self.history + (change,)
        )

    def with_mark(self, mark: BountyMark) -> "GoldState":
        if not self.enabled:
            raise ValueError("Economy disabled")
        return replace(
            self, marks=tuple(m for m in self.marks if m.target_id != mark.target_id) + (mark,)
        )


GOLD = MechanicKey("economy", GoldState, GoldState())
