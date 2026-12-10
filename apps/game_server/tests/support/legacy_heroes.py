"""Профиль Ebisu для регрессий старых Python-партий и Java-эталона."""

from mobachess_core.hero.bolotnik.definition import definition as bolotnik
from mobachess_core.hero.bolotnik.rules import BolotnikRules
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.ebisu.definition import definition
from mobachess_core.hero.ebisu.rules import EbisuRules
from mobachess_core.hero.faun.definition import definition as faun
from mobachess_core.hero.faun.rules import FaunRules
from mobachess_core.hero.phoenix.definition import definition as phoenix
from mobachess_core.hero.phoenix.rules import PhoenixRules
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.sunwukong.definition import definition as wukong
from mobachess_core.hero.sunwukong.rules import SunWukongRules
from mobachess_core.hero.zeus.definition import definition as zeus
from mobachess_core.hero.zeus.rules import ZeusRules


def legacy_ebisu_registry() -> HeroRegistry:
    return HeroRegistry(
        tuple(
            definition(EbisuRules())
            if hero.id == "PUDGE"
            else bolotnik(
                BolotnikRules(ultimate_captures=2, random_ambush=False, ultimate_radius=3)
            )
            if hero.id == "BOLOTNIK"
            else zeus(ZeusRules(lightning_cooldown=1, permanent_charges=False))
            if hero.id == "ZEUS"
            else wukong(SunWukongRules(ultimate_captures=1))
            if hero.id == "SUN_WUKONG"
            else phoenix(PhoenixRules(ultimate_captures=1, egg_turns=2))
            if hero.id == "PHOENIX"
            else faun(FaunRules(diamond_cast=False))
            if hero.id == "FAUN"
            else hero
            for hero in default_registry().definitions
        )
    )


LEGACY_EBISU = definition(EbisuRules())
