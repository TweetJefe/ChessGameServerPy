"""Volley reach through native casts, previews and saved rule profiles."""

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.bolotnik.terrain import TERRAIN
from mobachess_core.hero.bolotnik.volley import BOLOTNIK_VOLLEY, BolotnikState
from mobachess_core.items.state import ITEMS, BoardItem, EquippedItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.persistence.recovery import GameState
from mobachess_core.state.models import Body, Piece, Position, Side


def match(origin: Position = Position(3, 3), items: ItemState = ItemState()) -> Game:
    return Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
            Piece(3, Side.WHITE, Body.KNIGHT, origin, "BOLOTNIK", ultimate_charge=3),
        ),
        mechanics=MechanicStates()
        .with_state(BOLOTNIK_VOLLEY, BolotnikState(0))
        .with_state(ITEMS, items),
        castling_rights=frozenset(),
        clock=lambda: 0,
    )


def cast_destinations(game: Game) -> str:
    assert game.cast(Side.WHITE, 3, "AMBUSH").accepted
    volley = next(e for e in game.snapshot().events if e.effect_type == "bolotnik.volley")
    return dict(volley.effect_attributes)["destinations"]


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        (ItemState(), "4,4;2,3;2,4"),
        (ItemState(inventory=(EquippedItem(3, 0, "LOST_TELESCOPE"),)), "2,3;5,2;1,2"),
    ],
)
def test_seeded_volley_with_radius_one_and_telescope_radius_two(
    items: ItemState, expected: str
) -> None:
    game = match(items=items)
    before = game.export_state()
    assert game.ability_requests(Side.WHITE, 3, "AMBUSH")
    assert game.export_state() == before
    assert cast_destinations(game) == expected
    cells = game.snapshot().mechanics.get(TERRAIN).cells
    assert len(cells) == 3
    assert all(mud.kind == "MUD" and mud.expires_after_turn == 5 for _, mud in cells)
    assert next(p for p in game.snapshot().pieces if p.id == 3).ultimate_charge == 0


def test_corner_volley_uses_exactly_the_three_neighbours() -> None:
    game = match(Position(7, 0))
    assert game.cast(Side.WHITE, 3, "AMBUSH").accepted
    assert set(dict(game.snapshot().mechanics.get(TERRAIN).cells)) == {
        Position(6, 0),
        Position(6, 1),
        Position(7, 1),
    }


def test_corner_with_two_candidates_rejects_without_advancing_randomness() -> None:
    game = match(Position(7, 0), ItemState(branches=(BoardItem(Side.WHITE, Position(6, 0), 5),)))
    before = game.export_state()
    assert not game.ability_requests(Side.WHITE, 3, "AMBUSH")
    assert game.cast(Side.WHITE, 3, "AMBUSH").code == "NO_ABILITY_TARGETS"
    assert game.export_state() == before


def test_mud_still_has_range_four() -> None:
    game = match(Position(7, 0))
    assert game.cast(Side.WHITE, 3, "MUD", Position(2, 5)).code == "ABILITY_OUT_OF_RANGE"
    assert game.cast(Side.WHITE, 3, "MUD", Position(3, 4)).accepted


def test_restore_pre_radius_checkpoint_preserves_original_seeded_volley() -> None:
    stored = encode_value(match().export_state())
    profiles = stored["value"]["fields"]["hero_rules"]["$tuple"]
    fields = next(
        pair["$tuple"][1]["fields"] for pair in profiles if pair["$tuple"][0] == "BOLOTNIK"
    )
    assert fields.pop("ultimate_radius") == 1
    assert fields["random_ambush"] is True

    state = decode_value(stored)
    assert isinstance(state, GameState)
    restored = Game.restore_state(state, clock=lambda: 0)
    assert encode_value(restored.export_state()) == StateEncoder().encode(state) == stored
    assert cast_destinations(restored) == "6,3;6,2;2,6"
