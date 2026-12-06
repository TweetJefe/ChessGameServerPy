from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.ares.ares import AresHero
from mobachess_core.hero.ares.revenge_reaction import RevengeReaction
from mobachess_core.hero.ares.rules import AresRules
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.state.models import Body


def definition(rules: AresRules = AresRules()) -> HeroDefinition:

    return HeroDefinition(
        "ARES",
        "Ares",
        frozenset((Body.BISHOP,)),
        (
            AbilityDefinition(
                "SPEAR",
                "SPEAR",
                "SQUARE",
                event_target=False,
                allow_potted=True,
                allow_invisible=True,
                allow_illusion=True,
                allow_boxed=True,
            ),
        ),
        AresHero(rules),
        (RevengeReaction(rules),),
    )


DEFINITION = definition()
