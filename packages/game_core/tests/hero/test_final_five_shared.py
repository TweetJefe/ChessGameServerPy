from dataclasses import replace

from mobachess_core.core.action_engine import ActionEngine, Context
from mobachess_core.core.game import Game
from mobachess_core.creation.state import CREATION
from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.shiva.definition import definition as shiva_definition
from mobachess_core.hero.shiva.mechanic import SHIVA, ShivaState, reveals
from mobachess_core.hero.shiva.rules import ShivaRules
from mobachess_core.hero.strix.definition import definition as strix_definition
from mobachess_core.hero.strix.rules import StrixRules
from mobachess_core.history.positions import POSITION_HISTORY, PositionFrame, PositionHistory
from mobachess_core.mechanic.spells import SPELLS, BorrowedAbility, SpellState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side
from mobachess_core.turn.state import TURN_FLOW

W, B = Side.WHITE, Side.BLACK


def sq(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - 97)


def p(identity: int, side: Side, body: Body, square: str, hero: str | None = None) -> Piece:
    return Piece(identity, side, body, sq(square), hero)


def board(*pieces: Piece, mechanics: MechanicStates = MechanicStates(), turn: int = 1) -> Context:
    return Context(
        (p(1, W, Body.KING, "a1"), p(2, B, Body.KING, "h8"), *pieces),
        frozenset(),
        None,
        mechanics,
        turn,
    )


def test_displacement_preserves_target_identity_resources_and_rejects_atomically() -> None:
    actor = p(3, W, Body.BISHOP, "d4", "GINSENG")
    target = replace(p(4, B, Body.ROOK, "e4"), cooldown=2, ultimate_charge=1, blind_turns=2)
    context = board(actor, target)
    engine = ActionEngine(default_registry())
    invalid = engine.ability(context, W, AbilityRequest(3, "DISPLACE", sq("e4"), sq("h4")))
    assert invalid.context is None and context.pieces[-1] == target
    result = engine.ability(context, W, AbilityRequest(3, "DISPLACE", sq("e4"), sq("e5")))
    assert result.context is not None
    actual = {v.id: v for v in result.context.pieces}
    assert actual[4] == replace(target, position=sq("e5"))
    assert actual[3].cooldown == 4


def test_copy_remembers_latest_success_and_requires_next_own_turn() -> None:
    actor = replace(p(3, W, Body.BISHOP, "d4", "GINSENG"), ultimate_charge=2)
    source = p(4, B, Body.BISHOP, "e4", "ARES")
    spells = SpellState(((4, "SPEAR"),))
    context = board(actor, source, mechanics=MechanicStates().with_state(SPELLS, spells))
    engine = ActionEngine(default_registry())
    copied = engine.ability(context, W, AbilityRequest(3, "COPY_SPELL", sq("e4")))
    assert copied.context is not None
    stored = dict(copied.context.mechanics.get(SPELLS).borrowed)[3]
    assert stored == BorrowedAbility("SPEAR", 4, 1)
    assert copied.events[0].copied_ability_id == "SPEAR"
    assert engine.availability(copied.context, W, 3, "SPEAR", True) == "BORROWED_NOT_READY"
    ready = replace(copied.context, turn_number=3)
    assert engine.availability(ready, W, 3, "SPEAR", True) == "SUCCESS"


def test_borrowed_cast_consumes_copy_without_native_resources_or_identity() -> None:
    actor = replace(p(3, W, Body.BISHOP, "d4", "GINSENG"), cooldown=2, ultimate_charge=1)
    spells = SpellState(borrowed=((3, BorrowedAbility("HOOK", 4, 1)),))
    context = board(
        actor,
        p(4, B, Body.ROOK, "d6", "PUDGE"),
        mechanics=MechanicStates().with_state(SPELLS, spells),
        turn=3,
    )
    result = ActionEngine(default_registry()).ability(
        context, W, AbilityRequest(3, "HOOK", sq("d6"), borrowed=True)
    )
    assert result.context is not None
    actual = {v.id: v for v in result.context.pieces}
    assert actual[3] == actor
    assert actual[4].position == sq("d5")
    assert not result.context.mechanics.get(SPELLS).borrowed
    assert result.events[0].borrowed


def test_position_history_uses_two_completed_turns_of_target_side() -> None:
    target = p(4, B, Body.KNIGHT, "e5")
    frames = PositionHistory(
        (
            PositionFrame(1, W, ((4, sq("a2")),)),
            PositionFrame(2, B, ((4, sq("e7")),)),
            PositionFrame(3, W, ((4, sq("b2")),)),
            PositionFrame(4, B, ((4, sq("f6")),)),
        )
    )
    assert frames.two_completed_turns_ago(target, 5) == sq("e7")
    result = ActionEngine(default_registry()).ability(
        board(
            p(3, W, Body.PAWN, "d4", "STRIX"),
            target,
            mechanics=MechanicStates().with_state(POSITION_HISTORY, frames),
            turn=5,
        ),
        W,
        AbilityRequest(3, "strix.rewind", sq("e5")),
    )
    assert result.context is not None
    assert next(v for v in result.context.pieces if v.id == 4).position == sq("e7")
    assert result.events[1].effect_type == "strix.rewound"


