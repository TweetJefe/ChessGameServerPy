from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.kikimora.kikimora import KikimoraHero
from mobachess_core.hero.leshy.mechanic import LESHY, LeshyState, Tree
from mobachess_core.hero.moleminer.mines import MINES, MineCell, MineState
from mobachess_core.hero.phoenix.mechanic import PHOENIX, Incubation, PhoenixState
from mobachess_core.items.state import ITEMS, BoardItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, Position, Side

WHITE, BLACK = Side.WHITE, Side.BLACK
CASTER = Piece(3, WHITE, Body.BISHOP, Position(1, 1), hero_id="KIKIMORA")
FIRST = Piece(4, BLACK, Body.PAWN, Position(3, 3))
NEXT = Position(4, 4)
BEYOND = Position(5, 5)


@pytest.mark.parametrize(
    ("second", "duration"),
    [
        (Piece(5, BLACK, Body.PAWN, NEXT), 4),
        (Piece(5, WHITE, Body.BISHOP, NEXT, hero_id="ARES"), 5),
        (Piece(5, WHITE, Body.PAWN, BEYOND), 0),
        (Piece(5, BLACK, Body.KNIGHT, Position(3, 4)), 0),
    ],
    ids=["enemy-pawn", "allied-hero", "gap", "off-ray"],
)
def test_yarn_uses_only_the_adjacent_square_on_the_exact_ray(second: Piece, duration: int) -> None:
    game = Game.from_pieces(
        (
            Piece(1, WHITE, Body.KING, Position(0, 0)),
            Piece(2, BLACK, Body.KING, Position(7, 6)),
            CASTER,
            FIRST,
            second,
            Piece(6, WHITE, Body.PAWN, Position(2, 2)),
        ),
        clock=lambda: 0,
    )
    before = game.snapshot()
    assert FIRST.position in game.ability_targets(WHITE, CASTER.id, "YARN")
    assert game.snapshot() == before
    assert game.cast(WHITE, CASTER.id, "YARN", FIRST.position).accepted
    after = game.snapshot()
    pieces = {p.id: p for p in after.pieces}
    assert pieces[CASTER.id].cooldown == 4
    assert pieces[FIRST.id].stunned_through_turn == (4 if duration else 2)
    assert pieces[second.id].stunned_through_turn == duration
    assert [e.target_id for e in after.events if e.kind == "YARN_STUN"] == (
        [FIRST.id, second.id] if duration else [FIRST.id]
    )


@pytest.mark.parametrize(
    ("occupant", "mechanics"),
    [
        (Piece(5, BLACK, Body.KING, NEXT), MechanicStates()),
        (Piece(5, WHITE, Body.PAWN, NEXT, potted=True), MechanicStates()),
        (Piece(5, BLACK, Body.KNIGHT, NEXT, boxed_through_turn=3), MechanicStates()),
        (Piece(5, BLACK, Body.EGG, NEXT, hero_id="PHOENIX"), MechanicStates()),
        (Piece(5, WHITE, Body.WARD, NEXT), MechanicStates()),
        (
            Piece(5, BLACK, Body.ROOK, NEXT),
            MechanicStates().with_state(LESHY, LeshyState(trees=(Tree(7, 5, 1, 0, NEXT),))),
        ),
        (
            Piece(5, BLACK, Body.PAWN, NEXT),
            MechanicStates().with_state(ITEMS, ItemState(immunities=((5, 5),))),
        ),
        (
            None,
            MechanicStates().with_state(ITEMS, ItemState(branches=(BoardItem(WHITE, NEXT, 5),))),
        ),
        (None, MechanicStates().with_state(ITEMS, ItemState(sights=(BoardItem(WHITE, NEXT, 5),)))),
        (None, MechanicStates().with_state(MINES, MineState(((NEXT, MineCell(7, 1)),)))),
    ],
    ids=["king", "pot", "box", "egg", "ward", "tree", "immune", "branch", "sight", "mine"],
)
def test_yarn_never_chains_through_or_to_an_object(
    occupant: Piece | None, mechanics: MechanicStates
) -> None:
    pieces = {p.id: p for p in (CASTER, FIRST, Piece(6, BLACK, Body.PAWN, BEYOND))}
    if occupant is not None:
        pieces[occupant.id] = occupant
    context = default_registry().context(pieces, 1, mechanics)
    effect = KikimoraHero().preview(context, AbilityRequest(CASTER.id, "YARN", FIRST.position))
    assert [(p.id, p.stunned_through_turn) for p in effect.updates] == [(FIRST.id, 2)]


EGGS = ((FIRST.id, Incubation("PHOENIX", Body.KNIGHT, 5)),)


@pytest.mark.parametrize(
    ("first", "mechanics", "cast_code"),
    [
        (replace(FIRST, body=Body.WARD), MechanicStates(), "SUCCESS"),
        (
            replace(FIRST, body=Body.EGG, hero_id="PHOENIX"),
            MechanicStates().with_state(PHOENIX, PhoenixState(eggs=EGGS, shells=EGGS)),
            "SUCCESS",
        ),
        (
            FIRST,
            MechanicStates().with_state(
                LESHY, LeshyState(trees=(Tree(7, 4, 1, 0, Position(3, 3)),))
            ),
            "SUCCESS",
        ),
        (replace(FIRST, boxed_through_turn=3), MechanicStates(), "BOXED"),
        (replace(FIRST, potted=True), MechanicStates(), "POTTED"),
    ],
    ids=["ward", "egg", "tree", "box", "pot"],
)
def test_yarn_cannot_link_from_an_object(
    first: Piece, mechanics: MechanicStates, cast_code: str
) -> None:
    game = Game.from_pieces(
        (
            Piece(1, WHITE, Body.KING, Position(0, 0)),
            Piece(2, BLACK, Body.KING, Position(7, 6)),
            CASTER,
            first,
            Piece(5, BLACK, Body.PAWN, NEXT),
            Piece(7, BLACK, Body.PAWN, Position(6, 6), hero_id="LESHY"),
        ),
        mechanics=mechanics,
        clock=lambda: 0,
    )
    before = game.snapshot()
    targets = game.ability_targets(WHITE, CASTER.id, "YARN")
    assert (first.position in targets) == (cast_code == "SUCCESS")
    assert game.snapshot() == before
    result = game.cast(WHITE, CASTER.id, "YARN", first.position)
    assert result.code == cast_code
    after = game.snapshot()
    if not result.accepted:
        assert after == before
        return
    pieces = {p.id: p for p in after.pieces}
    assert pieces[first.id].stunned_through_turn == 2
    assert pieces[5].stunned_through_turn == 0
    assert [e.target_id for e in after.events if e.kind == "YARN_STUN"] == [first.id]
