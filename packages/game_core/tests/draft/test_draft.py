"""MatchDraft behavior from Java MatchDraftTest and DraftCatalog registrations."""

from collections import Counter
from dataclasses import FrozenInstanceError, replace

import pytest
from mobachess_core.draft.catalog import BUILTIN_HEROES, DraftCatalog, HeroDescriptor
from mobachess_core.draft.session import ACTION_NS, ORDER, PREPARATION_NS, MatchDraft
from mobachess_core.draft.state import Phase
from mobachess_core.state.models import Body, Position, Side

NS = 1_000_000_000


class Clock:
    def __init__(self) -> None:
        self.now = 0

    def __call__(self) -> int:
        return self.now


def choose(draft: MatchDraft, *heroes: str) -> None:
    for hero in heroes:
        expected = draft.snapshot().expected
        assert expected is not None
        assert draft.choose(expected.side, hero).code == "SUCCESS"


def fill(draft: MatchDraft) -> None:
    while draft.snapshot().phase is Phase.SELECTION:
        choose(draft, draft.available_heroes()[0])


def test_catalog_exact_ids_order_roles_and_placements() -> None:
    catalog = DraftCatalog()
    assert catalog.heroes == (
        "PUDGE",
        "LUMESHARD",
        "BOUNTY_CROW",
        "BOLOTNIK",
        "IZBA",
        "GINSENG",
        "FAUN",
        "ARES",
        "CLOWNGANGER",
        "MOLEMINER",
        "ZEUS",
        "CHRONOMLIN",
        "KIKIMORA",
        "SUN_WUKONG",
        "STRIX",
        "PHOENIX",
        "LESHY",
        "SHIVA",
    )
    assert tuple(d.draft_order for d in catalog.definitions) == tuple(range(1, 19))
    assert Counter(d.role for d in catalog.definitions) == {
        Body.ROOK: 4,
        Body.BISHOP: 4,
        Body.KNIGHT: 4,
        Body.PAWN: 6,
    }
    assert catalog.definition("PUDGE").display_name == "Ebisu"
    assert catalog.starting_squares("PUDGE", Side.WHITE) == (Position(0, 0), Position(0, 7))
    assert catalog.starting_squares("GINSENG", Side.BLACK) == (Position(7, 2), Position(7, 5))
    assert catalog.starting_squares("PHOENIX", Side.BLACK) == (Position(7, 1), Position(7, 6))
    assert catalog.starting_squares("LESHY", Side.WHITE) == tuple(Position(1, c) for c in range(8))
    assert catalog.starting_squares("BABA_YAGA", Side.WHITE) == ()


def test_exact_mixed_order_quotas_and_immutable_history() -> None:
    draft = MatchDraft(clock=lambda: 0)
    assert tuple(s.side.value[0] + s.kind.value[0] for s in ORDER) == (
        "WB",
        "BB",
        "BP",
        "WP",
        "BB",
        "WB",
        "WP",
        "BP",
        "BP",
        "WP",
        "WB",
        "BB",
        "WP",
        "BP",
        "BP",
        "WP",
    )
    before = draft.snapshot()
    fill(draft)
    snap = draft.snapshot()
    assert snap.phase is Phase.PREPARATION and snap.expected is None
    assert len(snap.bans) == 6 and len(snap.actions) == 16 and not snap.assignments
    assert tuple(a.index for a in snap.actions) == tuple(range(16))
    assert tuple((a.side, a.kind) for a in snap.actions) == tuple((s.side, s.kind) for s in ORDER)
    assert all(not a.automatic and a.elapsed_ns == 0 for a in snap.actions)
    for side in Side:
        assert Counter(snap.catalog.definition(h).role for h in snap.rosters[side]) == {
            Body.PAWN: 2,
            Body.BISHOP: 1,
            Body.KNIGHT: 1,
            Body.ROOK: 1,
        }
    assert before.actions == () and before.rosters[Side.WHITE] == ()
    with pytest.raises(TypeError):
        snap.rosters[Side.WHITE] = ()  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        snap.actions[0].hero = "SHIVA"  # type: ignore[misc]


