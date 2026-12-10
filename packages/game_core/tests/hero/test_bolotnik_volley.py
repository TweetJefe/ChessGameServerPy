"""Current volley rules, ordered capture reactions and native replay stability."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.bolotnik.bolotnik import BolotnikHero
from mobachess_core.hero.bolotnik.definition import definition as bolotnik
from mobachess_core.hero.bolotnik.rules import BolotnikRules
from mobachess_core.hero.bolotnik.terrain import TERRAIN, MudCell, TerrainState
from mobachess_core.hero.bolotnik.volley import BOLOTNIK_VOLLEY, BolotnikState
from mobachess_core.hero.defaults import default_registry as current_registry
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.items.state import ITEMS, BoardItem, EquippedItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side


def default_registry() -> HeroRegistry:
    # Упорядоченные старые сценарии залпа явно сохраняют прежний радиус.
    return HeroRegistry(
        tuple(
            bolotnik(BolotnikRules(ultimate_radius=3)) if d.id == "BOLOTNIK" else d
            for d in current_registry().definitions
        )
    )


W, B = Side.WHITE, Side.BLACK
ORIGIN = Position(3, 3)
DESTINATIONS = (Position(6, 3), Position(6, 2), Position(2, 6))


def piece(identity: int, side: Side, position: Position, hero: str | None = None) -> Piece:
    return Piece(identity, side, Body.KNIGHT if hero else Body.PAWN, position, hero)


def game(*extra: Piece, items: ItemState = ItemState()) -> Game:
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            replace(piece(3, W, ORIGIN, "BOLOTNIK"), ultimate_charge=3),
            *extra,
        ),
        mechanics=(
            MechanicStates().with_state(BOLOTNIK_VOLLEY, BolotnikState(0)).with_state(ITEMS, items)
        ),
        castling_rights=frozenset(),
        registry=default_registry(),
        clock=lambda: 0,
    )


def units(match: Game) -> dict[int, Piece]:
    return {p.id: p for p in match.snapshot().pieces}


def test_three_unique_destinations_keep_actor_on_board_and_mud_duration() -> None:
    match = game()
    assert match.cast(W, 3, "AMBUSH").accepted
    cells = dict(match.snapshot().mechanics.get(TERRAIN).cells)
    assert tuple(cells) == tuple(sorted(DESTINATIONS))
    assert len(cells) == 3 and ORIGIN not in cells
    assert all(c.kind == "MUD" and c.expires_after_turn == 5 for c in cells.values())
    assert units(match)[3].position == ORIGIN
    assert units(match)[3].ultimate_charge == 0
    assert match.snapshot().mechanics.get(BOLOTNIK_VOLLEY).cast_sequence == 1
    assert len({match.snapshot().mechanics.get(BOLOTNIK_VOLLEY).random_state, 0}) == 2


def test_captures_follow_launch_order_not_piece_ids_and_keep_other_mud() -> None:
    match = game(
        piece(9, B, DESTINATIONS[0]), piece(4, B, DESTINATIONS[1]), piece(5, W, DESTINATIONS[2])
    )
    assert match.cast(W, 3, "AMBUSH").accepted
    captures = [e for e in match.snapshot().events if e.kind == "BOG_CAPTURE"]
    assert [e.target_id for e in captures] == [9, 4]
    assert [e.from_position for e in captures] == [ORIGIN, DESTINATIONS[0]]
    assert [e.to_position for e in captures] == list(DESTINATIONS[:2])
    assert [dict(e.effect_attributes)["launch_index"] for e in captures] == ["0", "1"]
    assert all(dict(e.effect_attributes)["volley_sequence"] == "1" for e in captures)
    assert units(match)[3].position == DESTINATIONS[1]
    assert units(match)[3].ultimate_charge == 2
    assert units(match)[5].position == DESTINATIONS[2]
    assert set(dict(match.snapshot().mechanics.get(TERRAIN).cells)) == {DESTINATIONS[2]}
    marker = next(e for e in match.snapshot().events if e.effect_type == "bolotnik.volley")
    assert dict(marker.effect_attributes)["destinations"] == "6,3;6,2;2,6"


def test_ares_kills_owner_before_next_landing_and_never_resurrects_it() -> None:
    ares = replace(piece(4, B, DESTINATIONS[0], "ARES"), body=Body.BISHOP, ultimate_charge=1)
    match = game(ares, piece(5, B, DESTINATIONS[1]))
    assert match.cast(W, 3, "AMBUSH").accepted
    assert units(match)[3].status is PieceStatus.CAPTURED
    assert units(match)[5].position == DESTINATIONS[1]
    assert not match.snapshot().mechanics.get(TERRAIN).cells
    assert [
        e.kind for e in match.snapshot().events if "CAPTURE" in e.kind or "REVENGE" in e.kind
    ] == [
        "BOG_CAPTURE",
        "ARES_REVENGE",
    ]


@pytest.mark.parametrize("protection", ["immune", "potted", "boxed"])
def test_protected_enemy_survives_landing_without_moving_owner(protection: str) -> None:
    target = piece(4, B, DESTINATIONS[0])
    items = ItemState(immunities=((4, 5),)) if protection == "immune" else ItemState()
    if protection == "potted":
        target = replace(target, potted=True)
    if protection == "boxed":
        target = replace(target, boxed_through_turn=5)
    match = game(target, items=items)
    assert match.cast(W, 3, "AMBUSH").accepted
    assert units(match)[4].position == DESTINATIONS[0]
    assert units(match)[3].position == ORIGIN
    assert DESTINATIONS[0] in dict(match.snapshot().mechanics.get(TERRAIN).cells)
    assert (
        Game.restore_state(match.export_state(), clock=lambda: 0).export_state()
        == match.export_state()
    )


def test_preview_and_rejected_king_safety_do_not_advance_random_or_sequence() -> None:
    match = game(replace(piece(4, B, Position(7, 0)), body=Body.ROOK))
    original = match.export_state()
    assert match.ability_availability(W, 3, "AMBUSH").accepted
    assert match.export_state() == original
    assert match.cast(W, 3, "AMBUSH").code == "KING_IN_CHECK"
    assert match.export_state() == original


def test_resource_rejection_does_not_consume_random() -> None:
    match = game()
    state = match.export_state()
    state = replace(
        state,
        snapshot=replace(
            state.snapshot,
            pieces=tuple(
                replace(p, ultimate_charge=2) if p.id == 3 else p for p in state.snapshot.pieces
            ),
        ),
    )
    match = Game.restore_state(state, clock=lambda: 0)
    before = match.export_state()
    assert match.cast(W, 3, "AMBUSH").code == "ULTIMATE_NOT_READY"
    assert match.export_state() == before


def test_random_candidates_always_exclude_kings_and_are_inside_nominal_radius() -> None:
    base = game()
    snapshot = base.snapshot()
    for seed in range(80):
        mechanics = snapshot.mechanics.with_state(BOLOTNIK_VOLLEY, BolotnikState(seed))
        context = default_registry().context({p.id: p for p in snapshot.pieces}, 1, mechanics)
        effect = BolotnikHero(BolotnikRules(ultimate_radius=3)).preview(
            context, AbilityRequest(3, "AMBUSH", None)
        )
        destinations = [
            Position(*(int(c) for c in cell.split(",")))
            for cell in dict(effect.events[0].effect_attributes)["destinations"].split(";")
        ]
        assert len(set(destinations)) == 3
        assert all(max(abs(p.row - 3), abs(p.column - 3)) <= 3 for p in destinations)
        assert ORIGIN not in destinations and Position(0, 0) not in destinations
        assert context.mechanics.get(BOLOTNIK_VOLLEY) == BolotnikState(seed)


def test_native_replay_and_checkpoint_preserve_draw_and_correlated_events() -> None:
    match = game(piece(9, B, DESTINATIONS[0]), piece(4, B, DESTINATIONS[1]))
    recorder = ReplayRecorder.begin(match)
    assert recorder.record(match, ReplayCommand("CAST", W, 3, ability_id="AMBUSH")).accepted
    assert replay(recorder.export_state()).export_state() == match.export_state()
    assert (
        Game.restore_state(
            decode_value(encode_value(match.export_state())), clock=lambda: 0
        ).export_state()
        == match.export_state()
    )


def test_missing_profile_flag_decodes_legacy_and_keeps_canonical_encoding() -> None:
    legacy = BolotnikRules(ultimate_captures=2, random_ambush=False, ultimate_radius=3)
    encoded = encode_value(legacy)
    assert "random_ambush" not in encoded["value"]["fields"]
    assert decode_value(encoded) == legacy
    assert StateEncoder().encode(legacy) == encoded
    assert BolotnikRules().ultimate_captures == 3 and BolotnikRules().random_ambush


def test_box_expiry_survives_without_entry_then_reentry_triggers_capture() -> None:
    target = replace(piece(4, B, DESTINATIONS[0]), body=Body.KNIGHT, boxed_through_turn=1)
    match = game(target)
    assert match.cast(W, 3, "AMBUSH").accepted
    assert match.snapshot().mechanics.get(ITEMS).is_mud_survivor(4, DESTINATIONS[0])
    assert match.move(W, 1, Position(0, 1)).accepted
    assert match.end_turn(W).accepted
    assert not units(match)[4].boxed_through_turn
    assert (
        Game.restore_state(match.export_state(), clock=lambda: 0).export_state()
        == match.export_state()
    )
    assert match.move(B, 4, Position(5, 5)).accepted
    assert not match.snapshot().mechanics.get(ITEMS).mud_survivors
    assert match.end_turn(B).accepted
    assert match.move(W, 1, Position(0, 0)).accepted
    assert match.end_turn(W).accepted
    assert match.move(B, 4, DESTINATIONS[0]).accepted
    assert units(match)[4].status is PieceStatus.CAPTURED
    assert units(match)[3].position == DESTINATIONS[0]


def test_enemy_capturing_ally_on_mud_triggers_ordinary_trap() -> None:
    ally = piece(4, W, DESTINATIONS[0])
    attacker = replace(piece(5, B, Position(7, 3)), body=Body.ROOK)
    match = game(ally, attacker)
    assert match.cast(W, 3, "AMBUSH").accepted
    assert match.move(W, 1, Position(0, 1)).accepted
    assert match.end_turn(W).accepted
    assert match.move(B, 5, DESTINATIONS[0]).accepted
    assert units(match)[4].status is PieceStatus.CAPTURED
    assert units(match)[5].status is PieceStatus.CAPTURED
    assert units(match)[3].position == DESTINATIONS[0]


def test_pudge_releases_swallowed_ally_and_kills_owner_before_next_landing() -> None:
    pudge = replace(piece(4, B, DESTINATIONS[0], "PUDGE"), body=Body.ROOK, stored_piece_id=6)
    ally = replace(piece(6, B, Position(7, 0)), position=None, status=PieceStatus.SWALLOWED)
    match = game(pudge, piece(5, B, DESTINATIONS[1]), ally)
    assert match.cast(W, 3, "AMBUSH").accepted
    assert units(match)[3].status is PieceStatus.CAPTURED
    assert units(match)[6].position == DESTINATIONS[0]
    assert units(match)[5].position == DESTINATIONS[1]
    assert not match.snapshot().mechanics.get(TERRAIN).cells


def test_insufficient_candidate_pool_rejects_without_consuming_random() -> None:
    branches = tuple(
        BoardItem(W, Position(row, column), 5)
        for row in range(7)
        for column in range(7)
        if Position(row, column) not in (ORIGIN, Position(0, 0), *DESTINATIONS[:2])
    )
    match = game(items=ItemState(branches=branches))
    original = match.export_state()
    assert match.ability_availability(W, 3, "AMBUSH").accepted
    assert match.cast(W, 3, "AMBUSH").code == "NO_ABILITY_TARGETS"
    assert match.export_state() == original


def test_telescope_expands_candidate_pool_but_foreign_mud_and_branches_stay_excluded() -> None:
    match = game(items=ItemState(inventory=(EquippedItem(3, 0, "LOST_TELESCOPE"),)))
    snapshot = match.snapshot()
    pieces = {p.id: p for p in snapshot.pieces}
    pieces[4] = piece(4, B, Position(7, 0), "BOLOTNIK")
    excluded = Position(2, 2)
    own = Position(2, 3)
    state = snapshot.mechanics.with_state(
        TERRAIN,
        TerrainState(
            (
                (excluded, MudCell(4, "MUD", 5)),
                (own, MudCell(3, "MUD", 3)),
            )
        ),
    )
    found_extended = found_own = False
    for seed in range(80):
        context = default_registry().context(
            pieces, 1, state.with_state(BOLOTNIK_VOLLEY, BolotnikState(seed))
        )
        effect = BolotnikHero(BolotnikRules(ultimate_radius=3)).preview(
            context, AbilityRequest(3, "AMBUSH", None)
        )
        destinations = [
            Position(*(int(c) for c in cell.split(",")))
            for cell in dict(effect.events[0].effect_attributes)["destinations"].split(";")
        ]
        assert excluded not in destinations
        assert all(max(abs(p.row - 3), abs(p.column - 3)) <= 4 for p in destinations)
        found_extended |= any(max(abs(p.row - 3), abs(p.column - 3)) == 4 for p in destinations)
        found_own |= own in destinations
    assert found_extended and found_own


def test_own_mud_is_refreshed_instead_of_excluded() -> None:
    match = game()
    state = match.export_state()
    terrain = TerrainState(((DESTINATIONS[0], MudCell(3, "MUD", 3)),))
    match = Game.restore_state(
        replace(
            state,
            snapshot=replace(
                state.snapshot, mechanics=state.snapshot.mechanics.with_state(TERRAIN, terrain)
            ),
        ),
        clock=lambda: 0,
    )
    assert match.cast(W, 3, "AMBUSH").accepted
    cells = dict(match.snapshot().mechanics.get(TERRAIN).cells)
    assert cells[DESTINATIONS[0]].expires_after_turn == 5
    assert len(cells) == 3
