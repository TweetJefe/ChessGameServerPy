from pathlib import Path
from uuid import uuid4

import pytest
from mobachess_core.draft.session import MatchDraft
from mobachess_core.draft.state import Phase
from mobachess_core.state.models import Side
from mobachess_server.draft.domain import DraftTranscript
from mobachess_server.draft.local_store import LocalDraftTranscriptStore
from mobachess_server.draft.service import DraftService


@pytest.mark.asyncio
async def test_real_auto_actions_survive_completion_and_roundtrip(tmp_path: Path) -> None:
    now = [0]
    store = LocalDraftTranscriptStore(tmp_path)
    service = DraftService(str(uuid4()), MatchDraft(clock=lambda: now[0]), store)
    now[0] = 1000_000_000_000
    await service.tick()
    transcript = service.transcript
    assert transcript is not None
    assert transcript.phase is Phase.COMPLETE
    assert len(transcript.actions) == 16
    assert all(item.automatic for item in transcript.actions)
    assert transcript.actions[2].kind.value == "PICK"
    assert transcript.actions[4].kind.value == "BAN"
    assert transcript.rules_version == "match-draft-v2"
    assert store.load(service.match_id) == transcript
    await service.completed_draft()
    await service.tick()
    assert service.transcript == transcript


@pytest.mark.asyncio
async def test_storage_failure_leaves_live_draft_unchanged(tmp_path: Path) -> None:
    class BrokenStore:
        def save(self, transcript: DraftTranscript) -> None:
            raise OSError("disk unavailable")

    draft = MatchDraft(clock=lambda: 0)
    before = draft.snapshot()
    service = DraftService(str(uuid4()), draft, BrokenStore())
    with pytest.raises(OSError):
        await service.choose(Side.WHITE, draft.available_heroes()[0])
    assert service.snapshot() == before
    assert service.transcript is None


@pytest.mark.asyncio
async def test_expired_rejected_command_still_archives_real_automatic_action(
    tmp_path: Path,
) -> None:
    now = [0]
    draft = MatchDraft(clock=lambda: now[0])
    hero = draft.available_heroes()[0]
    store = LocalDraftTranscriptStore(tmp_path)
    service = DraftService(str(uuid4()), draft, store)
    now[0] = 80_000_000_000
    result = await service.choose(Side.WHITE, hero)
    assert not result.accepted and result.code == "ACTION_EXPIRED"
    transcript = store.load(service.match_id)
    assert transcript is not None
    assert len(transcript.actions) == 1
    assert transcript.actions[0].automatic
    assert transcript.actions[0].elapsed_ns == 80_000_000_000


def test_missing_transcript_is_distinct_from_known_empty(tmp_path: Path) -> None:
    store = LocalDraftTranscriptStore(tmp_path)
    match_id = str(uuid4())
    assert store.load(match_id) is None
    empty = DraftTranscript.capture(match_id, MatchDraft(clock=lambda: 0).snapshot())
    store.save(empty)
    assert store.load(match_id) == empty
    assert store.load(match_id).actions == ()


@pytest.mark.asyncio
async def test_completion_cannot_bypass_durable_transition(tmp_path: Path) -> None:
    class SwitchableStore(LocalDraftTranscriptStore):
        broken = False

        def save(self, transcript: DraftTranscript) -> None:
            if self.broken:
                raise OSError("disk unavailable")
            super().save(transcript)

    now = [0]
    store = SwitchableStore(tmp_path)
    service = DraftService(str(uuid4()), MatchDraft(clock=lambda: now[0]), store)
    now[0] = 440_000_000_000
    await service.tick()
    assert service.snapshot().phase is Phase.PREPARATION
    before = service.snapshot()
    store.broken = True
    now[0] += 60_000_000_000
    with pytest.raises(OSError):
        await service.completed_draft()
    assert service.snapshot() == before
    assert store.load(service.match_id).phase is Phase.PREPARATION
    store.broken = False
    completed = await service.completed_draft()
    assert len(completed.assignments) == 10
    assert service.snapshot().phase is Phase.COMPLETE
    assert store.load(service.match_id).phase is Phase.COMPLETE
    assert len(store.load(service.match_id).actions) == 16


@pytest.mark.asyncio
async def test_version_ignores_clock_only_ticks_rejections_and_repeated_queries(
    tmp_path: Path,
) -> None:
    now = [0]
    reads = [0]

    def clock() -> int:
        reads[0] += 1
        return now[0]

    service = DraftService(
        str(uuid4()), MatchDraft(clock=clock), LocalDraftTranscriptStore(tmp_path)
    )
    assert service.version == 1
    now[0] = 30_123_456_789
    await service.tick()
    assert service.version == 1
    before = service.snapshot()
    reads_before = reads[0]
    service.available_heroes()
    service.placement_targets(Side.WHITE, "PUDGE")
    assert service.snapshot() == before and reads[0] == reads_before
    assert not (await service.pick(Side.WHITE, "PUDGE")).accepted
    assert service.version == 1
    assert (await service.ban(Side.WHITE, "PUDGE")).accepted
    assert service.version == 2
    assert not (await service.ban(Side.WHITE, "IZBA")).accepted
    assert service.version == 2
    await service.tick()
    assert service.version == 2


