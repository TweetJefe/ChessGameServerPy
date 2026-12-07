"""Item effects use the same authoritative preview and cast paths."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.kikimora.kikimora import KikimoraHero
from mobachess_core.hero.leshy.mechanic import LESHY
from mobachess_core.hero.moleminer.mine_reaction import blast
from mobachess_core.hero.supernova.supernova import SupernovaHero
from mobachess_core.hero.zeus.lightning import LIGHTNING
from mobachess_core.items.state import ITEMS, EquippedItem, ItemState
from mobachess_core.mechanic.spells import SPELLS, BorrowedAbility, SpellState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, Position, Side
from support.legacy_heroes import legacy_ebisu_registry

W, B = Side.WHITE, Side.BLACK


def sq(cell: str) -> Position:
    return Position(int(cell[1]) - 1, ord(cell[0]) - 97)


def p(i: int, side: Side, body: Body, cell: str, hero: str | None = None, charge: int = 0) -> Piece:
    return Piece(i, side, body, sq(cell), hero, ultimate_charge=charge)


def game(
    *pieces: Piece, items: ItemState = ItemState(), turn: int = 1, spells: SpellState = SpellState()
) -> Game:
    return Game.from_pieces(
        (p(1, W, Body.KING, "a1"), p(2, B, Body.KING, "h8"), *pieces),
        mechanics=MechanicStates().with_state(ITEMS, items).with_state(SPELLS, spells),
        turn_number=turn,
        clock=lambda: 0,
        castling_rights=frozenset(),
        registry=legacy_ebisu_registry(),
    )


def test_root_previews_free_ultimate_preserves_charge_and_spends_only_on_success() -> None:
    match = game(
        p(3, W, Body.BISHOP, "d4", "KIKIMORA", 1),
        p(4, B, Body.PAWN, "e4"),
        items=ItemState(roots=frozenset({3})),
    )
    before = match.export_state()
    assert match.ability_availability(W, 3, "CLAY_POT").accepted
    assert sq("e4") in match.ability_targets(W, 3, "CLAY_POT")
    assert match.export_state() == before
    assert not match.cast(W, 3, "CLAY_POT", sq("g4")).accepted
    assert match.export_state() == before
    assert match.cast(W, 3, "CLAY_POT", sq("e4")).accepted
    state = match.snapshot()
    assert next(piece for piece in state.pieces if piece.id == 4).potted
    assert next(piece for piece in state.pieces if piece.id == 3).ultimate_charge == 1
    assert not state.mechanics.get(ITEMS).has_root(3)


def test_root_does_not_remove_active_cooldown_or_invent_passive_ultimate() -> None:
    match = game(
        replace(p(3, W, Body.BISHOP, "d4", "ARES"), cooldown=1),
        items=ItemState(roots=frozenset({3})),
    )
    assert match.ability_availability(W, 3, "SPEAR").code == "ABILITY_COOLDOWN"
    assert match.ability_availability(W, 3, "REVENGE").code == "NO_ABILITY"
    assert match.snapshot().mechanics.get(ITEMS).has_root(3)


def test_borrowed_free_ultimate_keeps_root_and_maturation() -> None:
    copied = SpellState(((4, "CLAY_POT"),), ((3, BorrowedAbility("CLAY_POT", 4, 1)),))
    items = ItemState(roots=frozenset({3}))
    early = game(
        p(3, W, Body.BISHOP, "d4", "GINSENG"),
        p(4, B, Body.BISHOP, "e4", "KIKIMORA"),
        items=items,
        spells=copied,
    )
    assert early.ability_availability(W, 3, "CLAY_POT", True).code == "BORROWED_NOT_READY"
    match = game(
        p(3, W, Body.BISHOP, "d4", "GINSENG"),
        p(4, B, Body.BISHOP, "e4", "KIKIMORA"),
        items=items,
        spells=copied,
        turn=3,
    )
    assert match.cast(W, 3, "CLAY_POT", sq("e4"), borrowed=True).accepted
    assert match.snapshot().mechanics.get(ITEMS).has_root(3)
    assert not match.snapshot().mechanics.get(SPELLS).borrowed


@pytest.mark.parametrize(
    "hero,body,ability,target",
    [
        ("PUDGE", Body.ROOK, "HOOK", "d8"),
        ("LUMESHARD", Body.BISHOP, "LASER", "d8"),
        ("KIKIMORA", Body.BISHOP, "YARN", "d7"),
        ("ZEUS", Body.ROOK, "CHAIN_LIGHTNING", "d8"),
    ],
)
def test_telescope_extends_targets_for_native_and_borrowed(
    hero: str,
    body: Body,
    ability: str,
    target: str,
) -> None:
    for borrowed in (False, True):
        actor = p(3, W, Body.BISHOP if borrowed else body, "d4", "GINSENG" if borrowed else hero)
        source = p(5, B, body, "b7", hero if borrowed else None)
        target_piece = p(4, B, Body.PAWN, target)
        spells = (
            SpellState(((5, ability),), ((3, BorrowedAbility(ability, 5, 1)),))
            if borrowed
            else SpellState()
        )
        plain = game(actor, target_piece, source, spells=spells, turn=3)
        assert sq(target) not in plain.ability_targets(W, 3, ability, borrowed)
        match = game(
            actor,
            target_piece,
            source,
            spells=spells,
            turn=3,
            items=ItemState(inventory=(EquippedItem(3, 0, "LOST_TELESCOPE"),)),
        )
        assert sq(target) in match.ability_targets(W, 3, ability, borrowed)
        assert match.cast(W, 3, ability, sq(target), borrowed=borrowed).accepted


def test_telescope_two_stage_displace_extends_first_selection_only() -> None:
    # Тактическая позиция: стартовая перезарядка уже закончилась.
    match = game(
        replace(p(3, W, Body.BISHOP, "c3", "GINSENG"), starting_color=0),
        p(4, B, Body.PAWN, "g3"),
        items=ItemState(inventory=(EquippedItem(3, 0, "LOST_TELESCOPE"),)),
    )
    requests = match.ability_requests(W, 3, "DISPLACE")
    assert AbilityRequest(3, "DISPLACE", sq("g3"), sq("g4")) in requests
    assert AbilityRequest(3, "DISPLACE", sq("g3"), sq("g5")) not in requests
    assert not match.cast(W, 3, "DISPLACE", sq("g3"), sq("g5")).accepted
    assert match.cast(W, 3, "DISPLACE", sq("g3"), sq("g4")).accepted


def test_telescope_spear_query_matches_extended_execution() -> None:
    match = game(
        p(3, W, Body.BISHOP, "d4", "ARES"),
        items=ItemState(inventory=(EquippedItem(3, 0, "LOST_TELESCOPE"),)),
    )
    assert sq("h4") in match.ability_targets(W, 3, "SPEAR")
    assert match.cast(W, 3, "SPEAR", sq("h4")).accepted


@pytest.mark.parametrize(
    "hero,body,ability",
    [
        ("PUDGE", Body.ROOK, "HOOK"),
        ("LUMESHARD", Body.BISHOP, "LASER"),
        ("KIKIMORA", Body.BISHOP, "YARN"),
        ("ZEUS", Body.ROOK, "CHAIN_LIGHTNING"),
        ("BOUNTY_CROW", Body.PAWN, "BOUNTY"),
    ],
)
def test_immunity_rejects_hostile_direct_magic_without_mutation(
    hero: str,
    body: Body,
    ability: str,
) -> None:
    match = game(
        p(3, W, body, "d4", hero), p(4, B, Body.PAWN, "e4"), items=ItemState(immunities=((4, 5),))
    )
    before = match.export_state()
    assert sq("e4") not in match.ability_targets(W, 3, ability)
    assert match.cast(W, 3, ability, sq("e4")).code == "MAGIC_IMMUNE"
    assert match.export_state() == before


def test_immunity_does_not_block_allied_magic_or_ordinary_capture() -> None:
    match = game(
        p(3, W, Body.ROOK, "d4", "PUDGE", 2),
        p(4, W, Body.PAWN, "e4"),
        items=ItemState(immunities=((4, 5),)),
    )
    assert match.cast(W, 3, "SWALLOW", sq("e4")).accepted
    match = game(
        p(3, W, Body.ROOK, "d4"), p(4, B, Body.PAWN, "e4"), items=ItemState(immunities=((4, 5),))
    )
    assert match.move(W, 3, sq("e4")).accepted


def test_immunity_skips_chain_secondary_target_and_new_enemy_forest() -> None:
    match = game(
        p(3, W, Body.ROOK, "d4", "ZEUS"),
        p(4, B, Body.PAWN, "e4"),
        p(5, B, Body.PAWN, "f4"),
        items=ItemState(immunities=((5, 5),)),
    )
    assert match.cast(W, 3, "CHAIN_LIGHTNING", sq("e4")).accepted
    lightning = match.snapshot().mechanics.get(LIGHTNING)
    assert lightning.count(3, 4) == 1 and lightning.count(3, 5) == 0
    match = game(
        p(3, W, Body.PAWN, "d4", "LESHY", 2),
        p(4, B, Body.PAWN, "e4"),
        p(5, W, Body.PAWN, "c4"),
        items=ItemState(immunities=((4, 5), (5, 5))),
    )
    assert match.cast(W, 3, "leshy.forest").accepted
    assert {tree.target for tree in match.snapshot().mechanics.get(LESHY).trees} == {5}


def test_telescope_does_not_extend_yarn_secondary_or_blast_footprint() -> None:
    pieces = (
        p(3, W, Body.BISHOP, "d4", "KIKIMORA"),
        p(4, B, Body.PAWN, "e4"),
        p(5, B, Body.PAWN, "h4"),
    )
    context = HeroActionContext(
        {piece.id: piece for piece in pieces},
        mechanics=MechanicStates().with_state(
            ITEMS, ItemState(inventory=(EquippedItem(3, 0, "LOST_TELESCOPE"),))
        ),
    )
    effect = KikimoraHero().preview(context, AbilityRequest(3, "YARN", sq("e4")))
    assert {piece.id for piece in effect.updates} == {4}


def test_immunity_skips_enemy_aoe_but_keeps_allied_blast_damage() -> None:
    pieces = (
        p(3, W, Body.PAWN, "d4", "MOLEMINER"),
        p(4, B, Body.PAWN, "e4"),
        p(5, W, Body.PAWN, "c4"),
        p(6, B, Body.PAWN, "f4"),
    )
    context = default_registry().context(
        {piece.id: piece for piece in pieces},
        1,
        MechanicStates().with_state(ITEMS, ItemState(immunities=((4, 5), (5, 5)))),
    )
    effect = blast(context, 3, sq("e4"))
    assert 4 not in {capture.victim_id for capture in effect.captures}
    effect = blast(context, 3, sq("c4"))
    assert 5 in {capture.victim_id for capture in effect.captures}
    nova = SupernovaHero()
    actor = p(3, W, Body.ARCHBISHOP, "d4", "SUPERNOVA")
    context = replace(context, pieces={**context.pieces, 3: actor})
    effect = nova.preview_available(context, AbilityRequest(3, "supernova.pull", sq("d4")))
    assert 4 not in {piece.id for piece in effect.updates}


def test_immune_ambush_entry_survives_expiry_restore_then_real_reentry_dies() -> None:
    from mobachess_core.hero.bolotnik.terrain import TERRAIN
    from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay

    match = Game.from_pieces(
        (
            p(1, W, Body.KING, "a1"),
            p(2, B, Body.KING, "h8"),
            p(3, W, Body.KNIGHT, "e4"),
            p(4, B, Body.KNIGHT, "f5", "BOLOTNIK", 2),
        ),
        active=B,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates().with_state(ITEMS, ItemState(immunities=((3, 4),))),
        registry=legacy_ebisu_registry(),
    )
    recorder = ReplayRecorder.begin(match)

    def command(
        kind: str,
        side: Side,
        identity: int | None = None,
        cell: str | None = None,
        ability: str | None = None,
    ) -> None:
        result = recorder.record(
            match,
            ReplayCommand(kind, side, identity, sq(cell) if cell else None, ability_id=ability),
        )
        assert result.accepted, result

    command("CAST", B, 4, ability="AMBUSH")
    command("MOVE", B, 2, "g8")
    command("END_TURN", B)
    command("MOVE", W, 3, "g5")
    assert match.snapshot().mechanics.get(ITEMS).is_mud_survivor(3, sq("g5"))
    assert sq("g5") in dict(match.snapshot().mechanics.get(TERRAIN).cells)
    command("END_TURN", W)
    command("MOVE", B, 2, "h8")
    command("END_TURN", B)
    assert not match.snapshot().mechanics.get(ITEMS).immune(3)
    restored = Game.restore_state(match.export_state(), clock=lambda: 0)
    assert restored.export_state() == match.export_state()
    command("MOVE", W, 3, "h7")
    assert not match.snapshot().mechanics.get(ITEMS).mud_survivors
    command("END_TURN", W)
    command("MOVE", B, 2, "g8")
    command("END_TURN", B)
    command("MOVE", W, 3, "g5")
    assert next(piece for piece in match.snapshot().pieces if piece.id == 3).position is None
    assert not match.snapshot().mechanics.get(ITEMS).mud_survivors
    assert replay(recorder.export_state()).export_state() == match.export_state()


def test_immune_mine_entry_consumes_mine_without_rewards_then_expires_and_restores() -> None:
    from mobachess_core.hero.moleminer.mines import MINES
    from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay

    match = Game.from_pieces(
        (
            p(1, W, Body.KING, "a1"),
            p(2, B, Body.KING, "h8"),
            p(3, W, Body.KNIGHT, "f3"),
            p(4, B, Body.PAWN, "d4", "MOLEMINER"),
        ),
        active=B,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates().with_state(ITEMS, ItemState(immunities=((3, 4),))),
        registry=legacy_ebisu_registry(),
    )
    recorder = ReplayRecorder.begin(match)

    def record(command: ReplayCommand) -> None:
        result = recorder.record(match, command)
        assert result.accepted, result

    record(ReplayCommand("CAST", B, 4, ability_id="PLANT_MINE"))
    record(ReplayCommand("MOVE", B, 4, sq("d3")))
    record(ReplayCommand("END_TURN", B))
    record(ReplayCommand("MOVE", W, 3, sq("d4")))
    snapshot = match.snapshot()
    assert not snapshot.mechanics.get(MINES).cells
    assert snapshot.mechanics.get(MINES).triggers[-1].victim_id == 3
    assert next(piece for piece in snapshot.pieces if piece.id == 3).position == sq("d4")
    assert next(piece for piece in snapshot.pieces if piece.id == 4).ultimate_charge == 0
    assert snapshot.white_halves == snapshot.black_halves == 0
    record(ReplayCommand("END_TURN", W))
    record(ReplayCommand("MOVE", B, 2, sq("g8")))
    record(ReplayCommand("END_TURN", B))
    restored = Game.restore_state(match.export_state(), clock=lambda: 0)
    assert not restored.snapshot().mechanics.get(ITEMS).immune(3)
    assert restored.move(W, 3, sq("f5")).accepted
    record(ReplayCommand("MOVE", W, 3, sq("f5")))
    assert replay(recorder.export_state()).export_state() == match.export_state()


@pytest.mark.parametrize("source_side,expected", [(B, "SUCCESS"), (W, "SUCCESS")])
def test_immunity_blocks_hostile_cloud_and_friendly_cloud_never_silences(
    source_side: Side,
    expected: str,
) -> None:
    from mobachess_core.hero.faun.mechanic import FAUN, Cloud, FaunState

    match = Game.from_pieces(
        (
            p(1, W, Body.KING, "a1"),
            p(2, B, Body.KING, "h8"),
            replace(p(3, W, Body.BISHOP, "d4", "GINSENG"), starting_color=0),
            p(4, source_side, Body.KNIGHT, "g6", "FAUN"),
        ),
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates()
        .with_state(FAUN, FaunState(clouds=(Cloud(4, sq("d4"), 1, 7),)))
        .with_state(ITEMS, ItemState(immunities=((3, 5),))),
        registry=legacy_ebisu_registry(),
    )
    assert match.ability_availability(W, 3, "DISPLACE").code == expected
    result = match.cast(W, 3, "DISPLACE", sq("d4"), sq("d5"))
    assert result.code == expected


def test_immunity_blocks_hostile_revenge_after_an_ordinary_capture() -> None:
    match = game(
        p(3, W, Body.ROOK, "d1"),
        p(4, B, Body.BISHOP, "d4", "ARES", 1),
        items=ItemState(immunities=((3, 5),)),
    )
    assert match.move(W, 3, sq("d4")).accepted
    assert next(piece for piece in match.snapshot().pieces if piece.id == 3).position == sq("d4")
    assert next(piece for piece in match.snapshot().pieces if piece.id == 4).position is None
    assert not any(event.kind == "ARES_REVENGE" for event in match.snapshot().events)


@pytest.mark.parametrize("status,code", [("potted", "POTTED"), ("stunned_through_turn", "STUNNED")])
def test_immunity_does_not_remove_existing_piece_statuses(status: str, code: str) -> None:
    actor = replace(
        p(3, W, Body.BISHOP, "d4", "GINSENG"), **{status: True if status == "potted" else 3}
    )
    match = game(actor, items=ItemState(immunities=((3, 5),)))
    assert match.ability_availability(W, 3, "DISPLACE").code == code
    assert getattr(
        next(piece for piece in match.snapshot().pieces if piece.id == 3), status
    ) == getattr(actor, status)


def test_immune_king_can_consume_enemy_mine_without_damage() -> None:
    from mobachess_core.hero.moleminer.mines import MINES

    match = Game.from_pieces(
        (
            p(1, W, Body.KING, "e3"),
            p(2, B, Body.KING, "h8"),
            p(3, W, Body.ROOK, "b1"),
            p(4, B, Body.PAWN, "d4", "MOLEMINER"),
        ),
        active=B,
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates().with_state(ITEMS, ItemState(immunities=((1, 5),))),
        registry=legacy_ebisu_registry(),
    )
    assert match.cast(B, 4, "PLANT_MINE").accepted
    assert match.move(B, 4, sq("d3")).accepted
    assert match.end_turn(B).accepted
    assert sq("d4") in match.legal_moves(W, 1)
    assert match.move(W, 1, sq("d4")).accepted
    assert not match.snapshot().mechanics.get(MINES).cells
    assert next(piece for piece in match.snapshot().pieces if piece.id == 1).position == sq("d4")
