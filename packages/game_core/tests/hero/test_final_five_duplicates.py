from dataclasses import replace

from mobachess_core.core.action_engine import ActionEngine, Context
from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.clownganger.definition import DEFINITION as CLOWN_DEFINITION
from mobachess_core.hero.clownganger.illusion_reaction import lifecycle as clown_lifecycle
from mobachess_core.hero.clownganger.mechanic import CLOWN, ClownState, Illusion
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.hero.sunwukong.definition import DEFINITION as WUKONG_DEFINITION
from mobachess_core.hero.sunwukong.form_reaction import lifecycle as wukong_lifecycle
from mobachess_core.hero.sunwukong.mechanic import WUKONG, Form, WukongState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, SummonState
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side
from support.legacy_heroes import legacy_ebisu_registry

W, B = Side.WHITE, Side.BLACK


def sq(name: str) -> Position:
    return Position(int(name[1]) - 1, ord(name[0]) - 97)


def piece(identity: int, side: Side, body: Body, name: str, hero: str | None = None) -> Piece:
    return Piece(identity, side, body, sq(name), hero)


def board(*pieces: Piece, mechanics: MechanicStates = MechanicStates(), turn: int = 1) -> Context:
    return Context(
        (piece(1, W, Body.KING, "a1"), piece(2, B, Body.KING, "h8"), *pieces),
        frozenset(),
        None,
        mechanics,
        turn,
    )


def test_wukong_preview_is_repeatable_and_synchronizes_only_own_living_group() -> None:
    actor = piece(3, W, Body.PAWN, "d4", "SUN_WUKONG")
    own = replace(piece(4, W, Body.QUEEN, "d5", "SUN_WUKONG"), cooldown=2)
    enemy = piece(5, B, Body.PAWN, "f5", "SUN_WUKONG")
    dead = replace(
        piece(6, W, Body.PAWN, "b4", "SUN_WUKONG"), position=None, status=PieceStatus.CAPTURED
    )
    context = HeroActionContext({p.id: p for p in (actor, own, enemy, dead)})
    request = AbilityRequest(3, "sunwukong.shapeshift", None)
    hero = WUKONG_DEFINITION.behavior
    first = hero.preview(context, request)
    assert first == hero.preview(context, request)
    assert context.mechanics.get(WUKONG) == WukongState()
    updates = {p.id: p for p in first.updates}
    assert updates[3].body in (Body.KNIGHT, Body.BISHOP, Body.ROOK)
    assert updates[3].cooldown == updates[4].cooldown == 4
    assert 5 not in updates and 6 not in updates
    assert first.mechanics is not None
    assert dict(first.mechanics.get(WUKONG).forms)[3].original is Body.PAWN


def test_wukong_clone_preserves_identity_and_uses_group_cooldown() -> None:
    actor = replace(piece(3, W, Body.PAWN, "d4", "SUN_WUKONG"), ultimate_charge=2)
    native = replace(piece(4, W, Body.ROOK, "d5", "SUN_WUKONG"), cooldown=3)
    target = replace(piece(5, W, Body.PAWN, "a2"), blind_turns=2, stunned_through_turn=5)
    result = ActionEngine(default_registry()).ability(
        board(actor, native, target), W, AbilityRequest(3, "sunwukong.clone", sq("a2"))
    )
    assert result.code == "SUCCESS" and result.context is not None
    clone = next(p for p in result.context.pieces if p.id == 5)
    assert clone.hero_id == "SUN_WUKONG" and clone.body is Body.PAWN
    assert clone.cooldown == 3 and clone.blind_turns == 2 and clone.stunned_through_turn == 5
    assert dict(result.context.mechanics.get(WUKONG).clones)[5].source == 3


def test_temporary_form_reverts_live_classic_but_preserves_transformed_or_dead_body() -> None:
    pieces = (
        piece(3, W, Body.ROOK, "d4", "SUN_WUKONG"),
        piece(4, W, Body.EGG, "d5", "PHOENIX"),
        replace(
            piece(5, W, Body.ROOK, "d6", "SUN_WUKONG"), position=None, status=PieceStatus.CAPTURED
        ),
    )
    forms = tuple((p.id, Form(Body.PAWN, Body.ROOK, 3)) for p in pieces)
    context = HeroActionContext(
        {p.id: p for p in pieces}, 3, MechanicStates().with_state(WUKONG, WukongState(forms=forms))
    )
    effect = wukong_lifecycle(context, B, LifecyclePhase.END_TURN)
    assert [p.body for p in effect.updates] == [Body.PAWN, Body.EGG, Body.ROOK]
    assert len(effect.events) == 3 and effect.mechanics is not None
    assert not effect.mechanics.get(WUKONG).forms


