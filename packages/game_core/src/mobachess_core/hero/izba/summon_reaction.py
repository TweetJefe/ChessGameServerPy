from dataclasses import dataclass, replace

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.hero.izba.rules import IzbaRules
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.mechanic.summoning import SUMMONS, SummonRecord, SummonState
from mobachess_core.state.models import REMOVED, Body, GameEvent, Piece, PieceStatus, Position, Side


def historical(
    kind: str, actor: int, target: int, source: Position, destination: Position
) -> GameEvent:
    def cell(p: Position) -> str:
        return chr(97 + p.column) + str(p.row + 1)

    return GameEvent(
        0,
        kind,
        0,
        actor,
        target,
        source,
        destination,
        effect_type="legacy." + kind.lower(),
        effect_attributes=(
            ("source", str(actor)),
            ("target", str(target)),
            ("from", cell(source)),
            ("to", cell(destination)),
        ),
    )


def spawn(
    context: HeroActionContext,
    source: Piece,
    cells: tuple[Position, ...],
    cause: str,
    rules: IzbaRules,
    origin: Position,
) -> HeroEffect:
    if not cells:
        return HeroEffect("NO_SUMMON_SPACE" if cause == "ULTIMATE" else "SUCCESS")
    if len(context.pieces) >= 100_000:
        return HeroEffect("INVALID_BOARD")
    state = context.mechanics.get(SUMMONS)
    choice = state.choose(len(cells))
    square = cells[choice.index]
    occupant = next((p for p in context.pieces.values() if p.position == square), None)
    updates = []
    events = []

    def dismiss(piece: Piece) -> None:
        if piece.stored_piece_id is not None:
            dismiss(context.pieces[piece.stored_piece_id])
        updates.append(
            replace(
                piece,
                position=None,
                status=PieceStatus.REPLACED,
                stored_piece_id=None,
                blind_turns=0,
                stunned_through_turn=0,
            )
        )

    if occupant is not None:
        dismiss(occupant)
        events.append(historical("REPLACE", source.id, occupant.id, square, square))
    identity = max(context.pieces, default=0) + 1
    baby = Piece(identity, source.side, Body.PAWN, square, "BABA_YAGA")
    deadline = (
        context.turn_number + 2 * rules.lifetime_turns - (source.side is not context.active_side)
    )
    record = SummonRecord(identity, source.id, context.turn_number, deadline, square, cause)
    updates.append(baby)
    events.append(historical("YAGA_BIRTH", source.id, identity, square, square))
    return HeroEffect(
        updates=tuple(updates),
        mechanics=context.mechanics.with_state(
            SUMMONS, SummonState(True, choice.next_state, state.records + (record,))
        ),
        events=tuple(events),
        entries=(identity,),
    )


@dataclass(frozen=True)
class DeathReaction:
    rules: IzbaRules = IzbaRules()

    def __call__(
        self, context: HeroActionContext, victim: Piece, killer_id: int, square: Position
    ) -> HeroEffect:
        if victim.hero_id != "IZBA" or victim.potted or context.blocks(victim, "PASSIVES"):
            return HeroEffect()
        occupied = {p.position for p in context.pieces.values() if p.position is not None}
        cells = tuple(
            Position(r, c)
            for r in range(max(0, square.row - 1), min(7, square.row + 1) + 1)
            for c in range(max(0, square.column - 1), min(7, square.column + 1) + 1)
            if Position(r, c) != square and Position(r, c) not in occupied
        )
        return spawn(context, victim, cells, "DEATH", self.rules, square)


def lifecycle(context: HeroActionContext, side: Side, phase: LifecyclePhase) -> HeroEffect:
    if phase is not LifecyclePhase.END_TURN:
        return HeroEffect()
    state = context.mechanics.get(SUMMONS)
    updates, records, events = [], [], []
    for record in state.records:
        piece = context.pieces[record.id]
        if (
            not record.transformed
            and record.transforms_after_turn <= context.turn_number
            and piece.side is side
            and piece.status not in REMOVED
            and not piece.potted
        ):
            changed = replace(
                piece,
                body=Body.ROOK,
                hero_id="IZBA",
                cooldown=0,
                ultimate_charge=0,
                stored_piece_id=None,
                starting_color=None,
            )
            updates.append(changed)
            record = replace(record, transformed=True)
            assert piece.position is not None
            events.append(
                historical("YAGA_MATURE", piece.id, piece.id, piece.position, piece.position)
            )
        records.append(record)
    return HeroEffect(
        updates=tuple(updates),
        mechanics=context.mechanics.with_state(SUMMONS, replace(state, records=tuple(records))),
        events=tuple(events),
    )


def validate(context: HeroActionContext) -> None:
    state = context.mechanics.get(SUMMONS)
    for record in state.records:
        piece, source = context.pieces.get(record.id), context.pieces.get(record.source_id)
        if (
            piece is None
            or source is None
            or not context.owns_effect(source, "IZBA")
            or source.side is not piece.side
            or piece.hero_id != ("IZBA" if record.transformed else "BABA_YAGA")
        ):
            raise ValueError("Invalid summon lineage")
        if (
            not record.transformed
            and piece.status not in REMOVED
            and not piece.potted
            and record.transforms_after_turn < context.turn_number
        ):
            raise ValueError("Overdue living Baba Yaga")
    from mobachess_core.creation.state import CREATION

    ids = {r.id for r in state.records} | {b.id for b in context.mechanics.get(CREATION).births}
    if any(p.hero_id == "BABA_YAGA" and p.id not in ids for p in context.pieces.values()):
        raise ValueError("Baba Yaga was not summoned")
