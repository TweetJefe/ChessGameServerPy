from dataclasses import replace

from mobachess_core.core.game import Game
from mobachess_core.hero.faun.mechanic import FAUN, FaunState, Invisibility
from mobachess_core.hero.moleminer.mines import MINES, MineCell, MineState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, GameEvent, Piece, PieceStatus, Position, Side
from mobachess_server.match.scenarios import create_game
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext
from mobachess_server.match.visibility import RecipientEventHistory, public_rejection
from mobachess_server.settings import Settings


def test_recipient_does_not_depend_on_active_player_and_projection_is_pure() -> None:
    game = create_game(Settings(local_mode=True, game_setup="terrain_trio_demo"), clock=lambda: 0)
    original = game.snapshot()
    mechanics = original.mechanics.with_state(
        FAUN, FaunState(invisible=((3, Invisibility(1, 5)),))
    ).with_state(MINES, MineState(cells=((Position(6, 5), MineCell(5, 1)),)))
    hidden = replace(original, mechanics=mechanics)
    builder = PlayerViewBuilder()
    results = []
    for active in (Side.WHITE, Side.BLACK):
        state = replace(hidden, active=active)
        white = builder.build(state, ViewerContext("alice", Side.WHITE))
        black = builder.build(state, ViewerContext("bob", Side.BLACK))
        assert 3 in {p["id"] for p in white["pieces"]}
        assert 3 not in {p["id"] for p in black["pieces"]}
        assert white["terrain"]["mines"] == []
        assert len(black["terrain"]["mines"]) == 1
        enemy_miner = next(p for p in white["pieces"] if p["id"] == 5)
        own_miner = next(p for p in black["pieces"] if p["id"] == 5)
        assert not enemy_miner["resources_visible"]
        assert enemy_miner["cooldown"] == enemy_miner["ultimate_charge"] == 0
        assert own_miner["resources_visible"] and own_miner["ultimate_charge"] == 2
        results.append(
            (
                [{k: v for k, v in p.items() if k != "move_available"} for p in white["pieces"]],
                [{k: v for k, v in p.items() if k != "move_available"} for p in black["pieces"]],
                white["terrain"],
                black["terrain"],
            )
        )
    assert results[0] == results[1]
    assert game.snapshot() == original


def test_private_events_never_reappear_after_reveal_or_history_reobserve() -> None:
    game = create_game(Settings(local_mode=True, game_setup="terrain_trio_demo"), clock=lambda: 0)
    initial = game.snapshot()
    cloud = GameEvent(
        1,
        "ABILITY_USED",
        1,
        3,
        from_position=Position(3, 3),
        to_position=Position(3, 5),
        ability_id="CLOUD",
    )
    ledger = RecipientEventHistory()
    ledger.observe(replace(initial, events=(cloud,)))
    invis = GameEvent(
        2,
        "ABILITY_USED",
        3,
        3,
        from_position=Position(3, 3),
        to_position=Position(3, 3),
        ability_id="INVISIBILITY",
    )
    plant = GameEvent(
        3,
        "ABILITY_USED",
        3,
        5,
        from_position=Position(6, 5),
        to_position=Position(6, 5),
        ability_id="PLANT_MINE",
    )
    move = GameEvent(4, "MOVE", 3, 3, from_position=Position(3, 3), to_position=Position(4, 1))
    private = replace(
        initial,
        mechanics=initial.mechanics.with_state(
            FAUN, FaunState(invisible=((3, Invisibility(3, 7)),))
        ),
        events=(cloud, invis, plant, move),
    )
    ledger.observe(private)
    assert [e.id for e in ledger.for_side(Side.WHITE)] == [1, 2, 4]
    assert [e.id for e in ledger.for_side(Side.BLACK)] == [1, 3]
    revealed = replace(initial, events=(*private.events, GameEvent(5, "END_TURN", 7)))
    ledger.observe(revealed)
    ledger.observe(revealed)
    assert [e.id for e in ledger.for_side(Side.WHITE)] == [1, 2, 4, 5]
    assert [e.id for e in ledger.for_side(Side.BLACK)] == [1, 3, 5]


def test_private_rejection_does_not_identify_invisible_target_or_castling_mine() -> None:
    game = create_game(Settings(local_mode=True, game_setup="terrain_trio_demo"), clock=lambda: 0)
    state = game.snapshot()
    pieces = tuple(replace(p, position=Position(0, 4)) if p.id == 1 else p for p in state.pieces)
    state = replace(
        state,
        pieces=pieces,
        mechanics=state.mechanics.with_state(
            MINES, MineState(cells=((Position(0, 5), MineCell(5, 1)),))
        ),
    )
    assert public_rejection("TARGET_INVISIBLE", state, Side.BLACK) == "INVALID_ABILITY_TARGET"
    assert (
        public_rejection("KING_IMMUNE", state, Side.WHITE, 1, Position(0, 6)) == "COMMAND_REJECTED"
    )
    assert public_rejection("ABILITY_COOLDOWN", state, Side.WHITE) == "ABILITY_COOLDOWN"


def test_storage_reference_does_not_reveal_concealed_swallowed_ally() -> None:
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, Side.WHITE, Body.KNIGHT, None, hero_id="FAUN", status=PieceStatus.SWALLOWED),
            Piece(4, Side.WHITE, Body.ROOK, Position(3, 3), hero_id="PUDGE", stored_piece_id=3),
        ),
        clock=lambda: 0,
        mechanics=MechanicStates().with_state(
            FAUN, FaunState(invisible=((3, Invisibility(1, 5)),))
        ),
    )
    state = game.snapshot()
    builder = PlayerViewBuilder()
    white = builder.build(state, ViewerContext("alice", Side.WHITE))
    black = builder.build(state, ViewerContext("bob", Side.BLACK))
    assert next(p for p in white["pieces"] if p["id"] == 4)["stored_piece_id"] == 3
    assert next(p for p in black["pieces"] if p["id"] == 4)["stored_piece_id"] is None
    assert game.snapshot() == state
