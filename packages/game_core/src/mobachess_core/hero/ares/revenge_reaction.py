from dataclasses import dataclass, replace

from mobachess_core.hero.ares.rules import AresRules
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import CaptureEffect, HeroEffect
from mobachess_core.state.models import Body, Piece, PieceStatus, Position


@dataclass(frozen=True)
class RevengeReaction:
    rules: AresRules = AresRules()

    def __call__(
        self, context: HeroActionContext, victim: Piece, killer_id: int, square: Position
    ) -> HeroEffect:
        if (
            victim.potted
            or victim.hero_id != "ARES"
            or victim.ultimate_charge < self.rules.revenge_captures
        ):
            return HeroEffect()
        spent = replace(context.pieces[victim.id], ultimate_charge=0)
        killer = context.pieces.get(killer_id)
        if (
            killer is None
            or killer.potted
            or context.blocks(killer, "CAPTURE")
            or context.magic_immune(killer, victim)
            or killer.status in (PieceStatus.CAPTURED, PieceStatus.DESTROYED, PieceStatus.REPLACED)
        ):
            return HeroEffect(updates=(spent,))
        if killer.body is Body.KING:
            return HeroEffect("KING_IN_CHECK")
        killed = replace(
            killer,
            position=None,
            status=PieceStatus.DESTROYED if killer.side is victim.side else PieceStatus.CAPTURED,
            stored_piece_id=None,
        )
        return HeroEffect(
            updates=(spent, killed),
            captures=(
                CaptureEffect(
                    killer.id, victim.id, killer.position or square, "ARES", "ARES_REVENGE"
                ),
            ),
        )
