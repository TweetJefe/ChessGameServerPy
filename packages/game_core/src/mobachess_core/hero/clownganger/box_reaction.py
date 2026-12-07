"""Movement policy of the protective box, including archived rule profiles."""

from dataclasses import dataclass

from mobachess_core.hero.clownganger.rules import ClowngangerRules
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.state.models import Piece


@dataclass(frozen=True)
class BoxRestrictions:
    rules: ClowngangerRules

    def __call__(self, context: HeroActionContext, piece: Piece) -> frozenset[str]:
        return (
            frozenset({"BOX_IMMOBILE"})
            if piece.boxed_through_turn and not self.rules.mobile_boxes
            else frozenset()
        )