def test_clown_random_illusion_is_pure_and_has_fresh_identity() -> None:
    actor = replace(piece(3, W, Body.KNIGHT, "d4", "CLOWNGANGER"), ultimate_charge=1, blind_turns=2)
    context = HeroActionContext({3: actor})
    request = AbilityRequest(3, "ILLUSION", sq("d5"))
    effect = CLOWN_DEFINITION.behavior.preview(context, request)
    assert effect == CLOWN_DEFINITION.behavior.preview(context, request)
    assert effect.mechanics is not None and context.mechanics.get(SUMMONS) == SummonState()
    origin = effect.mechanics.get(CLOWN).illusions[0]
    illusion = next(p for p in effect.updates if p.hero_id == "ILLUSION")
    assert illusion.id == 4 and illusion.blind_turns == 2
    assert origin.expires_after_turn == 5 and origin.source_id == 3
    assert illusion.position == origin.born_at
    assert effect.ability_event_target == (4, origin.born_at)


def illusion_board(turn: int = 1) -> Context:
    source = piece(3, W, Body.KNIGHT, "d4", "CLOWNGANGER")
    fake = piece(4, W, Body.KNIGHT, "e4", "ILLUSION")
    enemy = piece(5, B, Body.ROOK, "e8")
    state = ClownState((Illusion(4, 3, sq("e4"), 1, 5),))
    return board(
        source, fake, enemy, mechanics=MechanicStates().with_state(CLOWN, state), turn=turn
    )


def test_fake_capture_keeps_both_positions_no_reward_and_extends_once() -> None:
    before = illusion_board()
    engine = ActionEngine(default_registry())
    first = engine.move(before, B, 5, sq("e4"))
    assert first.code == "SUCCESS" and first.context is not None
    assert first.context.pieces == before.pieces
    origin = first.context.mechanics.get(CLOWN).illusions[0]
    assert origin.extended and origin.expires_after_turn == 7
    assert [e.kind for e in first.events] == ["MOVE", "ILLUSION_HIT"]
    second = engine.move(replace(first.context, turn_number=3), B, 5, sq("e4"))
    assert second.context is not None
    assert second.context.mechanics.get(CLOWN).illusions[0].expires_after_turn == 7
    assert [e.kind for e in second.events] == ["MOVE", "ILLUSION_HIT"]


def test_clown_group_allows_each_member_once_in_either_order() -> None:
    state = illusion_board().mechanics.get(CLOWN)
    pieces = {p.id: p for p in illusion_board().pieces}
    first = state.move(3, 1)
    assert first.can_move(4, 1, True, pieces)
    assert not first.can_move(3, 1, True, pieces)
    assert state.move(4, 1).can_move(3, 1, True, pieces)
    assert not first.move(4, 1).can_move(3, 1, True, pieces)


def test_illusion_expiry_waits_for_pot_and_source_death_dissolves() -> None:
    original = illusion_board()
    pieces = {p.id: p for p in original.pieces}
    pieces[3] = replace(pieces[3], position=None, status=PieceStatus.CAPTURED)
    pieces[4] = replace(pieces[4], potted=True)
    context = HeroActionContext(pieces, 5, original.mechanics)
    assert not clown_lifecycle(context, W, LifecyclePhase.SETTLED).updates
    pieces[4] = replace(pieces[4], potted=False)
    effect = clown_lifecycle(replace(context, pieces=pieces), W, LifecyclePhase.SETTLED)
    assert effect.updates[0].status is PieceStatus.DISSOLVED
    assert effect.updates[0].position is None


def test_clown_composite_move_rolls_back_if_followup_rejected() -> None:
    source = replace(piece(3, W, Body.KNIGHT, "d4", "CLOWNGANGER"), ultimate_charge=1)
    context = board(source)
    registry = default_registry()
    engine = ActionEngine(registry)
    rejected = engine.ability(context, W, AbilityRequest(3, "ILLUSION", sq("f5"), sq("d5")))
    assert rejected.code != "SUCCESS" and rejected.context is None
    assert context.mechanics.get(CLOWN) == ClownState()
    success = engine.ability(context, W, AbilityRequest(3, "ILLUSION", sq("f5"), sq("f3")))
    assert success.code == "SUCCESS" and success.context is not None
    positions = {p.id: p.position for p in success.context.pieces}
    assert positions[3] == sq("f3") and positions[4] == sq("f5")
    assert [e.kind for e in success.events] == ["ABILITY_USED", "MOVE", "MECHANIC_EFFECT"]


def test_illusion_cannot_capture() -> None:
    context = illusion_board()
    enemy = piece(6, B, Body.PAWN, "f6")
    result = ActionEngine(default_registry()).move(
        replace(context, pieces=context.pieces + (enemy,)), W, 4, sq("f6")
    )
    assert result.code == "ILLUSION_CANNOT_CAPTURE"


