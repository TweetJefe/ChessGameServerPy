import json
from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.creation.state import CREATION, CreationState, Evolution, PieceBirth
from mobachess_core.draft.session import MatchDraft
from mobachess_core.draft.state import Phase
from mobachess_core.economy.gold import GOLD, BountyMark, GoldChange, GoldState
from mobachess_core.hero.bolotnik.terrain import TERRAIN, MudCell, TerrainState
from mobachess_core.hero.clownganger.mechanic import CLOWN, ClownState, Illusion
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.ebisu.definition import definition as pudge
from mobachess_core.hero.ebisu.rules import EbisuRules
from mobachess_core.hero.faun.mechanic import FAUN, Cloud, FaunState, Invisibility
from mobachess_core.hero.leshy.mechanic import LESHY, LeshyState, Tree, Vine
from mobachess_core.hero.moleminer.mines import MINES, Blast, MineCell, MineState, Trigger
from mobachess_core.hero.phoenix.mechanic import PHOENIX, Incubation, PhoenixState
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.shiva.mechanic import SHIVA, Lotus, ShivaState
from mobachess_core.hero.sunwukong.mechanic import WUKONG, Form, Origin, WukongState
from mobachess_core.hero.supernova.mechanic import SUPERNOVA, SupernovaState
from mobachess_core.hero.zeus.lightning import (
    LIGHTNING,
    LightningCharge,
    LightningPulse,
    LightningState,
)
from mobachess_core.history.positions import POSITION_HISTORY, PositionFrame, PositionHistory
from mobachess_core.mechanic.spells import SPELLS, BorrowedAbility, SpellState
from mobachess_core.mechanic.storage import MechanicKey, MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonRecord, SummonState
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.recovery import GameState
from mobachess_core.state.models import Body, GameMode, Piece, PieceStatus, Position, Side
from mobachess_core.turn.state import TURN_FLOW, PendingSkip, TurnFlowState

W, B = Side.WHITE, Side.BLACK


def sq(value: str) -> Position:
    return Position(int(value[1]) - 1, ord(value[0]) - 97)


def piece(identity: int, side: Side, body: Body, square: str, hero: str | None = None) -> Piece:
    return Piece(identity, side, body, sq(square), hero)


class Clock:
    def __init__(self, now: int = 0) -> None:
        self.now, self.reads = now, 0

    def __call__(self) -> int:
        self.reads += 1
        return self.now


def roundtrip(value):
    return decode_value(json.loads(json.dumps(encode_value(value))))


def custom(
    *units: Piece,
    clock: Clock,
    mechanics: MechanicStates = MechanicStates(),
    mode: GameMode = GameMode.MOBA,
    rights=frozenset(),
) -> Game:
    return Game.from_pieces(
        (piece(1, W, Body.KING, "a1"), piece(2, B, Body.KING, "h8"), *units),
        clock=clock,
        mechanics=mechanics,
        mode=mode,
        castling_rights=rights,
    )


def test_game_export_restore_preserves_budget_elapsed_and_all_private_containers() -> None:
    clock = Clock(100)
    game = Game(clock=clock)
    clock.now += 3_000_000_000
    game.tick()
    assert game.move(W, 9, sq("a3")).accepted
    before, calls = game.snapshot(), clock.reads
    state = roundtrip(game.export_state())
    assert clock.reads == calls and game.snapshot() == before
    fresh = Clock(9_000_000_000_000)
    recovered = Game.restore_state(state, clock=fresh)
    assert fresh.reads == 1 and recovered.snapshot() == before
    assert recovered.export_state() == state
    assert recovered.end_turn(W).accepted and game.end_turn(W).accepted
    fresh.now += 2_000_000_000
    clock.now += 2_000_000_000
    assert recovered.move(B, 17, sq("a6")) == game.move(B, 17, sq("a6"))
    assert recovered.snapshot() == game.snapshot()


def test_game_fork_does_not_read_or_rebase_clock_and_isolates_commands() -> None:
    clock = Clock(100)
    game = Game(clock=clock)
    before, calls = game.snapshot(), clock.reads
    candidate = game.fork()
    assert candidate.snapshot() == before and clock.reads == calls
    clock.now += 4_000_000_000
    assert candidate.move(W, 9, sq("a3")).accepted
    assert candidate.snapshot().clock.white_ns == 596_000_000_000
    assert game.snapshot() == before
    assert game.move(W, 9, sq("a3")).accepted
    assert candidate.export_state() == game.export_state()


