from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.chronomlin.chronomlin import ChronomlinHero
from mobachess_core.hero.chronomlin.rules import ChronomlinRules
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.state.models import Body


def definition(rules: ChronomlinRules = ChronomlinRules()) -> HeroDefinition:

    return HeroDefinition(
        "CHRONOMLIN",
        "Chronomlin",
        frozenset((Body.PAWN,)),
        (
            AbilityDefinition("GRAPPLE", "Притянуться", allow_potted=True, allow_illusion=True),
            AbilityDefinition("EVOLVE", "Улучшиться", "NONE", False),
        ),
        ChronomlinHero(rules),
    )


DEFINITION = definition()
