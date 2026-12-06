import json

from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldState
from mobachess_core.economy.income import finish_turn_income
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.state.models import GameEvent, GameMode, Position, Side


def complete(match: Game, column: int) -> None:
    side = match.snapshot().active
    source = Position(1 if side is Side.WHITE else 6, column)
    target = Position(2 if side is Side.WHITE else 5, column)
    actor = next(p for p in match.snapshot().pieces if p.position == source)
    assert match.move(side, actor.id, target).accepted
    assert match.end_turn(side).accepted


def test_income_every_third_completed_turn_is_independent_for_both_sides() -> None:
    match = Game(clock=lambda: 0)
    for index in range(12):
        side = match.snapshot().active
        assert not match.end_turn(side).accepted
        complete(match, index // 2)
        economy = match.snapshot().economy
        assert economy.white_halves == ((index + 2) // 2 // 3) * 4
        assert economy.black_halves == ((index + 1) // 2 // 3) * 4
        assert not match.end_turn(side).accepted
        assert match.snapshot().economy == economy
    assert len(match.snapshot().economy.history) == 4
    assert all(change.kind == "INCOME" for change in match.snapshot().economy.history)


def test_checkpoint_before_and_after_income_preserves_schedule_without_double_payment() -> None:
    match = Game(clock=lambda: 0)
    for index in range(4):
        complete(match, index // 2)
    restored = Game.restore_state(
        decode_value(json.loads(json.dumps(encode_value(match.export_state())))), clock=lambda: 0
    )
    for candidate in (match, restored):
        complete(candidate, 2)
        assert candidate.snapshot().economy.white_halves == 4
    assert restored.snapshot() == match.snapshot()
    restored = Game.restore_state(
        decode_value(json.loads(json.dumps(encode_value(restored.export_state())))), clock=lambda: 0
    )
    complete(restored, 2)
    assert restored.snapshot().economy.white_halves == 4
    assert restored.snapshot().economy.black_halves == 4


def test_skipped_turn_does_not_count_as_completed_own_turn() -> None:
    events = (
        GameEvent(1, "END_TURN", 1),
        GameEvent(2, "MECHANIC_EFFECT", 3, effect_type="turnFlow.skipped"),
        GameEvent(3, "END_TURN", 3),
    )
    economy = GoldState()
    assert finish_turn_income(economy, Side.WHITE, 5, events) == economy
    events += (GameEvent(4, "END_TURN", 5),)
    result = finish_turn_income(economy, Side.WHITE, 7, events)
    assert result.white_halves == 4 and result.black_halves == 0


def test_classic_moves_do_not_pay_moba_income() -> None:
    match = Game(mode=GameMode.CLASSIC, clock=lambda: 0)
    for index in range(6):
        side = match.snapshot().active
        actor = next(
            p
            for p in match.snapshot().pieces
            if p.position == Position(1 if side is Side.WHITE else 6, index // 2)
        )
        assert match.move(
            side, actor.id, Position(2 if side is Side.WHITE else 5, index // 2)
        ).accepted
    assert match.snapshot().economy == GoldState()


def test_disabled_economy_and_read_only_queries_do_not_pay() -> None:
    disabled = GoldState(enabled=False)
    assert finish_turn_income(disabled, Side.WHITE, 5, ()) == disabled
    match = Game(clock=lambda: 0)
    for index in range(4):
        complete(match, index // 2)
    before = match.snapshot()
    match.visible_legal_moves(Side.WHITE, 11)
    match.tick()
    assert match.snapshot().economy == before.economy
    assert decode_value(encode_value(before.mechanics)).get(GOLD) == before.economy