def test_time_skip_gives_full_turn_and_records_intervening_begin_frame() -> None:
    actor = replace(p(3, W, Body.PAWN, "c2", "STRIX"), ultimate_charge=2)
    game = Game.from_pieces(
        board(actor, p(4, B, Body.PAWN, "d3"), p(5, B, Body.KNIGHT, "g8")).pieces, clock=lambda: 0
    )
    before = game.snapshot()
    assert game.cast(W, 3, "strix.timeSkip").code == "ULTIMATE_NOT_READY"
    assert game.snapshot() == before
    assert game.move(W, 3, sq("d3")).accepted
    assert next(piece for piece in game.snapshot().pieces if piece.id == 3).ultimate_charge == 3
    assert game.cast(W, 3, "strix.timeSkip").accepted
    assert next(piece for piece in game.snapshot().pieces if piece.id == 3).ultimate_charge == 0
    assert game.end_turn(W).accepted
    snap = game.snapshot()
    assert snap.active is W and snap.turn_number == 3
    assert not snap.move_used and not snap.ability_used
    assert snap.mechanics.get(TURN_FLOW).pending is None
    assert [f.turn for f in snap.mechanics.get(POSITION_HISTORY).frames] == [1, 2, 3]
    assert sum(e.effect_type == "turnFlow.skipped" for e in snap.events) == 1


def test_saved_two_capture_strix_can_skip_and_replay_with_original_price() -> None:
    registry = HeroRegistry(
        tuple(
            strix_definition(StrixRules(ultimate_captures=2)) if d.id == "STRIX" else d
            for d in default_registry().definitions
        )
    )
    actor = replace(p(3, W, Body.PAWN, "c2", "STRIX"), ultimate_charge=2)
    original = Game.from_pieces(board(actor).pieces, clock=lambda: 0, registry=registry)
    restored = Game.restore_state(
        decode_value(encode_value(original.export_state())), clock=lambda: 0
    )
    recorder = ReplayRecorder.begin(restored)
    assert recorder.record(
        restored, ReplayCommand("CAST", W, 3, ability_id="strix.timeSkip")
    ).accepted
    assert next(piece for piece in restored.snapshot().pieces if piece.id == 3).ultimate_charge == 0
    assert replay(recorder.export_state()).export_state() == restored.export_state()


def lotus_registry():
    return HeroRegistry(
        tuple(
            shiva_definition(ShivaRules(lotus_cooldown=3, dispel=False)) if d.id == "SHIVA" else d
            for d in default_registry().definitions
        )
    )


def test_lotus_is_created_with_origin_reveals_only_real_concealment_and_expires() -> None:
    game = Game.from_pieces(
        board(p(3, W, Body.ROOK, "d4", "SHIVA")).pieces, clock=lambda: 0, registry=lotus_registry()
    )
    assert game.cast(W, 3, "shiva.lotus", sq("e4")).accepted
    snap = game.snapshot()
    ward = next(v for v in snap.pieces if v.body is Body.WARD)
    assert ward.hero_id is None and ward.id == 4
    assert snap.mechanics.get(CREATION).births[0].id == ward.id
    registry = default_registry()
    context = registry.context({v.id: v for v in snap.pieces}, 1, snap.mechanics, W)
    assert reveals(context, W, sq("f5"), "INVISIBILITY")
    assert reveals(context, W, sq("f5"), "MINE")
    assert not reveals(context, W, sq("f5"), "ILLUSION")
    from mobachess_core.hero.lifecycle import LifecyclePhase
    from mobachess_core.hero.shiva.lotus_reaction import lifecycle

    expired = lifecycle(replace(context, turn_number=5), W, LifecyclePhase.END_TURN)
    assert not expired.mechanics.get(SHIVA).lotuses if expired.mechanics else False
    assert expired.updates[0].status is PieceStatus.REPLACED


