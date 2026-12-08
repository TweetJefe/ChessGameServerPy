"""Профиль Ebisu для регрессий старых Python-партий и Java-эталона."""

from mobachess_core.hero.bolotnik.definition import definition as bolotnik
from mobachess_core.hero.bolotnik.rules import BolotnikRules
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.ebisu.definition import definition
from mobachess_core.hero.ebisu.rules import EbisuRules
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.zeus.definition import definition as zeus
from mobachess_core.hero.zeus.rules import ZeusRules


def legacy_ebisu_registry() -> HeroRegistry:
    return HeroRegistry(
        tuple(
            definition(EbisuRules())
            if hero.id == "PUDGE"
            else bolotnik(BolotnikRules(ultimate_captures=2, random_ambush=False))
            if hero.id == "BOLOTNIK"
            else zeus(ZeusRules(lightning_cooldown=1, permanent_charges=False))
            if hero.id == "ZEUS"
            else hero
            for hero in default_registry().definitions
        )
    )


LEGACY_EBISU = definition(EbisuRules())
