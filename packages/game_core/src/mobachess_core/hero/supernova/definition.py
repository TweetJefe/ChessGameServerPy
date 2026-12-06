from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.supernova.rules import SupernovaRules
from mobachess_core.hero.supernova.supernova import SupernovaHero


def definition(rules: SupernovaRules = SupernovaRules()) -> HeroDefinition:

    return HeroDefinition(
        "SUPERNOVA",
        "Supernova",
        frozenset(),
        (
            AbilityDefinition(
                "supernova.pull",
                "supernova.pull",
                event_target=False,
                allow_potted=True,
                allow_invisible=True,
                allow_illusion=True,
                allow_boxed=True,
            ),
            AbilityDefinition(
                "supernova.shuffle",
                "supernova.shuffle",
                event_target=False,
                allow_potted=True,
                allow_invisible=True,
                allow_illusion=True,
                allow_boxed=True,
            ),
        ),
        SupernovaHero(rules),
    )


DEFINITION = definition()
