"""ID записи экономики стабилен при фильтрации и сдвиге окна истории."""

from dataclasses import replace

from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD, GoldChange, GoldState
from mobachess_core.state.models import Side
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext


def view(history, side=Side.WHITE):
    snapshot = Game(clock=lambda: 0).snapshot()
    snapshot = replace(
        snapshot, mechanics=snapshot.mechanics.with_state(GOLD, GoldState(history=tuple(history)))
    )
    return PlayerViewBuilder().build(snapshot, ViewerContext("player", side))["economy"]["history"]


def test_history_ids_keep_original_identity_when_private_purchase_is_filtered():
    income = GoldChange(1, "INCOME", Side.WHITE, 0, None, 4)
    purchase = GoldChange(1, "PURCHASE", Side.BLACK, 1, None, 2)
    history = [income, purchase, income]
    assert [entry["id"] for entry in view(history)] == [1, 3]
    assert [entry["id"] for entry in view(history, Side.BLACK)] == [1, 2, 3]


def test_history_ids_do_not_restart_when_last_128_entries_shift():
    income = GoldChange(1, "INCOME", Side.WHITE, 0, None, 4)
    before = view([income] * 140)
    after = view([income] * 141)
    assert len(before) == len(after) == 128
    assert (before[0]["id"], before[-1]["id"]) == (13, 140)
    assert (after[0]["id"], after[-1]["id"]) == (14, 141)
