"""MatchDraft selection/preparation aggregate, ported from Java MatchDraft.

Call tick or a command to sample time. snapshot and all target queries are pure.
The server owns serialization and durable archival of snapshot.actions.
"""

from collections.abc import Callable, Mapping
from time import monotonic_ns
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobachess_core.persistence.recovery import MatchDraftState

from mobachess_core.draft.catalog import QUOTAS, DraftCatalog
from mobachess_core.draft.state import (
    CURRENT_DRAFT_RULES,
    LEGACY_DRAFT_RULES,
    Action,
    CompletedDraft,
    DraftSnapshot,
    Kind,
    Phase,
    Step,
)
from mobachess_core.state.models import ActionResult, Position, Side

ACTION_NS = 20_000_000_000
RESERVE_NS = 60_000_000_000
PREPARATION_NS = 60_000_000_000


def _steps(sequence: str) -> tuple[Step, ...]:
    steps = {
        "WB": Step(Side.WHITE, Kind.BAN),
        "BB": Step(Side.BLACK, Kind.BAN),
        "WP": Step(Side.WHITE, Kind.PICK),
        "BP": Step(Side.BLACK, Kind.PICK),
    }
    return tuple(steps[code] for code in sequence.split())


ORDER = _steps("WB BB  BP WP  BB WB  WP BP BP WP  WB BB  WP BP BP WP")
_LEGACY_ORDER = _steps("WB BB  BP WP WP BP  BB WB  WP BP BP WP  WB BB  WP BP")


