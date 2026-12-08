from mobachess_core.creation.lifecycle_reaction import lifecycle as creation_lifecycle
from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.shiva.lotus_reaction import lifecycle
from mobachess_core.hero.shiva.mechanic import reveal_piece, reveals, validate
from mobachess_core.hero.shiva.rules import ShivaRules
from mobachess_core.hero.shiva.shiva import ShivaHero
from mobachess_core.state.models import Body


def definition(rules: ShivaRules = ShivaRules()) -> HeroDefinition:
    return HeroDefinition(
        "SHIVA",
        "Shiva",
        frozenset((Body.ROOK,)),
        (
            AbilityDefinition(
                "shiva.lotus",
                "Развеивание" if rules.dispel else "LOTUS",
                event_target=rules.dispel,
                allow_potted=rules.dispel,
                allow_illusion=rules.dispel,
            ),
            AbilityDefinition("shiva.rebirth", "REBIRTH", "NONE", event_target=False),
        ),
        ShivaHero(rules),
        lifecycle_hooks=(creation_lifecycle, lifecycle),
        context_validators=(validate,),
        reveal_hooks=(reveal_piece,),
        concealment_reveal_hooks=(reveals,),
    )


DEFINITION = definition()