def test_en_passant_and_classic_halfmove_state_survive_recovery() -> None:
    source = Clock()
    game = custom(
        piece(3, W, Body.PAWN, "e2"),
        piece(4, B, Body.PAWN, "d4"),
        clock=source,
        mode=GameMode.CLASSIC,
    )
    assert game.move(W, 3, sq("e4")).accepted
    restored = Game.restore_state(roundtrip(game.export_state()), clock=Clock(10_000))
    assert restored.snapshot().en_passant_target == sq("e3")
    assert restored.move(B, 4, sq("e3")) == game.move(B, 4, sq("e3"))
    assert restored.snapshot() == game.snapshot()


def test_castling_rights_are_not_inferred_or_restored_after_being_lost() -> None:
    game = Game.from_pieces(
        (piece(1, W, Body.KING, "e1"), piece(2, B, Body.KING, "e8"), piece(3, W, Body.ROOK, "h1")),
        clock=Clock(),
        mode=GameMode.CLASSIC,
        castling_rights=frozenset(((W, True),)),
    )
    restored = Game.restore_state(roundtrip(game.export_state()), clock=Clock(1000))
    assert restored.move(W, 1, sq("g1")) == game.move(W, 1, sq("g1"))
    assert restored.snapshot() == game.snapshot() and not restored.snapshot().castling_rights
    again = Game.restore_state(roundtrip(restored.export_state()), clock=Clock(2))
    assert not again.snapshot().castling_rights


def test_repetition_counter_and_seventy_five_move_clock_continue_from_saved_value() -> None:
    game = custom(
        piece(3, W, Body.ROOK, "b1"),
        piece(4, B, Body.ROOK, "g8"),
        clock=Clock(),
        mode=GameMode.CLASSIC,
    )
    cycle = ((W, 3, "b2"), (B, 4, "g7"), (W, 3, "b1"), (B, 4, "g8"))
    for _ in range(3):
        for side, identity, target in cycle:
            assert game.move(side, identity, sq(target)).accepted
    state = roundtrip(game.export_state())
    restored = Game.restore_state(state, clock=Clock(100))
    for side, identity, target in cycle:
        assert restored.move(side, identity, sq(target)) == game.move(side, identity, sq(target))
    assert restored.snapshot() == game.snapshot()
    assert restored.snapshot().outcome.reason == "FIVEFOLD_REPETITION"
    quiet = Game.restore_state(replace(state, halfmove_clock=149), clock=Clock())
    assert quiet.move(W, 3, sq("b2")).accepted
    assert quiet.snapshot().outcome.reason == "SEVENTY_FIVE_MOVE_RULE"


@pytest.mark.parametrize("family", ("summons", "wukong", "shiva", "supernova"))
def test_random_ability_continuation_after_new_clock_epoch(family: str) -> None:
    mechanics = MechanicStates()
    if family == "summons":
        actor = replace(piece(3, W, Body.ROOK, "d4", "ZEUS"), ultimate_charge=2)
        units = (actor, piece(4, B, Body.PAWN, "d6"), piece(5, B, Body.PAWN, "f4"))
        mechanics = mechanics.with_state(SUMMONS, SummonState(random_state=-71)).with_state(
            LIGHTNING, LightningState((LightningCharge(3, 4, 1, 7), LightningCharge(3, 5, 1, 7)))
        )
        ability, target = "THUNDERSTORM", None
    elif family == "wukong":
        units = (piece(3, W, Body.PAWN, "d4", "SUN_WUKONG"),)
        mechanics = mechanics.with_state(WUKONG, WukongState(31, -31))
        ability, target = "sunwukong.shapeshift", None
    elif family == "shiva":
        actor = replace(piece(3, W, Body.ROOK, "d4", "SHIVA"), ultimate_charge=2)
        units = (
            actor,
            replace(piece(4, W, Body.PAWN, "b2"), position=None, status=PieceStatus.CAPTURED),
            replace(
                piece(5, B, Body.PAWN, "b7", "STRIX"), position=None, status=PieceStatus.CAPTURED
            ),
        )
        mechanics = mechanics.with_state(SHIVA, ShivaState(0, 0))
        ability, target = "shiva.rebirth", None
    else:
        actor = replace(piece(3, W, Body.ARCHBISHOP, "d4", "SUPERNOVA"), ultimate_charge=1)
        units = (actor, piece(4, W, Body.ROOK, "c4"), piece(5, B, Body.KNIGHT, "e4"))
        mechanics = mechanics.with_state(SUPERNOVA, SupernovaState(31, -71))
        ability, target = "supernova.shuffle", sq("d4")
    game = custom(*units, clock=Clock(), mechanics=mechanics)
    restored = Game.restore_state(roundtrip(game.export_state()), clock=Clock(999_000_000_000))
    result = game.cast(W, 3, ability, target)
    assert result.accepted, result.code
    assert restored.cast(W, 3, ability, target) == result
    assert restored.snapshot() == game.snapshot()


