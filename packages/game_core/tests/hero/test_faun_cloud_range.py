"""Клетки для выбора центра облака Фауна в обычной и архивной партии."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.faun.mechanic import FAUN
from mobachess_core.hero.faun.rules import FaunRules
from mobachess_core.items.state import ITEMS, EquippedItem, ItemState
from mobachess_core.mechanic.spells import SPELLS, BorrowedAbility, SpellState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, Position, Side


def square(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - ord("a"))


def squares(names: str) -> set[Position]:
    return {square(name) for name in names.split()}


def game(
    owner: Side, start: str = "d4", *, borrowed: bool = False, telescope: bool = False
) -> Game:
    mechanics = MechanicStates()
    pieces = [
        Piece(1, owner, Body.KING, square("h1")),
        Piece(2, owner.opponent, Body.KING, square("a8")),
    ]
    if borrowed:
        pieces.extend(
            (
                Piece(3, owner, Body.BISHOP, square(start), "GINSENG"),
                Piece(4, owner.opponent, Body.KNIGHT, square("g7"), "FAUN"),
            )
        )
        memory = SpellState(((4, "CLOUD"),), ((3, BorrowedAbility("CLOUD", 4, 1)),))
        mechanics = mechanics.with_state(SPELLS, memory)
    else:
        pieces.append(Piece(3, owner, Body.KNIGHT, square(start), "FAUN"))
    if telescope:
        mechanics = mechanics.with_state(
            ITEMS, ItemState(inventory=(EquippedItem(3, 0, "LOST_TELESCOPE"),))
        )
    return Game.from_pieces(
        tuple(pieces),
        active=owner,
        turn_number=3 if owner is Side.WHITE else 4,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=mechanics,
    )


RADIUS_TWO = squares("d2 c3 d3 e3 b4 c4 d4 e4 f4 c5 d5 e5 d6")
RADIUS_THREE = RADIUS_TWO | squares("d1 c2 e2 b3 f3 a4 g4 b5 f5 c6 e6 d7")


@pytest.mark.parametrize("owner", tuple(Side))
@pytest.mark.parametrize("borrowed", [False, True], ids=["faun", "ginseng"])
@pytest.mark.parametrize(
    ("telescope", "expected", "valid_target"),
    [(False, RADIUS_TWO, "f4"), (True, RADIUS_THREE, "f5")],
    ids=["ordinary", "telescope"],
)
def test_cloud_target_query_and_cast(
    owner: Side, borrowed: bool, telescope: bool, expected: set[Position], valid_target: str
) -> None:
    match = game(owner, borrowed=borrowed, telescope=telescope)
    before = match.export_state()
    offered = match.visible_ability_requests(owner, 3, "CLOUD", borrowed=borrowed)
    assert {request.target for request in offered} == expected
    assert (
        match.cast(owner, 3, "CLOUD", square("f6"), borrowed=borrowed).code
        == "ABILITY_OUT_OF_RANGE"
    )
    assert match.export_state() == before

    target = square(valid_target)
    assert match.cast(owner, 3, "CLOUD", target, borrowed=borrowed).accepted
    (cloud,) = match.snapshot().mechanics.get(FAUN).clouds
    assert cloud.source_id == 3 and cloud.center == target
    assert {
        Position(row, column)
        for row in range(8)
        for column in range(8)
        if cloud.contains(Position(row, column))
    } == {Position(target.row + dr, target.column + dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1)}


def test_corner_target_query_includes_self_and_clips_at_the_board() -> None:
    match = game(Side.WHITE, "a1")
    assert set(match.ability_targets(Side.WHITE, 3, "CLOUD")) == squares("a1 b1 c1 a2 b2 a3")
    assert match.cast(Side.WHITE, 3, "CLOUD", square("a1")).accepted


def test_archived_faun_replays_cast_to_former_diagonal_tip() -> None:
    archive = encode_value(FaunRules())
    del archive["value"]["fields"]["diamond_cast"]
    old_rules = decode_value(archive)
    assert isinstance(old_rules, FaunRules)
    assert encode_value(old_rules) == archive

    origin = game(Side.WHITE).export_state()
    rules = tuple(
        (name, old_rules if name == "FAUN" else value) for name, value in origin.hero_rules
    )
    restored = Game.restore_state(replace(origin, hero_rules=rules), clock=lambda: 0)
    recorder = ReplayRecorder.begin(restored)
    assert square("f6") in restored.ability_targets(Side.WHITE, 3, "CLOUD")
    assert recorder.record(
        restored, ReplayCommand("CAST", Side.WHITE, 3, square("f6"), ability_id="CLOUD")
    ).accepted
    assert replay(recorder.export_state()).export_state() == restored.export_state()