def test_rejections_and_repeated_selection_do_not_add_actions() -> None:
    draft = MatchDraft(clock=lambda: 0)
    before = draft.snapshot()
    assert draft.ban(Side.BLACK, "PUDGE").code == "WRONG_SIDE"
    assert draft.pick(Side.WHITE, "PUDGE").code == "WRONG_PHASE"
    assert draft.ban(Side.WHITE, "BABA_YAGA").code == "UNAVAILABLE_HERO"
    assert before == draft.snapshot()
    assert draft.ban(Side.WHITE, "PUDGE").accepted
    after = draft.snapshot()
    assert draft.ban(Side.WHITE, "PUDGE").code == "WRONG_SIDE"
    assert draft.ban(Side.BLACK, "PUDGE").code == "UNAVAILABLE_HERO"
    assert draft.snapshot() == after


@pytest.mark.parametrize(
    ("prefix", "hero"),
    [
        (("FAUN", "BOLOTNIK", "BOUNTY_CROW", "MOLEMINER"), "CLOWNGANGER"),
        (("SHIVA", "ZEUS", "BOUNTY_CROW", "MOLEMINER"), "PUDGE"),
        (("SHIVA", "ZEUS", "FAUN", "CLOWNGANGER", "LUMESHARD", "GINSENG"), "PHOENIX"),
        (
            (
                "SHIVA",
                "ZEUS",
                "FAUN",
                "BOUNTY_CROW",
                "LUMESHARD",
                "ARES",
                "MOLEMINER",
                "GINSENG",
                "PUDGE",
            ),
            "CHRONOMLIN",
        ),
    ],
)
def test_feasibility_rejects_last_required_role_and_excess_picks(
    prefix: tuple[str, ...], hero: str
) -> None:
    draft = MatchDraft(clock=lambda: 0)
    choose(draft, *prefix)
    before = draft.snapshot()
    expected = before.expected
    assert expected is not None
    assert hero not in draft.available_heroes()
    assert draft.choose(expected.side, hero).code == "ROSTER_WOULD_BE_IMPOSSIBLE"
    assert draft.snapshot() == before


def test_pure_queries_and_reserve_persists_across_consecutive_actions() -> None:
    clock = Clock()
    draft = MatchDraft(clock=clock)
    before = draft.snapshot()
    clock.now = 30 * NS
    assert draft.snapshot() == before
    assert draft.available_heroes()
    assert draft.snapshot() == before
    snap = draft.tick()
    assert snap.reserve_ns[Side.WHITE] == 50 * NS and snap.action_ns == 0
    assert not snap.actions
    assert draft.tick() == snap
    choose(draft, "SHIVA", "ZEUS", "FAUN", "BOUNTY_CROW", "LUMESHARD", "GINSENG")
    assert draft.snapshot().action_ns == ACTION_NS
    clock.now += 25 * NS
    choose(draft, "ARES")
    assert draft.snapshot().reserve_ns[Side.WHITE] == 45 * NS
    assert draft.snapshot().actions[0].elapsed_ns == 30 * NS
    assert draft.snapshot().actions[-1].elapsed_ns == 25 * NS


def test_exact_boundary_and_consecutive_expiration() -> None:
    clock = Clock()
    draft = MatchDraft(clock=clock)
    choose(draft, "SHIVA", "ZEUS", "FAUN")
    clock.now = 80 * NS - 1
    assert not draft.tick().actions[-1].automatic
    clock.now += 1
    assert draft.pick(Side.WHITE, "BOUNTY_CROW").code == "ACTION_EXPIRED"
    snap = draft.snapshot()
    assert snap.step == 4 and len(snap.actions) == 4
    assert snap.expected == ORDER[4] and snap.action_ns == ACTION_NS
    assert snap.reserve_ns[Side.WHITE] == 0
    assert snap.actions[-1].automatic and snap.actions[-1].elapsed_ns == 80 * NS


