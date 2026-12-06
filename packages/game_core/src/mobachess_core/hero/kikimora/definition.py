from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.kikimora.kikimora import KikimoraHero
from mobachess_core.hero.kikimora.rules import KikimoraRules
from mobachess_core.state.models import Body


def definition(rules: KikimoraRules = KikimoraRules()) -> HeroDefinition:

    return HeroDefinition(
        "KIKIMORA",
        "Kikimora",
        frozenset((Body.BISHOP,)),
        (
            AbilityDefinition("YARN", "Связать пряжей", allow_illusion=True),
            AbilityDefinition("CLAY_POT", "Глиняный горшок", allow_illusion=True),
        ),
        KikimoraHero(rules),
    )


DEFINITION = definition()