def test_rebirth_random_orientation_creates_new_lives_preserving_corpses() -> None:
    actor = replace(p(3, W, Body.ROOK, "d4", "SHIVA"), ultimate_charge=2)
    dead_white = replace(
        p(4, W, Body.BISHOP, "b1", "GINSENG"),
        position=None,
        status=PieceStatus.CAPTURED,
        starting_color=1,
    )
    dead_black = replace(p(5, B, Body.ROOK, "b8"), position=None, status=PieceStatus.DESTROYED)
    context = board(
        actor,
        dead_white,
        dead_black,
        mechanics=MechanicStates().with_state(SHIVA, ShivaState(2, 2)),
    )
    result = ActionEngine(default_registry()).ability(
        context, W, AbilityRequest(3, "shiva.rebirth", None)
    )
    assert result.context is not None
    state = result.context.mechanics.get(CREATION)
    assert len(state.births) == 2
    assert state.used_corpses == frozenset((4, 5))
    actual = {v.id: v for v in result.context.pieces}
    assert actual[4] == dead_white and actual[5] == dead_black
    assert state.births[0].id == 6 and state.births[1].id == 7
    assert actual[6].starting_color == 1
    assert actual[6].hero_id == "GINSENG" and actual[7].hero_id is None
    assert actual[6].position.row < 4 and actual[7].position.row >= 4
    repeated = ActionEngine(default_registry()).ability(
        replace(
            result.context,
            pieces=tuple(
                replace(v, ultimate_charge=2) if v.id == 3 else v for v in result.context.pieces
            ),
        ),
        W,
        AbilityRequest(3, "shiva.rebirth", None),
    )
    assert repeated.context is None and repeated.code == "INVALID_ABILITY_TARGET"


def test_composite_move_checks_king_safety_after_both_parts() -> None:
    actor = replace(p(3, W, Body.KNIGHT, "b1", "CLOWNGANGER"), ultimate_charge=1)
    context = board(actor, p(4, B, Body.ROOK, "a8"))
    result = ActionEngine(default_registry()).ability(
        context, W, AbilityRequest(3, "ILLUSION", sq("c3"), sq("a3"))
    )
    assert result.context is not None and result.finishes_turn
    assert next(piece for piece in result.context.pieces if piece.id == 3).position == sq("a3")
    assert [event.kind for event in result.events] == ["ABILITY_USED", "MOVE", "MECHANIC_EFFECT"]


def test_knight_leaps_over_vine_passage_but_mud_still_blocks_its_leg() -> None:
    from mobachess_core.rules import chess as rules

    knight = p(3, B, Body.KNIGHT, "e5")
    context = board(knight)
    obstacle = frozenset((sq("f5"),))
    vine = rules.preview(
        context.board, frozenset(), None, B, knight, sq("g4"), None, passage=obstacle
    )
    mud = rules.preview(
        context.board, frozenset(), None, B, knight, sq("g4"), None, obstacles=obstacle
    )
    assert vine.code == "SUCCESS" and mud.code == "MUD_BLOCKED"


def test_illusion_remains_a_blocker_without_attacking_the_enemy_king() -> None:
    from mobachess_core.rules import chess as rules

    pieces = board(p(3, B, Body.ROOK, "a8", "ILLUSION")).pieces
    context = default_registry().context(
        {piece.id: piece for piece in pieces}, 1, MechanicStates(), W
    )
    assert context.attack_disabled == frozenset((3,))
    assert not rules.in_check(
        {piece.position: piece for piece in pieces if piece.position is not None},
        W,
        disabled=context.attack_disabled,
    )


def test_boxed_enemy_cannot_be_captured_by_an_ordinary_pawn_move() -> None:
    attacker = p(3, W, Body.PAWN, "c3")
    boxed = replace(p(4, B, Body.KNIGHT, "d4", "CLOWNGANGER"), boxed_through_turn=5)
    context = board(attacker, boxed)
    result = ActionEngine(default_registry()).move(context, W, 3, sq("d4"))
    assert result.context is None and result.code == "BOXED"
    assert context.pieces[-1] == boxed


def test_lotus_reveal_is_respected_by_visible_ability_queries() -> None:
    from mobachess_core.hero.faun.mechanic import FAUN, FaunState, Invisibility

    units = board(
        p(3, W, Body.BISHOP, "c2", "LUMESHARD"),
        p(4, B, Body.KNIGHT, "f2", "FAUN"),
        p(5, W, Body.ROOK, "e4", "SHIVA"),
    ).pieces
    mechanics = MechanicStates().with_state(FAUN, FaunState(invisible=((4, Invisibility(1, 10)),)))
    game = Game.from_pieces(units, clock=lambda: 0, mechanics=mechanics, registry=lotus_registry())
    assert sq("f2") not in game.visible_ability_targets(W, 3, "LASER")
    assert game.cast(W, 5, "shiva.lotus", sq("f4")).accepted
    assert game.move(W, 1, sq("a2")).accepted and game.end_turn(W).accepted
    assert game.move(B, 2, sq("h7")).accepted and game.end_turn(B).accepted
    assert sq("f2") in game.visible_ability_targets(W, 3, "LASER")
