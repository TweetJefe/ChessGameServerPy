"""Historical completed 15-second drafts stay valid after the 60-second default."""

from dataclasses import replace

import pytest
from mobachess_core.draft.session import MatchDraft
from mobachess_core.draft.state import Phase
from mobachess_core.persistence.codec import decode_value, encode_value


@pytest.mark.parametrize("complete", [False, True])
def test_v1_preparation_checkpoint_survives_new_budget(monkeypatch, complete):
    now = [0]
    with monkeypatch.context() as legacy:
        legacy.setattr("mobachess_core.draft.session.PREPARATION_NS", 15_000_000_000)
        draft = MatchDraft(clock=lambda: now[0])
        while draft.snapshot().phase is Phase.SELECTION:
            expected = draft.snapshot().expected
            assert draft.choose(expected.side, draft.available_heroes()[0]).accepted
        now[0] = (15 if complete else 10) * 1_000_000_000
        draft.tick()
        saved = decode_value(encode_value(draft.export_state()))
    restored = MatchDraft.restore_state(saved, clock=lambda: 0)
    if complete:
        assert restored.snapshot().phase is Phase.COMPLETE
        assert restored.completed_draft() == saved.completed
        assert dict(restored.snapshot().assignments) == dict(saved.assignments)
        assert restored.export_state() == saved
        with pytest.raises(ValueError, match="Premature"):
            MatchDraft.restore_state(replace(saved, elapsed_ns=14_000_000_000), clock=lambda: 0)
    else:
        assert restored.snapshot().phase is Phase.PREPARATION
        assert restored.snapshot().preparation_ns == 50_000_000_000