class MatchDraft:
    def __init__(
        self,
        clock: Callable[[], int] = monotonic_ns,
        catalog: DraftCatalog | None = None,
        *,
        rules_version: str = CURRENT_DRAFT_RULES,
    ) -> None:
        self._order = MatchDraft.order(rules_version)
        self._rules_version = rules_version
        self._catalog = catalog if catalog is not None else DraftCatalog()
        self._clock = clock
        self._started = self._last_read = clock()
        self._phase = Phase.SELECTION
        self._step = 0
        self._bans: list[str] = []
        self._rosters: dict[Side, list[str]] = {s: [] for s in Side}
        self._reserve = dict.fromkeys(Side, RESERVE_NS)
        self._assignments: dict[Position, str] = {}
        self._actions: list[Action] = []
        self._completed: CompletedDraft | None = None
        if len(self.catalog.heroes) < len(self._order) or not self._feasible(
            self._bans, self._rosters
        ):
            raise ValueError("Catalog cannot fill this draft")

    def export_state(self) -> "MatchDraftState":
        from mobachess_core.persistence.recovery import export_draft

        return export_draft(self)

    @classmethod
    def restore_state(
        cls, state: "MatchDraftState", *, clock: Callable[[], int] = monotonic_ns
    ) -> "MatchDraft":
        from mobachess_core.persistence.recovery import restore_draft

        return restore_draft(state, clock)

    def fork(self) -> "MatchDraft":
        """Prepare a private candidate without sampling time or changing this draft.

        Immutable descriptors, actions and completed values are safe to share.
        Every mutable container belongs exclusively to the returned aggregate.
        """
        candidate = object.__new__(MatchDraft)
        candidate._order = self._order
        candidate._rules_version = self._rules_version
        candidate._catalog = self._catalog
        candidate._clock = self._clock
        candidate._started = self._started
        candidate._last_read = self._last_read
        candidate._phase = self._phase
        candidate._step = self._step
        candidate._bans = list(self._bans)
        candidate._rosters = {side: list(heroes) for side, heroes in self._rosters.items()}
        candidate._reserve = dict(self._reserve)
        candidate._assignments = dict(self._assignments)
        candidate._actions = list(self._actions)
        candidate._completed = self._completed
        return candidate

    @property
    def catalog(self) -> DraftCatalog:
        return self._catalog

    @staticmethod
    def order(rules_version: str = CURRENT_DRAFT_RULES) -> tuple[Step, ...]:
        """Look up a schedule by version. For a live room, pass its snapshot.rules_version."""
        if rules_version == CURRENT_DRAFT_RULES:
            return ORDER
        if rules_version == LEGACY_DRAFT_RULES:
            return _LEGACY_ORDER
        raise ValueError(f"Unknown draft rules version: {rules_version}")

    def _now(self) -> int:
        value = self._clock()
        if value < self._last_read:
            raise ValueError("Draft clock moved backwards")
        self._last_read = value
        return value

    def snapshot(self) -> DraftSnapshot:
        elapsed = self._last_read - self._started
        remaining = dict(self._reserve)
        basic = preparation = 0
        expected = self._order[self._step] if self._phase is Phase.SELECTION else None
        if expected is not None:
            basic = max(0, ACTION_NS - elapsed)
            remaining[expected.side] = max(
                0, remaining[expected.side] - max(0, elapsed - ACTION_NS)
            )
        elif self._phase is Phase.PREPARATION:
            preparation = max(0, PREPARATION_NS - elapsed)
        return DraftSnapshot(
            self._phase,
            self._step,
            expected,
            tuple(self._bans),
            {s: tuple(v) for s, v in self._rosters.items()},
            remaining,
            basic,
            preparation,
            self._assignments,
            tuple(self._actions),
            self.catalog,
            self._rules_version,
        )

    def tick(self) -> DraftSnapshot:
        self._advance(self._now())
        return self.snapshot()

    def hold_clock(self) -> DraftSnapshot:
        """Discard time since the last sample, preserving every draft budget.

        The application calls this throughout a network pause, including before
        resuming normal tick/commands. It never advances actions or preparation.
        """
        previous = self._last_read
        now = self._now()
        self._started += now - previous
        return self.snapshot()

    def _advance(self, time: int) -> None:
        while self._phase is Phase.SELECTION:
            budget = ACTION_NS + self._reserve[self._order[self._step].side]
            if time - self._started < budget:
                return
            self._commit(self.available_heroes()[0], True, budget, self._started + budget)
        if self._phase is Phase.PREPARATION and time - self._started >= PREPARATION_NS:
            self._finish_preparation()

    def available_heroes(self) -> tuple[str, ...]:
        if self._phase is not Phase.SELECTION:
            return ()
        return tuple(h for h in self.catalog.heroes if self._unused(h) and self._legal(h))

    def _unused(self, hero: str) -> bool:
        return (
            hero in self.catalog.heroes
            and hero not in self._bans
            and all(hero not in picks for picks in self._rosters.values())
        )

    def _legal(self, hero: str) -> bool:
        bans = list(self._bans)
        picks = {s: list(v) for s, v in self._rosters.items()}
        action = self._order[self._step]
        if action.kind is Kind.BAN:
            bans.append(hero)
        else:
            picks[action.side].append(hero)
        return self._feasible(bans, picks)

    def _feasible(self, bans: list[str], picks: Mapping[Side, list[str]]) -> bool:
        for role, required in QUOTAS.items():
            missing = 0
            for side in Side:
                selected = sum(self.catalog.definition(h).role is role for h in picks[side])
                if selected > required:
                    return False
                missing += required - selected
            available = sum(
                d.role is role and d.id not in bans and all(d.id not in p for p in picks.values())
                for d in self.catalog.definitions
            )
            if available < missing:
                return False
        return True

    def choose(self, side: Side, hero_id: str) -> ActionResult:
        kind = self._order[self._step].kind if self._phase is Phase.SELECTION else Kind.PICK
        return self._act(side, hero_id, kind)

    def ban(self, side: Side, hero_id: str) -> ActionResult:
        return self._act(side, hero_id, Kind.BAN)

    def pick(self, side: Side, hero_id: str) -> ActionResult:
        return self._act(side, hero_id, Kind.PICK)

    def _act(self, side: Side, hero: str, kind: Kind) -> ActionResult:
        time = self._now()
        requested = self._step
        self._advance(time)
        if self._step != requested:
            return ActionResult(False, "ACTION_EXPIRED")
        if self._phase is not Phase.SELECTION or self._order[self._step].kind is not kind:
            return ActionResult(False, "WRONG_PHASE")
        if self._order[self._step].side is not side:
            return ActionResult(False, "WRONG_SIDE")
        if not self._unused(hero):
            return ActionResult(False, "UNAVAILABLE_HERO")
        if not self._legal(hero):
            return ActionResult(False, "ROSTER_WOULD_BE_IMPOSSIBLE")
        self._commit(hero, False, time - self._started, time)
        return ActionResult(True, "SUCCESS")

    def _commit(self, hero: str, automatic: bool, elapsed: int, time: int) -> None:
        action = self._order[self._step]
        self._reserve[action.side] -= max(0, elapsed - ACTION_NS)
        if action.kind is Kind.BAN:
            self._bans.append(hero)
        else:
            self._rosters[action.side].append(hero)
        self._actions.append(Action(self._step, action.side, action.kind, hero, automatic, elapsed))
        self._step += 1
        self._started = time
        if self._step == len(self._order):
            self._phase = Phase.PREPARATION

    def placement_targets(self, side: Side, hero_id: str) -> tuple[Position, ...]:
        if self._phase is not Phase.PREPARATION or hero_id not in self._rosters.get(side, []):
            return ()
        return tuple(
            p
            for p in self.catalog.starting_squares(hero_id, side)
            if p not in self._assignments or self._assignments[p] == hero_id
        )

    def _placement_guard(self, side: Side, hero_id: str) -> ActionResult | None:
        self._advance(self._now())
        if self._phase is not Phase.PREPARATION:
            return ActionResult(False, "WRONG_PHASE")
        if hero_id not in self._rosters.get(side, []):
            return ActionResult(False, "NOT_SELECTED")
        return None

    def place(self, side: Side, hero_id: str, square: Position) -> ActionResult:
        rejected = self._placement_guard(side, hero_id)
        if rejected is not None:
            return rejected
        if square not in self.catalog.starting_squares(hero_id, side):
            return ActionResult(False, "INVALID_SQUARE")
        if square in self._assignments and self._assignments[square] != hero_id:
            return ActionResult(False, "SQUARE_OCCUPIED")
        self._clear(hero_id)
        self._assignments[square] = hero_id
        return ActionResult(True, "SUCCESS")

    def _clear(self, hero: str) -> None:
        self._assignments = {p: h for p, h in self._assignments.items() if h != hero}

    def clear_placement(self, side: Side, hero_id: str) -> ActionResult:
        rejected = self._placement_guard(side, hero_id)
        if rejected is not None:
            return rejected
        self._clear(hero_id)
        return ActionResult(True, "SUCCESS")

    def _finish_preparation(self) -> None:
        for side in Side:
            for hero in self._rosters[side]:
                if hero not in self._assignments.values():
                    self._assignments[self.placement_targets(side, hero)[0]] = hero
        self._completed = CompletedDraft(
            tuple(self._bans),
            {s: tuple(v) for s, v in self._rosters.items()},
            self._assignments,
            self.catalog,
        )
        self._phase = Phase.COMPLETE

    def completed_draft(self) -> CompletedDraft:
        self._advance(self._now())
        if self._completed is None:
            raise ValueError("Preparation has not finished")
        return self._completed
