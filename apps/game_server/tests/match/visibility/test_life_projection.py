from dataclasses import replace

from mobachess_core.hero.faun.mechanic import FAUN, FaunState, Invisibility
from mobachess_core.state.models import GameEvent, Side
from mobachess_server.match.scenarios import create_game
from mobachess_server.match.visibility import RecipientEventHistory, project_event
from mobachess_server.settings import Settings


def test_compound_effect_projection_filters_hidden_ids_and_random_state() -> None:
    game = create_game(Settings(local_mode=True, game_setup="terrain_trio_demo"), clock=lambda: 0)
    initial = game.snapshot()
    state = replace(
        initial,
        mechanics=initial.mechanics.with_state(
            FAUN, FaunState(invisible=((3, Invisibility(1, 5)),))
        ),
    )
    movement = GameEvent(
        1,
        "MECHANIC_EFFECT",
        1,
        4,
        effect_type="supernova.shuffle",
        effect_attributes=(("placements", "3,3,3,4,1;4,1,1,3,3"), ("random", "123456789")),
    )
    black = project_event(movement, state, Side.BLACK)
    white = project_event(movement, state, Side.WHITE)
    assert black is not None and dict(black.effect_attributes) == {"placements": "4,1,1,3,3"}
    assert white is not None and dict(white.effect_attributes) == {
        "placements": "3,3,3,4,1;4,1,1,3,3"
    }
    assert dict(movement.effect_attributes)["random"] == "123456789"
    trees = GameEvent(
        2,
        "MECHANIC_EFFECT",
        1,
        5,
        effect_type="leshy.wooded",
        effect_attributes=(("trees", "5,3,1,0,3,3;5,4,1,5,1,1"),),
    )
    projected = project_event(trees, state, Side.BLACK)
    assert projected is not None and dict(projected.effect_attributes) == {"trees": "5,4,1,5,1,1"}
    ledger = RecipientEventHistory()
    ledger.observe(replace(state, events=(movement, trees)))
    assert ledger.for_side(Side.BLACK) == (black, projected)
    ledger.observe(replace(initial, events=(movement, trees)))
    assert ledger.for_side(Side.BLACK) == (black, projected)
    assert game.snapshot() == initial


def test_hidden_only_or_malformed_compound_effect_fails_closed() -> None:
    game = create_game(Settings(local_mode=True, game_setup="terrain_trio_demo"), clock=lambda: 0)
    state = game.snapshot()
    state = replace(
        state,
        mechanics=state.mechanics.with_state(FAUN, FaunState(invisible=((3, Invisibility(1, 5)),))),
    )
    for data in ("3,3,3,4,1", "broken", "not-an-id,3,3,4,1"):
        event = GameEvent(
            1,
            "MECHANIC_EFFECT",
            1,
            4,
            effect_type="supernova.shuffle",
            effect_attributes=(("placements", data),),
        )
        assert project_event(event, state, Side.BLACK) is None
