"""Цена возрождения и срок инкубации в собственных ходах владельца."""

import json

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.phoenix.definition import definition
from mobachess_core.hero.phoenix.rules import PhoenixRules
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.recovery import GameState
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, Position, Side


def make_game(owner: Side, charge: int = 0, registry: HeroRegistry | None = None) -> Game:
    return Game.from_pieces(
        (
            Piece(1, owner, Body.KING, Position(0, 0)),
            Piece(2, owner.opponent, Body.KING, Position(7, 7)),
            Piece(3, owner, Body.KNIGHT, Position(3, 3), "PHOENIX", ultimate_charge=charge),
            Piece(4, owner.opponent, Body.PAWN, Position(4, 5)),
            Piece(5, owner.opponent, Body.PAWN, Position(4, 1)),
        ),
        active=owner,
        turn_number=1 if owner is Side.WHITE else 2,
        registry=registry,
        clock=lambda: 0,
        castling_rights=frozenset(),
    )


def phoenix(game: Game) -> Piece:
    return next(p for p in game.snapshot().pieces if p.id == 3)


@pytest.mark.parametrize("owner", tuple(Side))
def test_rebirth_requires_and_spends_two_earned_captures(owner: Side) -> None:
    game = make_game(owner)
    assert game.move(owner, 3, Position(4, 5)).accepted
    assert phoenix(game).ultimate_charge == 1
    before = game.export_state()
    assert game.ability_availability(owner, 3, "phoenix.rebirth").code == "ULTIMATE_NOT_READY"
    assert game.cast(owner, 3, "phoenix.rebirth").code == "ULTIMATE_NOT_READY"
    assert game.export_state() == before

    assert game.end_turn(owner).accepted
    assert game.move(owner.opponent, 2, Position(7, 6)).accepted
    assert game.end_turn(owner.opponent).accepted
    assert game.move(owner, 3, Position(4, 1)).accepted
    assert phoenix(game).ultimate_charge == 2
    assert game.ability_availability(owner, 3, "phoenix.rebirth").accepted
    assert game.cast(owner, 3, "phoenix.rebirth").accepted
    assert phoenix(game).body is Body.EGG
    assert phoenix(game).ultimate_charge == 0


@pytest.mark.parametrize("owner", tuple(Side))
@pytest.mark.parametrize(("cost", "hatch_turn"), [(2, 5), (1, 3)], ids=["current", "archived"])
def test_hatch_at_end_of_owner_turn_after_recovery_and_replay(
    owner: Side, cost: int, hatch_turn: int
) -> None:
    registry = None
    if cost == 1:
        old_rules = PhoenixRules(ultimate_captures=1, egg_turns=2, return_cooldown=4)
        registry = HeroRegistry(
            tuple(
                definition(old_rules) if hero.id == "PHOENIX" else hero
                for hero in default_registry().definitions
            )
        )
    game = make_game(owner, cost, registry)
    recorder = ReplayRecorder.begin(game)

    def record(command: ReplayCommand) -> None:
        result = recorder.record(game, command)
        assert result.accepted, (command, result)

    record(ReplayCommand("CAST", owner, 3, ability_id="phoenix.rebirth"))
    for own_turn in range(1, hatch_turn + 1):
        king_file = own_turn % 2
        record(ReplayCommand("MOVE", owner, 1, Position(0, king_file)))
        assert phoenix(game).body is Body.EGG
        record(ReplayCommand("END_TURN", owner))
        if own_turn == hatch_turn:
            break
        assert phoenix(game).body is Body.EGG
        record(ReplayCommand("MOVE", owner.opponent, 2, Position(7, 7 - king_file)))
        record(ReplayCommand("END_TURN", owner.opponent))
        assert phoenix(game).body is Body.EGG
        if own_turn == 2:
            state = decode_value(json.loads(json.dumps(encode_value(game.export_state()))))
            assert isinstance(state, GameState)
            game = Game.restore_state(state, clock=lambda: 0)
            recorder = ReplayRecorder.restore_state(recorder.export_state(), game)

    assert phoenix(game).hero_id == "SUPERNOVA"
    assert phoenix(game).body is Body.ARCHBISHOP
    assert sum(e.effect_type == "phoenix.hatch" for e in game.snapshot().events) == 1
    assert replay(recorder.export_state()).export_state() == game.export_state()
