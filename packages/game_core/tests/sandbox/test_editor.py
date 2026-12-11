"""Training edits preserve core invariants and run actual abilities/items."""

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD
from mobachess_core.items.state import ITEMS
from mobachess_core.items.turn_limits import ITEM_TURN_LIMITS
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.sandbox import editor
from mobachess_core.sandbox.policy import SANDBOX
from mobachess_core.state.models import Body, Position, Side

W, B = Side.WHITE, Side.BLACK


@pytest.mark.parametrize("entry", editor.catalog())
def test_catalog_every_entry_can_be_placed_and_saved(entry):
    g = editor.create_sandbox()
    placed = editor.place(g, Body(entry["body"]), entry["hero_id"], W, Position(3, 3))
    state = placed.snapshot()
    assert len([p for p in state.pieces if p.body is Body.KING and p.side is W]) == 1
    assert next(p for p in state.pieces if p.position == Position(3, 3)).hero_id == entry["hero_id"]
    restored = Game.restore_state(
        decode_value(encode_value(placed.export_state())), clock=lambda: 0
    )
    assert restored.snapshot() == state
    assert restored.snapshot().mechanics.get(SANDBOX).enabled
    assert len(g.snapshot().pieces) == 2


def test_editor_atomic_placement_king_clear_and_normal_game_guard():
    g = editor.create_sandbox()
    before = g.export_state()
    with pytest.raises(ValueError, match="OCCUPIED"):
        editor.place(g, Body.ROOK, None, W, Position(0, 0))
    with pytest.raises(ValueError, match="NOT_IN_CATALOG"):
        editor.place(g, Body.KNIGHT, "PUDGE", W, Position(3, 3))
    assert g.export_state() == before
    with pytest.raises(ValueError, match="isolated sandbox"):
        editor.clear(Game())
    moved = editor.place(g, Body.KING, None, W, Position(1, 1))
    assert len(moved.snapshot().pieces) == 2
    cleared = editor.clear(moved)
    assert cleared.snapshot().version > moved.snapshot().version
    assert min(p.id for p in cleared.snapshot().pieces) > max(p.id for p in moved.snapshot().pieces)
    assert Game.restore_state(cleared.export_state()).snapshot() == cleared.snapshot()


def test_unlimited_native_cooldown_and_ultimates_no_clock_or_cast_budget():
    g = editor.place(editor.create_sandbox(), Body.ROOK, "PUDGE", W, Position(3, 3))
    g = editor.place(g, Body.PAWN, None, B, Position(3, 6))
    g = editor.place(g, Body.PAWN, None, B, Position(6, 3))
    caster = next(p.id for p in g.snapshot().pieces if p.hero_id == "PUDGE")
    for target in (Position(3, 6), Position(6, 3)):
        result = g.cast(W, caster, "HOOK", target)
        assert result.accepted, result
        assert next(p for p in g.snapshot().pieces if p.id == caster).cooldown == 0
        assert not g.snapshot().ability_used
    for _ in range(2):
        assert g.cast(W, caster, "EBISU_LUCK").accepted
    assert len([e for e in g.snapshot().events if e.effect_type == "ebisu.luck"]) == 2
    before_clock = g.snapshot().clock
    g._clock = lambda: 10**18
    g.tick()
    assert g.snapshot().clock == before_clock
    restored = Game.restore_state(decode_value(encode_value(g.export_state())), clock=lambda: 0)
    assert restored.snapshot() == g.snapshot()
    assert g.end_turn(W).accepted
    assert g.end_turn(B).accepted


def test_real_shop_charge_limits_use_and_reset_both_sides():
    g = editor.create_sandbox()
    assert g.buy_item(W, 1, "WITHERED_BRANCH").accepted
    assert g.snapshot().white_halves == 1996
    assert g.buy_item(W, 1, "PIRATES_SIGHT").code == "PURCHASE_LIMIT_REACHED"
    assert g.use_item(W, 1, 0, Position(1, 1)).accepted
    assert Position(1, 1) in g.snapshot().mechanics.get(ITEMS).obstacles()
    g = editor.reset_resources(g)
    assert g.snapshot().white_halves == g.snapshot().black_halves == 2000
    assert g.snapshot().mechanics.get(ITEM_TURN_LIMITS).purchase_turn == 0
    assert g.buy_item(W, 1, "PIRATES_SIGHT").accepted
    assert g.end_turn(W).accepted
    assert g.buy_item(B, 2, "WITHERED_BRANCH").accepted
    assert g.snapshot().mechanics.get(GOLD).black_halves == 1996


def test_clear_after_finished_game_preserves_event_ids_and_editing_reopens():
    g = editor.create_sandbox()
    assert g.end_turn(W).accepted
    assert g.resign(B).accepted
    finished = g.snapshot()
    g = editor.place(g, Body.KNIGHT, None, B, Position(5, 5))
    assert not g.snapshot().outcome.finished
    cleared = editor.clear(g)
    assert cleared.snapshot().events == g.snapshot().events
    assert cleared.snapshot().turn_number == finished.turn_number
    assert Game.restore_state(cleared.export_state()).snapshot() == cleared.snapshot()
    assert cleared.end_turn(B).accepted
    assert max(e.id for e in cleared.snapshot().events) > max(e.id for e in g.snapshot().events)
