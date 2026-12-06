from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.lumeshard.lumeshard import LumeshardHero
from mobachess_core.hero.lumeshard.rules import LumeshardRules
from mobachess_core.state.models import Body


def definition(rules: LumeshardRules = LumeshardRules()) -> HeroDefinition:

    return HeroDefinition(
        "LUMESHARD",
        "Lumeshard",
        frozenset((Body.BISHOP,)),
        (
            AbilityDefinition("LASER", "LASER", "SQUARE", allow_illusion=True),
            AbilityDefinition(
                "TELEPORT", "TELEPORT", "SQUARE", event_target=False, allow_illusion=True
            ),
        ),
        LumeshardHero(rules),
    )


DEFINITION = definition()
