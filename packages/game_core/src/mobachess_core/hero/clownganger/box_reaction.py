"""Movement policy of the protective box, including archived rule profiles."""

from dataclasses import dataclass

from mobachess_core.hero.clownganger.mechanic import CLOWN
from mobachess_core.hero.clownganger.rules import ClowngangerRules
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.state.models import Piece


@dataclass(frozen=True)
class BoxRestrictions:
    rules: ClowngangerRules

    def __call__(self, context: HeroActionContext, piece: Piece) -> frozenset[str]:
        if not piece.boxed_through_turn:
            return frozenset()
        if not self.rules.mobile_boxes:
            return frozenset({"BOX_IMMOBILE"})
        if self.rules.independent_box_moves:
            if dict(context.mechanics.get(CLOWN).box_moves).get(piece.id) == context.turn_number:
                return frozenset({"INDEPENDENT_MOVE_ONLY", "BOX_MOVE_USED"})
            return frozenset({"INDEPENDENT_MOVE_ONLY"})
        return frozenset()
