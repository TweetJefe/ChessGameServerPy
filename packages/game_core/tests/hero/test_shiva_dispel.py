"""Targeted Shiva dispel removes figure debuffs, never terrain or transformations."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.creation.state import CREATION
from mobachess_core.economy.gold import GOLD, BountyMark, GoldState
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.faun.mechanic import FAUN, Cloud, FaunState
from mobachess_core.hero.leshy.mechanic import LESHY, LeshyState, Tree, Vine
from mobachess_core.hero.shiva.mechanic import SHIVA
from mobachess_core.hero.shiva.rules import ShivaRules
from mobachess_core.hero.zeus.lightning import LIGHTNING, LightningCharge, LightningState
from mobachess_core.items.state import ITEMS, EquippedItem, ItemState
from mobachess_core.mechanic.spells import SPELLS, BorrowedAbility, SpellState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonState
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def sq(s):
    return Position(int(s[1]) - 1, ord(s[0]) - 97)


def setup(*, terrain=False, potted=False, tree=False, self_target=False):
    target = 3 if self_target else 4
    units = (
        Piece(1, W, Body.KING, sq("a1")),
        Piece(2, B, Body.KING, sq("h8")),
        Piece(
            3,
            W,
            Body.ROOK,
            sq("c4"),
            "SHIVA",
            ultimate_charge=1,
            blind_turns=2 if self_target else 0,
        ),
        Piece(
            4,
            W,
            Body.BISHOP,
            sq("e4"),
            "ARES",
            blind_turns=2,
            stunned_through_turn=5,
            potted=potted,
        ),
        Piece(5, B, Body.ROOK, sq("h6"), "ZEUS"),
        Piece(6, B, Body.BISHOP, sq("h5"), "GINSENG"),
        Piece(7, B, Body.PAWN, sq("a7"), "BOUNTY_CROW"),
        Piece(8, W, Body.PAWN, sq("f4")),
        Piece(9, B, Body.KNIGHT, sq("g7"), "FAUN"),
        Piece(10, B, Body.PAWN, sq("e5"), "LESHY"),
    )
    lightning = (
        LightningState(
            (
                LightningCharge(5, target, 2, 9),
                LightningCharge(6, target, 1, 9),
                LightningCharge(5, 8, 1, 9),
            )
        )
        if not potted
        else LightningState()
    )
    mechanics = (
        MechanicStates()
        .with_state(SUMMONS, SummonState(True))
        .with_state(LIGHTNING, lightning)
        .with_state(
            GOLD,
            GoldState(
                white_halves=10,
                black_halves=12,
                marks=(BountyMark(7, target, 9), BountyMark(7, 8, 9)),
            ),
        )
    )
    if terrain:
        mechanics = mechanics.with_state(FAUN, FaunState(clouds=(Cloud(9, sq("f4"), 1, 9),)))
        mechanics = mechanics.with_state(LESHY, LeshyState(vines=(Vine(10, 1, 9, (sq("e4"),)),)))
    if tree:
        mechanics = mechanics.with_state(LESHY, LeshyState(trees=(Tree(10, 4, 1, 0, sq("e4")),)))
    return Game.from_pieces(
        units, clock=lambda: 0, mechanics=mechanics, castling_rights=frozenset()
    )


def piece(game, identity):
    return next(p for p in game.snapshot().pieces if p.id == identity)


def test_removes_all_sources_of_lightning_stun_blind_and_bounty_without_lotus_or_rewards():
    game = setup()
    before = game.export_state()
    old = game.snapshot()
    assert sq("e4") in game.ability_targets(W, 3, "shiva.lotus")
    assert game.export_state() == before
    assert game.cast(W, 3, "shiva.lotus", sq("e4")).accepted
    after = game.snapshot()
    assert piece(game, 4) == replace(
        next(p for p in old.pieces if p.id == 4), blind_turns=0, stunned_through_turn=0
    )
    assert after.mechanics.get(LIGHTNING).charges == (LightningCharge(5, 8, 1, 9),)
    assert after.mechanics.get(GOLD) == replace(
        old.mechanics.get(GOLD), marks=(BountyMark(7, 8, 9),)
    )
    assert after.mechanics.get(CREATION) == old.mechanics.get(CREATION)
    assert not after.mechanics.get(SHIVA).lotuses
    assert len(after.pieces) == len(old.pieces) and all(
        p.body is not Body.WARD for p in after.pieces
    )
    assert piece(game, 3).cooldown == 5 and piece(game, 3).ultimate_charge == 1
    assert after.ability_used and not after.move_used
    assert any(e.effect_type == "shiva.dispelled" and e.target_id == 4 for e in after.events)


def test_terrain_silence_and_root_continue_and_end_after_leaving_terrain():
    game = setup(terrain=True)
    old = game.snapshot()
    assert game.cast(W, 3, "shiva.lotus", sq("e4")).accepted
    state = game.snapshot()
    assert state.mechanics.get(FAUN) == old.mechanics.get(FAUN)
    assert state.mechanics.get(LESHY) == old.mechanics.get(LESHY)
    # The dispel used this turn's ability budget; inspect the target on its next turn.
    assert game.move(W, 1, sq("b1")).accepted
    assert game.end_turn(W).accepted
    assert game.move(B, 2, sq("g8")).accepted
    assert game.end_turn(B).accepted
    state = game.snapshot()
    assert game.ability_availability(W, 4, "SPEAR").code == "SILENCED"
    assert not game.legal_moves(W, 4)
    assert game.move(W, 4, sq("d5")).code == "ROOTED"
    units = {p.id: p for p in state.pieces}
    units[4] = replace(units[4], position=sq("d5"))
    context = default_registry().context(units, state.turn_number, state.mechanics, W)
    assert not context.blocks(units[4], "ORDINARY_MOVE")
    assert not state.mechanics.get(FAUN).silenced(units[4], context)
    assert not context.magic_immune(units[4], units[5])


@pytest.mark.parametrize("form", ("pot", "tree"))
def test_transformations_remain_while_independent_debuffs_are_removed(form):
    game = setup(potted=form == "pot", tree=form == "tree")
    old = game.snapshot().mechanics.get(LESHY)
    assert game.cast(W, 3, "shiva.lotus", sq("e4")).accepted
    assert piece(game, 4).potted == (form == "pot")
    assert game.snapshot().mechanics.get(LESHY) == old
    assert piece(game, 4).stunned_through_turn == piece(game, 4).blind_turns == 0
    assert piece(game, 4).body is Body.BISHOP and piece(game, 4).hero_id == "ARES"


def test_self_target_and_invalid_enemy_empty_or_distant_targets_are_atomic():
    game = setup(self_target=True)
    assert game.cast(W, 3, "shiva.lotus", sq("c4")).accepted
    assert piece(game, 3).blind_turns == 0 and piece(game, 3).cooldown == 5
    for target in ("d4", "e5", "h6", "a1"):
        game = setup()
        before = game.export_state()
        assert not game.cast(W, 3, "shiva.lotus", sq(target)).accepted
        assert game.export_state() == before


def test_dispel_replay_and_recovery_and_legacy_rules_round_trip():
    game = setup()
    recorder = ReplayRecorder.begin(game)
    result = recorder.record(game, ReplayCommand("CAST", W, 3, sq("e4"), ability_id="shiva.lotus"))
    assert result.accepted
    assert replay(recorder.export_state()).export_state() == game.export_state()
    assert (
        Game.restore_state(
            decode_value(encode_value(game.export_state())), clock=lambda: 0
        ).snapshot()
        == game.snapshot()
    )
    rules = ShivaRules(lotus_cooldown=3, dispel=False)
    archived = encode_value(rules)
    assert "dispel" not in archived["value"]["fields"]
    assert decode_value(archived) == rules
    assert StateEncoder().encode(rules) == archived


def test_black_shiva_can_clean_black_allies():
    game = Game.from_pieces(
        (
            Piece(1, W, Body.KING, sq("a1")),
            Piece(2, B, Body.KING, sq("h8")),
            Piece(3, B, Body.ROOK, sq("c5"), "SHIVA"),
            Piece(4, B, Body.PAWN, sq("e5"), blind_turns=2, stunned_through_turn=5),
        ),
        active=B,
        turn_number=2,
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    assert sq("e5") in game.ability_targets(B, 3, "shiva.lotus")
    assert game.cast(B, 3, "shiva.lotus", sq("e5")).accepted
    assert piece(game, 4).blind_turns == piece(game, 4).stunned_through_turn == 0
    assert piece(game, 3).cooldown == 5


def test_ginseng_borrows_the_new_dispel_without_native_cooldown_payment():
    spells = SpellState(
        last_used=((3, "shiva.lotus"),), borrowed=((4, BorrowedAbility("shiva.lotus", 3, 1)),)
    )
    game = Game.from_pieces(
        (
            Piece(1, W, Body.KING, sq("a1")),
            Piece(2, B, Body.KING, sq("h8")),
            Piece(3, W, Body.ROOK, sq("c4"), "SHIVA"),
            Piece(4, W, Body.BISHOP, sq("d4"), "GINSENG"),
            Piece(5, W, Body.PAWN, sq("f4"), stunned_through_turn=9, blind_turns=2),
        ),
        turn_number=3,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates().with_state(SPELLS, spells),
    )
    before = piece(game, 4)
    assert game.cast(W, 4, "shiva.lotus", sq("f4"), borrowed=True).accepted
    assert piece(game, 5).blind_turns == piece(game, 5).stunned_through_turn == 0
    assert piece(game, 4) == before
    assert not game.snapshot().mechanics.get(SPELLS).borrowed
    assert not game.snapshot().mechanics.get(SHIVA).lotuses


def test_telescope_extends_targeted_dispel_radius_by_one():
    base = setup().snapshot()
    items = ItemState(inventory=(EquippedItem(3, 0, "LOST_TELESCOPE"),))
    game = Game.from_pieces(
        base.pieces,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=base.mechanics.with_state(ITEMS, items),
    )
    assert sq("a1") in game.ability_targets(W, 3, "shiva.lotus")
    assert game.cast(W, 3, "shiva.lotus", sq("a1")).accepted


def test_dispel_recharges_after_five_own_turn_boundaries():
    game = setup()
    assert game.cast(W, 3, "shiva.lotus", sq("e4")).accepted
    for remaining in (5, 4, 3, 2, 1):
        assert piece(game, 3).cooldown == remaining
        king = piece(game, 1)
        assert game.move(W, 1, sq("b1" if king.position == sq("a1") else "a1")).accepted
        assert game.end_turn(W).accepted
        assert piece(game, 3).cooldown == remaining
        enemy = piece(game, 2)
        assert game.move(B, 2, sq("g8" if enemy.position == sq("h8") else "h8")).accepted
        assert game.end_turn(B).accepted
        assert piece(game, 3).cooldown == remaining - 1
    assert game.ability_availability(W, 3, "shiva.lotus").accepted
    assert game.cast(W, 3, "shiva.lotus", sq("e4")).accepted
    assert piece(game, 3).cooldown == 5