def test_borrowed_wukong_shift_does_not_change_native_group_cooldown() -> None:
    borrower = piece(3, W, Body.KNIGHT, "d4", "GINSENG")
    native = piece(4, W, Body.PAWN, "e4", "SUN_WUKONG")
    context = HeroActionContext({3: borrower, 4: native})
    behavior = WUKONG_DEFINITION.behavior
    effect = behavior.preview_available(context, AbilityRequest(3, "sunwukong.shapeshift", None))
    assert [p.id for p in effect.updates] == [3]


def test_illusion_mud_contact_preserves_trap_and_owner() -> None:
    from mobachess_core.hero.bolotnik.terrain import TERRAIN, MudCell, TerrainState
    from mobachess_core.hero.bolotnik.terrain_reaction import entry

    original = illusion_board()
    pieces = {p.id: p for p in original.pieces}
    pieces[5] = piece(5, B, Body.BISHOP, "e8", "BOLOTNIK")
    mechanics = original.mechanics.with_state(
        TERRAIN, TerrainState(((sq("f6"), MudCell(5, "MUD", 5)),))
    )
    registry = default_registry()
    before = registry.context(pieces, 1, mechanics, W)
    pieces[4] = replace(pieces[4], position=sq("f6"))
    after = registry.context(pieces, 1, mechanics, W)
    effect = entry(before, after, ())
    assert effect.captures == () and effect.updates == () and effect.mechanics is not None
    assert effect.mechanics.get(TERRAIN) == mechanics.get(TERRAIN)
    assert effect.mechanics.get(CLOWN).illusions[0].extended
    assert [e.kind for e in effect.events] == ["ILLUSION_HIT"]


def test_illusion_mine_contact_consumes_mine_without_death_or_gold() -> None:
    from mobachess_core.hero.moleminer.mine_reaction import entry
    from mobachess_core.hero.moleminer.mines import MINES, MineCell, MineState

    original = illusion_board()
    pieces = {p.id: p for p in original.pieces}
    pieces[5] = piece(5, B, Body.PAWN, "e7", "MOLEMINER")
    mechanics = original.mechanics.with_state(MINES, MineState(((sq("f6"), MineCell(5, 1)),)))
    registry = default_registry()
    before = registry.context(pieces, 1, mechanics, W)
    pieces[4] = replace(pieces[4], position=sq("f6"))
    after = registry.context(pieces, 1, mechanics, W)
    effect = entry(before, after, ())
    assert effect.captures == () and effect.mechanics is not None
    assert effect.mechanics.get(MINES).cells == ()
    assert len(effect.mechanics.get(MINES).triggers) == 1
    assert effect.mechanics.get(CLOWN).illusions[0].extended
    assert [e.kind for e in effect.events] == ["MINE_TRIGGER", "ILLUSION_HIT"]


def test_lightning_discharge_on_fake_continues_to_real_capture() -> None:
    from mobachess_core.hero.zeus.lightning import LIGHTNING, LightningCharge, LightningState

    original = illusion_board()
    pieces = {p.id: p for p in original.pieces}
    pieces[5] = piece(5, B, Body.ROOK, "e6", "ZEUS")
    pieces[6] = piece(6, W, Body.PAWN, "f5")
    mechanics = original.mechanics.with_state(
        LIGHTNING, LightningState((LightningCharge(5, 4, 2, 5), LightningCharge(5, 6, 2, 5)))
    )
    context = replace(original, pieces=tuple(pieces.values()), mechanics=mechanics)
    result = ActionEngine(legacy_ebisu_registry()).ability(
        context, B, AbilityRequest(5, "CHAIN_LIGHTNING", sq("e4"))
    )
    assert result.code == "SUCCESS" and result.context is not None
    changed = {p.id: p for p in result.context.pieces}
    assert changed[4].status is PieceStatus.BOARD
    assert changed[6].status is PieceStatus.CAPTURED
    assert [p.kind for p in result.context.mechanics.get(LIGHTNING).pulses] == [
        "HIT",
        "DISCHARGE",
        "HIT",
        "RESET",
    ]
    assert result.context.mechanics.get(CLOWN).illusions[0].extended


def test_blast_extends_illusion_without_capture() -> None:
    from mobachess_core.hero.moleminer.mine_reaction import blast

    original = illusion_board()
    registry = default_registry()
    context = registry.context({p.id: p for p in original.pieces}, 1, original.mechanics, B)
    effect = blast(context, 5, sq("e4"))
    assert effect.captures == () and effect.mechanics is not None
    assert effect.mechanics.get(CLOWN).illusions[0].extended
    assert [e.kind for e in effect.events] == ["BLAST_AREA", "ILLUSION_HIT"]
