import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from mobachess_core.draft.session import MatchDraft
from mobachess_core.draft.state import CURRENT_DRAFT_RULES, LEGACY_DRAFT_RULES, Phase
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.state.models import Side
from mobachess_server.draft.domain import DraftTranscript
from mobachess_server.draft.local_store import LocalDraftTranscriptStore
from mobachess_server.draft.service import DraftService
from mobachess_server.draft.views import draft_view


class MemoryTranscripts:
    def save(self, transcript: DraftTranscript) -> None:
        self.transcript = transcript


@pytest.mark.asyncio
@pytest.mark.parametrize("schema", [True, 1.0])
async def test_restored_transcript_schema_must_be_an_exact_integer(schema: Any) -> None:
    service = DraftService(str(uuid4()), MatchDraft(clock=lambda: 0), MemoryTranscripts())
    assert (await service.ban(Side.WHITE, service.available_heroes()[0])).accepted
    state: Any = decode_value(encode_value(service.export_state()))
    state["transcript"]["schema_version"] = schema
    if type(schema) is bool:
        state = decode_value(json.loads(json.dumps(encode_value(state))))
    with pytest.raises(ValueError):
        DraftService.restore_state(state, MemoryTranscripts(), clock=lambda: 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["match_id", "catalog_version", "rules_version"])
@pytest.mark.parametrize("value", [None, True, 1, [], {}])
async def test_malformed_restored_transcript_fields_raise_value_error(
    field: str, value: Any
) -> None:
    service = DraftService(str(uuid4()), MatchDraft(clock=lambda: 0), MemoryTranscripts())
    await service.tick()
    state: Any = decode_value(encode_value(service.export_state()))
    state["transcript"][field] = value
    with pytest.raises(ValueError):
        DraftService.restore_state(state, MemoryTranscripts(), clock=lambda: 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("rules_version", [LEGACY_DRAFT_RULES, CURRENT_DRAFT_RULES])
@pytest.mark.parametrize("offset", [-1, 0, 1])
async def test_each_selection_deadline_and_preparation_continue_after_real_archive_restart(
    tmp_path: Path, offset: int, rules_version: str
) -> None:
    now = [0]
    store = LocalDraftTranscriptStore(tmp_path)
    match = str(uuid4())
    service = DraftService(
        match, MatchDraft(clock=lambda: now[0], rules_version=rules_version), store
    )

    def restart() -> None:
        nonlocal service
        before, version = service.snapshot(), service.version
        archive = store.load(match)
        assert archive is not None and archive.rules_version == rules_version
        core = service.export_state()["core_state"]
        encoded = encode_value(core)
        assert StateEncoder().encode(core) == encoded
        if rules_version == LEGACY_DRAFT_RULES:
            assert "rules_version" not in encoded["value"]["fields"]
        else:
            assert encoded["value"]["fields"]["rules_version"] == rules_version
        state: Any = decode_value(json.loads(json.dumps(encode_value(service.export_state()))))
        now[0] = 0  # New monotonic anchor; downtime does not consume reserve.
        service = DraftService.restore_state(state, store, clock=lambda: now[0])
        assert service.snapshot() == before and service.version == version
        assert service.transcript == archive
        if service.snapshot().step == 4:
            # Both versions have the same four accepted actions and different next steps.
            expected = (
                {"side": "WHITE", "kind": "PICK"}
                if rules_version == LEGACY_DRAFT_RULES
                else {"side": "BLACK", "kind": "BAN"}
            )
            for side in Side:
                view: Any = draft_view(service, side)
                assert view["order"][4] == view["expected"] == expected

    for step in range(16):
        snapshot = service.snapshot()
        assert snapshot.expected is not None
        now[0] += snapshot.action_ns + snapshot.reserve_ns[snapshot.expected.side] + offset
        result = await service.choose(snapshot.expected.side, service.available_heroes()[-1])
        assert result.accepted is (offset < 0)
        assert result.code == ("SUCCESS" if offset < 0 else "ACTION_EXPIRED")
        assert service.snapshot().step == step + 1
        assert service.snapshot().actions[-1].automatic is (offset >= 0)
        archive = store.load(match)
        assert archive is not None and len(archive.actions) == step + 1
        restart()

    snapshot = service.snapshot()
    assert snapshot.phase is Phase.PREPARATION
    now[0] += snapshot.preparation_ns - 1
    hero = snapshot.rosters[Side.WHITE][0]
    target = service.placement_targets(Side.WHITE, hero)[-1]
    assert (await service.place(Side.WHITE, hero, target)).accepted
    restart()
    assert service.snapshot().preparation_ns == 1
    now[0] = 1
    result = await service.clear_placement(Side.WHITE, hero)
    assert not result.accepted and result.code == "WRONG_PHASE"
    final = service.snapshot()
    assert final.phase is Phase.COMPLETE and len(final.assignments) == 10
    assert final.assignments[target] == hero
    restart()
    assert service.snapshot() == final
    archive = store.load(match)
    assert archive is not None and archive.phase is Phase.COMPLETE


@pytest.mark.asyncio
async def test_failed_automatic_transition_is_retried_once_then_restored(tmp_path: Path) -> None:
    class SwitchStore(LocalDraftTranscriptStore):
        broken = False

        def save(self, transcript: DraftTranscript) -> None:
            if self.broken:
                raise OSError("unavailable archive")
            super().save(transcript)

    now = [0]
    store = SwitchStore(tmp_path)
    service = DraftService(str(uuid4()), MatchDraft(clock=lambda: now[0]), store)
    await service.checkpoint()
    before = service.snapshot()
    now[0] = 80_000_000_000
    store.broken = True
    with pytest.raises(OSError):
        await service.ban(Side.WHITE, service.available_heroes()[0])
    assert service.snapshot() == before and service.version == 1
    archive = store.load(service.match_id)
    assert archive is not None and archive.actions == ()
    store.broken = False
    assert (await service.ban(Side.WHITE, service.available_heroes()[0])).code == "ACTION_EXPIRED"
    after = service.snapshot()
    assert len(after.actions) == 1 and after.actions[0].automatic
    state: Any = decode_value(encode_value(service.export_state()))
    restored = DraftService.restore_state(state, store, clock=lambda: 0)
    assert restored.snapshot() == after and restored.version == 2
    await restored.tick()
    archive = store.load(service.match_id)
    assert restored.snapshot() == after
    assert archive is not None and len(archive.actions) == 1
