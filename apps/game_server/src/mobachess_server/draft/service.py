import asyncio
from collections.abc import Callable, Mapping
from time import monotonic_ns
from uuid import UUID

from mobachess_core.draft.session import MatchDraft
from mobachess_core.draft.state import Action, CompletedDraft, DraftSnapshot, Phase
from mobachess_core.persistence.recovery import MatchDraftState
from mobachess_core.state.models import ActionResult, Position, Side

from mobachess_server.draft.ports import DraftTranscriptStore

from ..infrastructure.async_tasks import complete_before_cancel
from .domain import DraftTranscript


class DraftService:
    """Сохраняет фактические действия до публикации принятого состояния драфта."""

    def __init__(self, match_id: str, draft: MatchDraft, store: DraftTranscriptStore) -> None:
        self.match_id = match_id
        self._draft = draft
        self._store = store
        self._lock = asyncio.Lock()
        self._transcript: DraftTranscript | None = None
        self._version = 1

    def export_state(self) -> dict[str, object]:
        transcript = self._transcript
        return {
            "match_id": self.match_id,
            "core_state": self._draft.export_state(),
            "version": self._version,
            "transcript": None
            if transcript is None
            else {
                "match_id": transcript.match_id,
                "actions": transcript.actions,
                "phase": transcript.phase.value,
                "catalog_ids": transcript.catalog_ids,
                "catalog_version": transcript.catalog_version,
                "rules_version": transcript.rules_version,
                "schema_version": transcript.schema_version,
            },
        }

    @classmethod
    def restore_state(
        cls,
        data: Mapping[str, object],
        store: DraftTranscriptStore,
        *,
        clock: Callable[[], int] = monotonic_ns,
    ) -> "DraftService":
        if set(data) != {"match_id", "core_state", "version", "transcript"}:
            raise ValueError("Invalid draft service recovery fields")
        match_id, core, version = data["match_id"], data["core_state"], data["version"]
        if (
            not isinstance(match_id, str)
            or not isinstance(core, MatchDraftState)
            or type(version) is not int
            or version < 1
        ):
            raise ValueError("Invalid draft service recovery state")
        UUID(match_id)
        draft = MatchDraft.restore_state(core, clock=clock)
        service = cls(match_id, draft, store)
        raw = data["transcript"]
        if raw is not None:
            if not isinstance(raw, dict) or set(raw) != {
                "match_id",
                "actions",
                "phase",
                "catalog_ids",
                "catalog_version",
                "rules_version",
                "schema_version",
            }:
                raise ValueError("Invalid restored draft transcript")
            if (
                not isinstance(raw["actions"], tuple)
                or any(type(a) is not Action for a in raw["actions"])
                or not isinstance(raw["catalog_ids"], tuple)
                or any(type(i) is not str for i in raw["catalog_ids"])
                or type(raw["phase"]) is not str
                or type(raw["match_id"]) is not str
                or type(raw["catalog_version"]) is not str
                or type(raw["rules_version"]) is not str
                or type(raw["schema_version"]) is not int
            ):
                raise ValueError("Invalid restored transcript field types")
            transcript = DraftTranscript(
                match_id=raw["match_id"],
                actions=raw["actions"],
                phase=Phase(raw["phase"]),
                catalog_ids=raw["catalog_ids"],
                catalog_version=raw["catalog_version"],
                rules_version=raw["rules_version"],
                schema_version=raw["schema_version"],
            )
            if transcript != DraftTranscript.capture(match_id, draft.snapshot()):
                raise ValueError("Restored transcript differs from live draft")
            service._transcript = transcript
        service._version = version
        return service

    def snapshot(self) -> DraftSnapshot:
        return self._draft.snapshot()

    @property
    def version(self) -> int:
        return self._version

    def available_heroes(self) -> tuple[str, ...]:
        return self._draft.available_heroes()

    def placement_targets(self, side: Side, hero: str) -> tuple[Position, ...]:
        return self._draft.placement_targets(side, hero)

    @staticmethod
    def _structure(snapshot: DraftSnapshot) -> tuple[object, ...]:
        return (
            snapshot.phase,
            snapshot.step,
            snapshot.bans,
            snapshot.rosters,
            snapshot.assignments,
            snapshot.actions,
        )

    @property
    def transcript(self) -> DraftTranscript | None:
        return self._transcript

    @complete_before_cancel
    async def _transition(self, command: Callable[[MatchDraft], ActionResult]) -> ActionResult:
        async with self._lock:
            candidate = self._draft.fork()
            result = command(candidate)
            snapshot = candidate.snapshot()
            structural_change = self._structure(snapshot) != self._structure(self._draft.snapshot())
            transcript = DraftTranscript.capture(self.match_id, snapshot)
            if structural_change or transcript != self._transcript:
                await asyncio.to_thread(self._store.save, transcript)
            self._draft = candidate
            self._transcript = transcript
            if structural_change:
                self._version += 1
            return result

    @complete_before_cancel
    async def checkpoint(self) -> None:
        """Проверяет сохранение текущего журнала без чтения часов и смены версии."""
        async with self._lock:
            transcript = DraftTranscript.capture(self.match_id, self._draft.snapshot())
            await asyncio.to_thread(self._store.save, transcript)
            self._transcript = transcript

    async def tick(self) -> DraftSnapshot:
        def advance(draft: MatchDraft) -> ActionResult:
            draft.tick()
            return ActionResult(True, "SUCCESS")

        await self._transition(advance)
        return self.snapshot()

    @complete_before_cancel
    async def hold_clock(self) -> DraftSnapshot:
        """Reanchor a paused clock without writing unchanged draft history.

        The room checkpoint persists these anchors. No accepted action or
        transcript changes here, even when the initial archive save failed.
        """
        async with self._lock:
            candidate = self._draft.fork()
            snapshot = candidate.hold_clock()
            self._draft = candidate
            return snapshot

    async def ban(self, side: Side, hero: str) -> ActionResult:
        return await self._transition(lambda draft: draft.ban(side, hero))

    async def pick(self, side: Side, hero: str) -> ActionResult:
        return await self._transition(lambda draft: draft.pick(side, hero))

    async def choose(self, side: Side, hero: str) -> ActionResult:
        return await self._transition(lambda draft: draft.choose(side, hero))

    async def place(self, side: Side, hero: str, square: Position) -> ActionResult:
        return await self._transition(lambda draft: draft.place(side, hero, square))

    async def clear_placement(self, side: Side, hero: str) -> ActionResult:
        return await self._transition(lambda draft: draft.clear_placement(side, hero))

    async def completed_draft(self) -> CompletedDraft:
        snapshot = await self.tick()
        if snapshot.phase is not Phase.COMPLETE:
            raise ValueError("Preparation has not finished")
        return CompletedDraft(
            snapshot.bans, snapshot.rosters, snapshot.assignments, snapshot.catalog
        )
