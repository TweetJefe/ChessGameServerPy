"""Текущий баланс Гинсенга: стартовая и повторная перезарядка первого скилла."""

import json
from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.ginseng.ginseng import GinsengHero
from mobachess_core.hero.ginseng.rules import GinsengRules
from mobachess_core.mechanic.spells import SPELLS, SpellState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.recovery import GameState
from mobachess_core.sandbox.policy import SANDBOX, SandboxPolicy
from mobachess_core.state.models import Body, Piece, Position, Side


def sq(name: str, owner: Side = Side.WHITE) -> Position:
    row, col = int(name[1]) - 1, ord(name[0]) - 97
    return Position(row, col) if owner is Side.WHITE else Position(7 - row, 7 - col)


def setup(owner: Side = Side.WHITE, *, sandbox: bool = False) -> Game:
    mechanics = MechanicStates().with_state(SANDBOX, SandboxPolicy(sandbox))
    return Game.from_pieces(
        (
            Piece(1, owner, Body.KING, sq("a1", owner)),
            Piece(2, owner.opponent, Body.KING, sq("h8", owner)),
            Piece(3, owner, Body.BISHOP, sq("d4", owner), "GINSENG"),
            Piece(4, owner.opponent, Body.ROOK, sq("e4", owner)),
        ),
        active=owner,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=mechanics,
    )


def actor(game: Game) -> Piece:
    return next(p for p in game.snapshot().pieces if p.id == 3)


@pytest.mark.parametrize("owner", (Side.WHITE, Side.BLACK))
def test_first_skill_starts_with_four_and_recharges_after_four_own_turn_boundaries(
    owner: Side,
) -> None:
    game = setup(owner)
    assert actor(game).cooldown == 4
    for remaining in (4, 3, 2, 1):
        assert game.ability_availability(owner, 3, "DISPLACE").code == "ABILITY_COOLDOWN"
        own = next(p for p in game.snapshot().pieces if p.id == 1)
        target = "a2" if own.position == sq("a1", owner) else "a1"
        assert game.move(owner, 1, sq(target, owner)).accepted
        assert game.end_turn(owner).accepted
        assert actor(game).cooldown == remaining
        enemy = next(p for p in game.snapshot().pieces if p.id == 2)
        target = "h7" if enemy.position == sq("g8", owner) else "g8"
        assert game.move(owner.opponent, 2, sq(target, owner)).accepted
        assert actor(game).cooldown == remaining
        assert game.end_turn(owner.opponent).accepted
        assert actor(game).cooldown == remaining - 1
    assert game.ability_availability(owner, 3, "DISPLACE").accepted
    assert game.cast(owner, 3, "DISPLACE", sq("e4", owner), destination=sq("e5", owner)).accepted
    assert actor(game).cooldown == 4
    assert next(p for p in game.snapshot().pieces if p.id == 4).position == sq("e5", owner)


def test_fresh_standard_match_starts_both_ginsengs_on_cooldown() -> None:
    game = Game(clock=lambda: 0, hero_assignments={sq("c1"): "GINSENG", sq("c8"): "GINSENG"})
    heroes = [p for p in game.snapshot().pieces if p.hero_id == "GINSENG"]
    assert len(heroes) == 2
    assert all(p.cooldown == 4 for p in heroes)


def test_initialization_does_not_restart_an_existing_or_recovered_cooldown() -> None:
    hero = GinsengHero()
    fresh = Piece(3, Side.WHITE, Body.BISHOP, sq("d4"), "GINSENG")
    initialized = hero.initialize(fresh)
    assert initialized.cooldown == 4
    assert hero.initialize(replace(initialized, cooldown=0)).cooldown == 0
    assert hero.initialize(replace(initialized, cooldown=2)).cooldown == 2
    assert hero.initialize(replace(fresh, cooldown=2)).cooldown == 2
    game = setup()
    saved = decode_value(json.loads(json.dumps(encode_value(game.export_state()))))
    assert isinstance(saved, GameState)
    restored = Game.restore_state(saved, clock=lambda: 0)
    assert actor(restored) == actor(game)


def test_starting_cooldown_does_not_disable_copied_ultimate() -> None:
    mechanics = MechanicStates().with_state(SPELLS, SpellState(last_used=((4, "SPEAR"),)))
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, sq("a1")),
            Piece(2, Side.BLACK, Body.KING, sq("h8")),
            Piece(3, Side.WHITE, Body.BISHOP, sq("d4"), "GINSENG", ultimate_charge=2),
            Piece(4, Side.BLACK, Body.BISHOP, sq("e4"), "ARES"),
        ),
        mechanics=mechanics,
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    assert actor(game).cooldown == 4
    assert game.ability_availability(Side.WHITE, 3, "COPY_SPELL").accepted
    assert game.cast(Side.WHITE, 3, "COPY_SPELL", sq("e4")).accepted
    assert actor(game).cooldown == 4


def test_sandbox_ignores_starting_cooldown() -> None:
    game = setup(sandbox=True)
    assert game.ability_availability(Side.WHITE, 3, "DISPLACE").accepted
    assert game.cast(Side.WHITE, 3, "DISPLACE", sq("e4"), destination=sq("e5")).accepted


def test_old_archives_preserve_original_cooldown_and_no_starting_penalty() -> None:
    rules = GinsengRules(3, 2, starts_on_cooldown=False)
    archived = encode_value(rules)
    assert "starts_on_cooldown" not in archived["value"]["fields"]
    restored = decode_value(archived)
    assert restored == rules
    assert encode_value(restored) == archived
    fresh = Piece(3, Side.WHITE, Body.BISHOP, sq("d4"), "GINSENG")
    assert GinsengHero(rules).initialize(fresh).cooldown == 0
