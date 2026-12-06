"""Профиль Ebisu для регрессий старых Python-партий и Java-эталона."""

from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.ebisu.definition import definition
from mobachess_core.hero.ebisu.rules import EbisuRules
from mobachess_core.hero.registry import HeroRegistry


def legacy_ebisu_registry() -> HeroRegistry:
    return HeroRegistry(
        tuple(
            definition(EbisuRules()) if hero.id == "PUDGE" else hero
            for hero in default_registry().definitions
        )
    )


LEGACY_EBISU = definition(EbisuRules())
