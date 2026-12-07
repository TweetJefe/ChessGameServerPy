"""Root grants one ordinary capture charge, without capture side effects."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD
from mobachess_core.items.state import ITEMS, EquippedItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.state.models import Body, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


def game(hero="KIKIMORA", body=Body.BISHOP, charge=0, cooldown=0, side=W):
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, side, body, Position(3, 3), hero, ultimate_charge=charge, cooldown=cooldown),
            Piece(4, side.opponent, Body.PAWN, Position(3, 4)),
        ),
        active=side,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates().with_state(
            ITEMS, ItemState(inventory=(EquippedItem(3, 0, "GINSENGS_ROOT"),))
        ),
    )


def actor(match):
    return next(p for p in match.snapshot().pieces if p.id == 3)


@pytest.mark.parametrize("side", (W, B))
@pytest.mark.parametrize("charge", (0, 1))
def test_root_adds_exactly_one_and_ultimate_spends_normal_price(side, charge):
    match = game(charge=charge, side=side)
    before = match.snapshot()
    assert match.use_item(side, 3, 0).accepted
    after = match.snapshot()
    assert actor(match).ultimate_charge == charge + 1
    assert not after.mechanics.get(ITEMS).inventory
    assert not after.mechanics.get(ITEMS).roots
    assert after.mechanics.get(GOLD) == before.mechanics.get(GOLD)
    assert after.pieces == tuple(
        replace(p, ultimate_charge=charge + 1) if p.id == 3 else p for p in before.pieces
    )
    if charge == 0:
        assert match.ability_availability(side, 3, "CLAY_POT").code == "ULTIMATE_NOT_READY"
    else:
        assert match.cast(side, 3, "CLAY_POT", Position(3, 4)).accepted
        assert actor(match).ultimate_charge == 0


@pytest.mark.parametrize(
    "hero,body",
    [
        ("PHOENIX", Body.KNIGHT),
        ("ARES", Body.BISHOP),
        ("PUDGE", Body.ROOK),
        ("GINSENG", Body.BISHOP),
    ],
)
def test_root_uses_hero_charge_rules_and_keeps_cooldown(hero, body):
    match = game(hero, body, cooldown=1)
    old = actor(match)
    assert match.use_item(W, 3, 0).accepted
    assert actor(match) == replace(old, ultimate_charge=1)
    saved = decode_value(encode_value(match.export_state()))
    assert Game.restore_state(saved, clock=lambda: 0).snapshot() == match.snapshot()


@pytest.mark.parametrize("hero,charge", [("KIKIMORA", 2), (None, 0)])
def test_full_or_unchargeable_holder_keeps_item_and_state(hero, charge):
    match = game(hero, charge=charge)
    before = match.export_state()
    assert match.use_item(W, 3, 0).code == "ITEM_EFFECT_ACTIVE"
    assert match.export_state() == before


def test_wrong_owner_and_target_do_not_grant_charge():
    match = game()
    before = match.export_state()
    assert not match.use_item(B, 3, 0).accepted
    assert not match.use_item(W, 3, 0, Position(3, 4)).accepted
    assert match.export_state() == before