def test_custom_local_rule_parameters_survive_but_custom_callbacks_are_rejected() -> None:
    definitions = default_registry().definitions
    changed = pudge(EbisuRules(7, 3, False, False))
    registry = HeroRegistry(tuple(changed if d.id == "PUDGE" else d for d in definitions))
    game = Game(clock=Clock(), registry=registry)
    restored = Game.restore_state(roundtrip(game.export_state()), clock=Clock(10))
    assert restored.hero_definition("PUDGE").behavior.rules == changed.behavior.rules
    unsupported = HeroRegistry(
        tuple(
            replace(d, visibility_hooks=(lambda *_: False,)) if d.id == "PUDGE" else d
            for d in definitions
        )
    )
    with pytest.raises(ValueError, match="callbacks"):
        Game(clock=Clock(), registry=unsupported).export_state()


def test_codec_all_mechanics_nested_records_and_canonical_keys_roundtrip() -> None:
    pos = sq("b2")
    incubation = Incubation("GINSENG", Body.BISHOP, 7)
    entries = (
        (
            GOLD,
            GoldState(True, 2, 0, (BountyMark(1, 2, 4),), (GoldChange(1, "CAPTURE", W, 1, 2, 2),)),
        ),
        (SUMMONS, SummonState(True, -71, (SummonRecord(3, 1, 1, 7, pos, "DEATH"),))),
        (TERRAIN, TerrainState(((pos, MudCell(1, "MUD", 5)),))),
        (
            MINES,
            MineState(((pos, MineCell(1, 1)),), (Trigger(1, 2, pos, 1),), (Blast(1, 1, pos, pos),)),
        ),
        (
            LIGHTNING,
            LightningState(
                (LightningCharge(1, 2, 2, 5),), (LightningPulse(1, 2, 1, pos, "CHARGE"),)
            ),
        ),
        (FAUN, FaunState((Cloud(1, pos, 1, 5),), ((2, Invisibility(1, 5)),))),
        (LESHY, LeshyState((Vine(1, 1, 5, (pos,)),), (Tree(1, 2, 1, 5, pos),))),
        (
            PHOENIX,
            PhoenixState(((1, incubation),), ((2, "PHOENIX"),), ((1, incubation), (2, incubation))),
        ),
        (SUPERNOVA, SupernovaState(31, -71)),
        (
            WUKONG,
            WukongState(31, -71, ((1, Form(Body.PAWN, Body.ROOK, 5)),), ((2, Origin(1, 1, pos)),)),
        ),
        (CLOWN, ClownState((Illusion(3, 1, pos, 1, 5, True),), 1, 1, frozenset((1,)))),
        (SHIVA, ShivaState(31, -71, (Lotus(3, 1, 1, 5, 2, pos),))),
        (
            CREATION,
            CreationState(
                (
                    PieceBirth(
                        3,
                        1,
                        2,
                        1,
                        "BABA_YAGA",
                        Body.PAWN,
                        None,
                        0,
                        pos,
                        "shiva.rebirth",
                        Evolution("IZBA", Body.ROOK, 3),
                    ),
                ),
                frozenset((3,)),
                frozenset((3,)),
            ),
        ),
        (SPELLS, SpellState(((1, "HOOK"),), ((2, BorrowedAbility("HOOK", 1, 1)),))),
        (POSITION_HISTORY, PositionHistory((PositionFrame(1, W, ((1, pos),)),))),
        (TURN_FLOW, TurnFlowState(PendingSkip(1, 2, B))),
    )
    state = MechanicStates(entries)
    recovered = roundtrip(state)
    assert recovered == state
    assert all(a is b for (a, _), (b, _) in zip(recovered.entries, entries, strict=True))
    aliases = {(W, 3): 11, (B, 4): 12}
    assert roundtrip({"aliases": aliases, "values": (frozenset((W, B)), [True, None, 7])}) == {
        "aliases": aliases,
        "values": (frozenset((W, B)), [True, None, 7]),
    }