def test_late_tick_catches_up_without_restarting_deadlines_and_freezes_history() -> None:
    clock = Clock()
    draft = MatchDraft(clock=clock)
    clock.now = 1000 * NS
    snap = draft.tick()
    assert snap.phase is Phase.COMPLETE and len(snap.assignments) == 10
    assert len(snap.actions) == 16 and all(a.automatic for a in snap.actions)
    assert [a.elapsed_ns for a in snap.actions] == [80 * NS, 80 * NS] + [20 * NS] * 14
    completed = draft.completed_draft()
    assert completed.assignments == snap.assignments
    assert completed.rosters == snap.rosters
    clock.now += 100 * NS
    assert draft.tick() == snap
    assert draft.completed_draft() == completed
    assert draft.choose(Side.WHITE, "PUDGE").code == "WRONG_PHASE"
    assert draft.snapshot().actions == snap.actions


def test_preparation_placement_validation_changes_and_autofill() -> None:
    clock = Clock()
    draft = MatchDraft(clock=clock)
    assert draft.placement_targets(Side.WHITE, "PUDGE") == ()
    fill(draft)
    selected = draft.snapshot()
    assert selected.preparation_ns == PREPARATION_NS == 60 * NS
    hero = selected.rosters[Side.WHITE][0]
    cells = draft.placement_targets(Side.WHITE, hero)
    assert cells
    assert draft.place(Side.WHITE, hero, Position(3, 3)).code == "INVALID_SQUARE"
    assert draft.place(Side.BLACK, hero, cells[0]).code == "NOT_SELECTED"
    assert draft.place(Side.WHITE, hero, cells[0]).accepted
    assert draft.clear_placement(Side.WHITE, hero).accepted
    assert not draft.snapshot().assignments
    assert draft.place(Side.WHITE, hero, cells[-1]).accepted
    clock.now = 15 * NS
    assert draft.tick().phase is Phase.PREPARATION
    clock.now = 59 * NS
    assert draft.tick().phase is Phase.PREPARATION
    with pytest.raises(ValueError, match="Preparation"):
        draft.completed_draft()
    clock.now = 60 * NS
    assert draft.place(Side.WHITE, hero, cells[0]).code == "WRONG_PHASE"
    result = draft.completed_draft()
    assert len(result.assignments) == 10 and result.assignments[cells[-1]] == hero
    assert draft.snapshot().actions == selected.actions


def test_pawns_cannot_share_square_and_relocation_removes_old_square() -> None:
    draft = MatchDraft(clock=lambda: 0)
    fill(draft)
    snap = draft.snapshot()
    pawns = [h for h in snap.rosters[Side.WHITE] if snap.catalog.definition(h).role is Body.PAWN]
    assert draft.place(Side.WHITE, pawns[0], Position(1, 0)).accepted
    assert draft.place(Side.WHITE, pawns[1], Position(1, 0)).code == "SQUARE_OCCUPIED"
    assert draft.place(Side.WHITE, pawns[0], Position(1, 1)).accepted
    assert Position(1, 0) not in draft.snapshot().assignments


def test_validated_custom_catalog_and_clock_regression() -> None:
    with pytest.raises(ValueError, match="Duplicate"):
        DraftCatalog((BUILTIN_HEROES[0], BUILTIN_HEROES[0]))
    with pytest.raises(ValueError, match="one supported"):
        HeroDescriptor("CUSTOM", "Custom", frozenset((Body.KING,)), 1)
    with pytest.raises(ValueError, match="cannot fill"):
        MatchDraft(catalog=DraftCatalog(BUILTIN_HEROES[:10]), clock=lambda: 0)
    altered = tuple(replace(d, draft_order=19 - d.draft_order) for d in BUILTIN_HEROES)
    custom = MatchDraft(catalog=DraftCatalog(altered), clock=lambda: 0)
    assert custom.available_heroes()[0] == "SHIVA"
    clock = Clock()
    draft = MatchDraft(clock=clock)
    clock.now = 5 * NS
    draft.tick()
    before = draft.snapshot()
    clock.now -= 1
    with pytest.raises(ValueError, match="backwards"):
        draft.tick()
    assert draft.snapshot() == before


