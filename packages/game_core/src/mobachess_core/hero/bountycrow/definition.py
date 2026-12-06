from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.bountycrow.bountycrow import BountyCrowHero
from mobachess_core.hero.bountycrow.rules import BountyCrowRules
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.state.models import Body


def definition(rules: BountyCrowRules = BountyCrowRules()) -> HeroDefinition:

    return HeroDefinition(
        "BOUNTY_CROW",
        "BountyCrow",
        frozenset((Body.PAWN,)),
        (
            AbilityDefinition("BOUNTY", "BOUNTY", "SQUARE", allow_illusion=True),
            AbilityDefinition("STEAL", "STEAL", "NONE"),
        ),
        BountyCrowHero(rules),
    )


DEFINITION = definition()