@pytest.mark.asyncio
async def test_version_increments_for_real_auto_action_even_when_command_expires(
    tmp_path: Path,
) -> None:
    now = [0]
    service = DraftService(
        str(uuid4()), MatchDraft(clock=lambda: now[0]), LocalDraftTranscriptStore(tmp_path)
    )
    now[0] = 80_000_000_000
    result = await service.ban(Side.WHITE, service.available_heroes()[0])
    assert result.code == "ACTION_EXPIRED" and not result.accepted
    assert service.version == 2 and service.snapshot().actions[0].automatic
    await service.tick()
    assert service.version == 2


@pytest.mark.asyncio
async def test_structural_version_and_placement_wait_for_successful_storage(tmp_path: Path) -> None:
    class SwitchableStore(LocalDraftTranscriptStore):
        broken = False
        writes = 0

        def save(self, transcript: DraftTranscript) -> None:
            self.writes += 1
            if self.broken:
                raise OSError("disk unavailable")
            super().save(transcript)

    now = [0]
    store = SwitchableStore(tmp_path)
    service = DraftService(str(uuid4()), MatchDraft(clock=lambda: now[0]), store)
    store.broken = True
    with pytest.raises(OSError):
        await service.ban(Side.WHITE, service.available_heroes()[0])
    assert service.version == 1 and not service.snapshot().actions
    store.broken = False
    while service.snapshot().phase is Phase.SELECTION:
        expected = service.snapshot().expected
        assert expected is not None
        assert (await service.choose(expected.side, service.available_heroes()[0])).accepted
    assert service.version == 17
    hero = service.snapshot().rosters[Side.WHITE][0]
    target = service.placement_targets(Side.WHITE, hero)[0]
    before = service.snapshot()
    store.broken = True
    with pytest.raises(OSError):
        await service.place(Side.WHITE, hero, target)
    assert service.snapshot() == before and service.version == 17
    store.broken = False
    assert (await service.place(Side.WHITE, hero, target)).accepted
    assert service.version == 18
    writes = store.writes
    assert (await service.place(Side.WHITE, hero, target)).accepted
    assert service.version == 18 and store.writes == writes
    assert (await service.clear_placement(Side.WHITE, hero)).accepted
    assert service.version == 19
    now[0] = 60_000_000_000
    await service.completed_draft()
    assert service.version == 20
    await service.tick()
    assert service.version == 20


@pytest.mark.asyncio
async def test_draft_view_is_pure_recipient_specific_and_uses_floor_milliseconds(
    tmp_path: Path,
) -> None:
    from mobachess_server.draft.views import draft_view

    now = [0]
    reads = [0]

    def clock() -> int:
        reads[0] += 1
        return now[0]

    service = DraftService(
        str(uuid4()), MatchDraft(clock=clock), LocalDraftTranscriptStore(tmp_path)
    )
    now[0] = 30_123_456_789
    await service.tick()
    before, calls, version = service.snapshot(), reads[0], service.version
    white = draft_view(service, Side.WHITE)
    black = draft_view(service, Side.BLACK)
    assert white["expected"] == {"side": "WHITE", "kind": "BAN"}
    assert white["viewer_side"] == "WHITE" and black["viewer_side"] == "BLACK"
    assert white["available_heroes"] == list(service.available_heroes())
    assert black["available_heroes"] == []
    assert white["clocks"] == {
        "action_ms": 0,
        "reserve_ms": {"WHITE": 49876, "BLACK": 60000},
        "preparation_ms": 0,
    }
    assert white["quotas"] == {"PAWN": 2, "BISHOP": 1, "KNIGHT": 1, "ROOK": 1}
    assert len(white["catalog"]) == 18 and len(white["order"]) == 16
    assert white["actions"] == [] and white["placement_targets"] == {}
    assert service.snapshot() == before and reads[0] == calls and service.version == version
    assert (await service.ban(Side.WHITE, "PUDGE")).accepted
    view = draft_view(service, Side.BLACK)
    assert view["actions"] == [
        {
            "index": 0,
            "side": "WHITE",
            "kind": "BAN",
            "hero_id": "PUDGE",
            "automatic": False,
            "elapsed_ms": 30123,
        }
    ]