def test_fork_isolates_commands_elapsed_time_and_catch_up_from_live_draft() -> None:
    clock = Clock()
    draft = MatchDraft(clock=clock)
    choose(draft, "SHIVA", "ZEUS")
    before = draft.snapshot()
    candidate = draft.fork()
    assert candidate is not draft and candidate.snapshot() == before
    assert candidate.catalog is draft.catalog
    clock.now = 30 * NS
    choose(candidate, "FAUN")
    assert candidate.snapshot().reserve_ns[Side.BLACK] == 50 * NS
    assert candidate.snapshot().rosters[Side.BLACK] == ("FAUN",)
    assert draft.snapshot() == before
    clock.now = 1000 * NS
    assert candidate.tick().phase is Phase.COMPLETE
    assert draft.snapshot() == before
    # Discarding an unpublished candidate leaves the original command path intact.
    clock.now = 0
    choose(draft, "BOUNTY_CROW")
    assert draft.snapshot().rosters[Side.BLACK] == ("BOUNTY_CROW",)
    assert candidate.snapshot().rosters[Side.BLACK] != draft.snapshot().rosters[Side.BLACK]


def test_fork_isolates_preparation_placement_and_clear() -> None:
    draft = MatchDraft(clock=lambda: 0)
    fill(draft)
    hero = draft.snapshot().rosters[Side.WHITE][0]
    cells = draft.placement_targets(Side.WHITE, hero)
    assert draft.place(Side.WHITE, hero, cells[0]).accepted
    before = draft.snapshot()
    candidate = draft.fork()
    assert candidate.clear_placement(Side.WHITE, hero).accepted
    assert candidate.place(Side.WHITE, hero, cells[-1]).accepted
    assert draft.snapshot() == before
    assert candidate.snapshot().assignments[cells[-1]] == hero
    assert draft.snapshot().assignments[cells[0]] == hero


def test_fork_after_completion_shares_only_immutable_values_and_does_not_read_clock() -> None:
    clock = Clock()
    reads = 0

    def counted_clock() -> int:
        nonlocal reads
        reads += 1
        return clock.now

    draft = MatchDraft(clock=counted_clock)
    clock.now = 1000 * NS
    before = draft.tick()
    completed = draft.completed_draft()
    reads_before = reads
    candidate = draft.fork()
    assert reads == reads_before
    assert candidate.snapshot() == before
    assert candidate.completed_draft() is completed
    assert candidate.choose(Side.WHITE, "PUDGE").code == "WRONG_PHASE"
    assert candidate.tick() == before
    assert draft.snapshot() == before
    with pytest.raises(TypeError):
        completed.assignments[Position(0, 0)] = "PUDGE"  # type: ignore[index]


@pytest.mark.parametrize("stage", ["action", "reserve", "preparation", "complete"])
def test_hold_clock_preserves_budgets_phase_history_and_recovery(stage: str) -> None:
    clock = Clock()
    draft = MatchDraft(clock)
    if stage in {"preparation", "complete"}:
        fill(draft)
        clock.now = 5 * NS if stage == "preparation" else PREPARATION_NS
    else:
        clock.now = 5 * NS if stage == "action" else 25 * NS
    draft.tick()
    frozen = draft.snapshot()
    recovery = draft.export_state()
    for _ in range(3):
        clock.now += 1000 * NS
        assert draft.hold_clock() == frozen
        assert draft.export_state() == recovery
    assert draft.fork().snapshot() == frozen
    restored = MatchDraft.restore_state(draft.export_state(), clock=clock)
    assert restored.snapshot() == frozen
    assert draft.tick() == frozen
    clock.now += NS
    advanced = draft.tick()
    if stage == "action":
        assert advanced.action_ns == frozen.action_ns - NS
    elif stage == "reserve":
        assert advanced.reserve_ns[Side.WHITE] == frozen.reserve_ns[Side.WHITE] - NS
    elif stage == "preparation":
        assert advanced.preparation_ns == frozen.preparation_ns - NS
    else:
        assert advanced == frozen


def test_hold_clock_rejects_backwards_clock_without_changing_draft() -> None:
    clock = Clock()
    draft = MatchDraft(clock)
    clock.now = 5 * NS
    draft.tick()
    frozen = draft.snapshot()
    clock.now -= 1
    with pytest.raises(ValueError, match="backwards"):
        draft.hold_clock()
    assert draft.snapshot() == frozen
