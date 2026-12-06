"""Release a swallowed ally and prepare its counter capture."""

from dataclasses import replace

from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import CaptureEffect, HeroEffect
from mobachess_core.state.models import Body, Piece, PieceStatus, Position


def release(
    context: HeroActionContext, victim: Piece, killer_id: int, square: Position
) -> HeroEffect:
    pieces = context.pieces
    if victim.stored_piece_id is None:
        return HeroEffect()
    ally = pieces.get(victim.stored_piece_id)
    if ally is None or ally.status is not PieceStatus.SWALLOWED:
        return HeroEffect("INVALID_BOARD")
    killer = pieces.get(killer_id)
    returned = replace(ally, position=square, status=PieceStatus.BOARD)
    if killer is None or killer.status in (
        PieceStatus.CAPTURED,
        PieceStatus.DESTROYED,
        PieceStatus.REPLACED,
    ):
        return HeroEffect(updates=(returned,))
    if killer.body is Body.KING:
        return HeroEffect("KING_IN_CHECK")
    status = PieceStatus.DESTROYED if killer.side is victim.side else PieceStatus.CAPTURED
    return HeroEffect(
        updates=(returned, replace(killer, position=None, status=status, stored_piece_id=None)),
        capture_cause="PUDGE",
        captures=(CaptureEffect(killer.id, returned.id, killer.position or square, "PUDGE"),),
    )