@pytest.mark.parametrize(
    "corruption", ("version", "type", "field", "bool_int", "key", "duplicate_map")
)
def test_codec_fails_closed_for_unknown_versions_types_fields_and_wrong_shapes(
    corruption: str,
) -> None:
    payload = encode_value(piece(3, W, Body.PAWN, "a2"))
    if corruption == "version":
        payload["version"] = 2
    elif corruption == "type":
        payload["value"]["$type"] = "os.system"
    elif corruption == "field":
        payload["value"]["fields"]["unknown"] = 1
    elif corruption == "bool_int":
        payload["value"]["fields"]["id"] = True
    elif corruption == "key":
        payload["value"] = {"$key": "unknown"}
    else:
        payload["value"] = {"$map": [["same", 1], ["same", 2]]}
    with pytest.raises(ValueError):
        decode_value(payload)
    with pytest.raises(ValueError):
        encode_value(MechanicKey("economy", GoldState, GoldState()))


def test_invalid_game_counter_events_and_placement_are_rejected_before_publication() -> None:
    state = Game(clock=Clock()).export_state()
    assert isinstance(state, GameState)
    key, count = state.repetitions[0]
    occupied, active, rights, ep = key
    duplicate = (occupied + occupied[:1], active, rights, ep)
    malformed = (occupied[:-1] + ((0, 0, {}, "KING"),), active, rights, ep)
    for bad_key in (duplicate, malformed):
        with pytest.raises(ValueError):
            Game.restore_state(replace(state, repetitions=((bad_key, count),)), clock=Clock())
    for bad in (
        replace(state, halfmove_clock=-1),
        replace(state, board_order=()),
        replace(state, repetitions=()),
        replace(state, snapshot=replace(state.snapshot, turn_number=0)),
    ):
        with pytest.raises(ValueError):
            Game.restore_state(bad, clock=Clock())


def test_draft_reserve_rebase_does_not_double_charge_or_expire_downtime() -> None:
    clock = Clock()
    draft = MatchDraft(clock=clock)
    clock.now = 30_000_000_000
    draft.tick()
    before, calls = draft.snapshot(), clock.reads
    checkpoint = roundtrip(draft.export_state())
    assert checkpoint.reserve_ns[W] == 60_000_000_000
    assert checkpoint.elapsed_ns == 30_000_000_000 and clock.reads == calls
    new_clock = Clock(900_000_000_000)
    restored = MatchDraft.restore_state(checkpoint, clock=new_clock)
    assert restored.snapshot() == before and new_clock.reads == 1
    for c in (clock, new_clock):
        c.now += 49_999_999_999
    assert restored.tick() == draft.tick() and draft.snapshot().step == 0
    for c in (clock, new_clock):
        c.now += 1
    assert restored.tick() == draft.tick() and draft.snapshot().step == 1


def test_draft_preparation_manual_placement_and_completed_cache_survive_recovery() -> None:
    clock = Clock()
    draft = MatchDraft(clock=clock)
    while draft.snapshot().phase is Phase.SELECTION:
        assert draft.choose(draft.snapshot().expected.side, draft.available_heroes()[0]).accepted
    hero = draft.snapshot().rosters[W][0]
    assert draft.place(W, hero, draft.placement_targets(W, hero)[-1]).accepted
    clock.now = 7_000_000_000
    draft.tick()
    fresh = Clock(100_000_000_000)
    restored = MatchDraft.restore_state(roundtrip(draft.export_state()), clock=fresh)
    assert restored.snapshot() == draft.snapshot()
    clock.now += 53_000_000_000
    fresh.now += 53_000_000_000
    assert restored.completed_draft() == draft.completed_draft()
    again = MatchDraft.restore_state(roundtrip(restored.export_state()), clock=Clock(4))
    assert again.snapshot() == restored.snapshot()
    assert again.completed_draft() == restored.completed_draft()
    with pytest.raises(ValueError):
        MatchDraft.restore_state(
            replace(draft.export_state(), reserve_ns={W: 60, B: 60}), clock=Clock()
        )


def test_custom_board_default_latent_castling_rights_roundtrip_without_new_castling() -> None:
    game = Game.from_pieces(
        (piece(1, W, Body.KING, "a1"), piece(2, B, Body.KING, "h8")), clock=Clock()
    )
    state = roundtrip(game.export_state())
    assert len(state.snapshot.castling_rights) == 4
    restored = Game.restore_state(state, clock=Clock(1000))
    assert restored.export_state() == state
    assert not restored.move(W, 1, sq("c1")).accepted
    assert restored.snapshot().pieces == game.snapshot().pieces
    home = Game.from_pieces(
        (piece(1, W, Body.KING, "e1"), piece(2, B, Body.KING, "e8")), clock=Clock()
    )
    recovered_home = Game.restore_state(roundtrip(home.export_state()), clock=Clock())
    assert not recovered_home.move(W, 1, sq("g1")).accepted
    assert recovered_home.snapshot().castling_rights == home.snapshot().castling_rights