@pytest.mark.asyncio
async def test_preparation_view_hides_opponent_assignments_until_completion(tmp_path: Path) -> None:
    from mobachess_server.draft.views import draft_view

    now = [0]
    service = DraftService(
        str(uuid4()), MatchDraft(clock=lambda: now[0]), LocalDraftTranscriptStore(tmp_path)
    )
    while service.snapshot().phase is Phase.SELECTION:
        expected = service.snapshot().expected
        assert expected is not None
        await service.choose(expected.side, service.available_heroes()[0])
    for side in Side:
        hero = service.snapshot().rosters[side][0]
        square = service.placement_targets(side, hero)[0]
        assert (await service.place(side, hero, square)).accepted
    before, version = service.snapshot(), service.version
    for side in Side:
        view = draft_view(service, side)
        assert view["phase"] == "PREPARATION" and view["expected"] is None
        assert view["available_heroes"] == []
        assert set(view["placement_targets"]) == set(before.rosters[side])
        assert view["rosters"] == {color.value: list(before.rosters[color]) for color in Side}
        assert view["assignments"] == [
            {
                "hero_id": hero,
                "side": side.value,
                "square": {"row": square.row, "column": square.column},
            }
            for square, hero in before.assignments.items()
            if hero in before.rosters[side]
        ]
        assert view["clocks"]["preparation_ms"] == 60000
    assert service.snapshot() == before and service.version == version
    assert len(service.snapshot().assignments) == 2

    now[0] = 60_000_000_000
    await service.tick()
    assert service.snapshot().phase is Phase.COMPLETE
    white, black = draft_view(service, Side.WHITE), draft_view(service, Side.BLACK)
    assert len(white["assignments"]) == 10
    assert white["assignments"] == black["assignments"]


@pytest.mark.asyncio
async def test_checkpoint_always_attempts_storage_without_clock_state_or_version_changes(
    tmp_path: Path,
) -> None:
    class SwitchableStore(LocalDraftTranscriptStore):
        broken = False
        writes = 0

        def save(self, transcript: DraftTranscript) -> None:
            self.writes += 1
            if self.broken:
                raise OSError("disk unavailable")
            super().save(transcript)

    now = [0]
    reads = [0]

    def clock() -> int:
        reads[0] += 1
        return now[0]

    store = SwitchableStore(tmp_path)
    service = DraftService(str(uuid4()), MatchDraft(clock=clock), store)
    before, calls, version = service.snapshot(), reads[0], service.version
    now[0] = 1000_000_000_000
    store.broken = True
    with pytest.raises(OSError):
        await service.checkpoint()
    assert service.transcript is None
    assert service.snapshot() == before and reads[0] == calls and service.version == version
    store.broken = False
    await service.checkpoint()
    transcript = store.load(service.match_id)
    assert (
        transcript is not None and transcript.actions == () and transcript.phase is Phase.SELECTION
    )
    assert service.transcript == transcript
    assert service.snapshot() == before and reads[0] == calls and service.version == version
    # An equal cached transcript must not bypass the next storage-health probe.
    store.broken = True
    with pytest.raises(OSError):
        await service.checkpoint()
    assert store.writes == 3 and service.transcript == transcript
    assert service.snapshot() == before and reads[0] == calls and service.version == version


@pytest.mark.asyncio
async def test_live_draft_service_recovers_version_transcript_and_paused_reserve(
    tmp_path: Path,
) -> None:
    import json

    from mobachess_core.persistence.codec import decode_value, encode_value

    now = [0]
    reads = [0]

    def clock() -> int:
        reads[0] += 1
        return now[0]

    store = LocalDraftTranscriptStore(tmp_path)
    service = DraftService(str(uuid4()), MatchDraft(clock=clock), store)
    now[0] = 30_000_000_000
    assert (await service.ban(Side.WHITE, service.available_heroes()[0])).accepted
    before, calls = service.snapshot(), reads[0]
    state = decode_value(json.loads(json.dumps(encode_value(service.export_state()))))
    assert reads[0] == calls
    fresh = [1_000_000_000_000]
    restored = DraftService.restore_state(state, store, clock=lambda: fresh[0])
    assert restored.snapshot() == before and restored.version == service.version == 2
    assert restored.transcript == service.transcript
    now[0] += 25_000_000_000
    fresh[0] += 25_000_000_000
    hero = service.available_heroes()[0]
    assert await restored.ban(Side.BLACK, hero) == await service.ban(Side.BLACK, hero)
    assert restored.snapshot() == service.snapshot() and restored.version == service.version == 3
    broken = dict(service.export_state(), version=0)
    with pytest.raises(ValueError):
        DraftService.restore_state(broken, store, clock=lambda: 0)
