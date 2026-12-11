from dataclasses import dataclass, replace

from mobachess_core.hero.clownganger.mechanic import CLOWN
from mobachess_core.hero.clownganger.rules import ClowngangerRules
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.state.models import REMOVED, GameEvent, Piece, PieceStatus, Position, Side


def hit_event(actor: int, victim: int, source: Position | None, square: Position) -> GameEvent:
    def cell(position: Position) -> str:
        return chr(97 + position.column) + str(position.row + 1)

    source = source or square
    return GameEvent(
        0,
        "ILLUSION_HIT",
        0,
        actor,
        victim,
        source,
        square,
        effect_type="legacy.illusion_hit",
        effect_attributes=(
            ("source", str(actor)),
            ("target", str(victim)),
            ("from", cell(source)),
            ("to", cell(square)),
        ),
    )


def attack_restriction(context: HeroActionContext, piece: Piece) -> frozenset[str]:
    return frozenset(("ATTACK",)) if piece.hero_id == "ILLUSION" else frozenset()


def hit(
    context: HeroActionContext, victim: Piece, killer_id: int, square: Position
) -> HeroEffect | None:
    if victim.hero_id != "ILLUSION":
        return None
    state = context.mechanics.get(CLOWN)
    after = state.hit(victim.id)
    events: tuple[GameEvent, ...] = ()
    if after != state:
        attacker = context.pieces[killer_id]
        events = (hit_event(killer_id, victim.id, attacker.position, square),)
    return HeroEffect(
        mechanics=context.mechanics.with_state(CLOWN, after), events=events, intercept_capture=True
    )


def move_interceptor(context: HeroActionContext, actor: Piece, to: Position) -> HeroEffect | None:
    victim = next((p for p in context.pieces.values() if p.position == to), None)
    if victim is None or victim.hero_id != "ILLUSION":
        return None
    if actor.blind_turns:
        return HeroEffect("BLINDED_CANNOT_CAPTURE")
    effect = hit(context, victim, actor.id, to)
    assert effect is not None
    return replace(effect, events=(hit_event(actor.id, victim.id, actor.position, to),))


def move_guard(context: HeroActionContext, actor: Piece, to: Position) -> str:
    state = context.mechanics.get(CLOWN)
    if context.blocks(actor, "BOX_MOVE_USED"):
        return "MOVE_ALREADY_USED"
    if (
        not context.blocks(actor, "INDEPENDENT_MOVE_ONLY")
        and state.movement_turn == context.turn_number
        and not state.can_move(actor.id, context.turn_number, True, context.pieces)
    ):
        return "MOVE_ALREADY_USED"
    victim = next((p for p in context.pieces.values() if p.position == to), None)
    if actor.hero_id == "ILLUSION" and victim is not None:
        return "ILLUSION_CANNOT_CAPTURE"
    return "SUCCESS"


@dataclass(frozen=True)
class RecordMovement:
    rules: ClowngangerRules

    def __call__(self, context: HeroActionContext, actor: Piece, to: Position) -> HeroEffect:
        state = context.mechanics.get(CLOWN)
        if (
            actor.boxed_through_turn
            and self.rules.mobile_boxes
            and self.rules.independent_box_moves
        ):
            state = state.block_box(actor.id, context.turn_number)
        else:
            state = state.move(actor.id, context.turn_number)
        return HeroEffect(mechanics=context.mechanics.with_state(CLOWN, state))


def extra_move(context: HeroActionContext, actor: Piece) -> bool:
    if context.blocks(actor, "INDEPENDENT_MOVE_ONLY"):
        return not context.blocks(actor, "BOX_MOVE_USED")
    return context.mechanics.get(CLOWN).can_move(
        actor.id, context.turn_number, True, context.pieces
    )


def lifecycle(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    if phase is LifecyclePhase.BEGIN_TURN:
        return HeroEffect()
    ended = context.turn_number if phase in (LifecyclePhase.CAN_END, LifecyclePhase.END_TURN) else 0
    updates = {}
    for origin in context.mechanics.get(CLOWN).illusions:
        piece, source = context.pieces[origin.id], context.pieces.get(origin.source_id)
        if (
            piece.status not in REMOVED
            and not piece.potted
            and not context.blocks(piece, "TRANSFORMATION")
            and (source is None or source.status in REMOVED or origin.expires_after_turn <= ended)
        ):
            updates[piece.id] = replace(
                piece,
                position=None,
                status=PieceStatus.DISSOLVED,
                blind_turns=0,
                stored_piece_id=None,
                boxed_through_turn=0,
                stunned_through_turn=0,
            )
    for holder in context.pieces.values():
        if holder.stored_piece_id is not None:
            stored = updates.get(holder.stored_piece_id, context.pieces[holder.stored_piece_id])
            if stored.status in REMOVED:
                updates[holder.id] = replace(holder, stored_piece_id=None)
    if phase in (LifecyclePhase.CAN_END, LifecyclePhase.END_TURN):
        for piece in context.pieces.values():
            current = updates.get(piece.id, piece)
            if current.boxed_through_turn and current.boxed_through_turn <= context.turn_number:
                updates[piece.id] = replace(current, boxed_through_turn=0)
    mechanics = None
    state = context.mechanics.get(CLOWN)
    if ended and state.box_moves:
        mechanics = context.mechanics.with_state(CLOWN, replace(state, box_moves=()))
    return HeroEffect(updates=tuple(updates.values()), mechanics=mechanics)
