"""Stateless hero behavior protocol."""

from typing import Protocol

from mobachess_core.hero.ability import AbilityRequest
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.effect import HeroEffect
from mobachess_core.state.models import Piece


class Hero(Protocol):
    def availability(self, actor: Piece, ability_id: str) -> str: ...
    def preview(self, context: HeroActionContext, request: AbilityRequest) -> HeroEffect: ...
    def after_capture(self, actor: Piece) -> Piece: ...
