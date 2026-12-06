from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.ginseng.ginseng import GinsengHero
from mobachess_core.hero.ginseng.rules import GinsengRules
from mobachess_core.state.models import Body


def definition(rules: GinsengRules = GinsengRules()) -> HeroDefinition:

    return HeroDefinition(
        "GINSENG",
        "Ginseng",
        frozenset((Body.BISHOP,)),
        (
            AbilityDefinition(
                "DISPLACE",
                "DISPLACE",
                "TARGET_AND_DESTINATION",
                allow_potted=True,
                allow_king=False,
                allow_illusion=True,
            ),
            AbilityDefinition("COPY_SPELL", "COPY_SPELL", allow_king=False, allow_illusion=True),
        ),
        GinsengHero(rules),
        borrowable=True,
    )


DEFINITION = definition()
