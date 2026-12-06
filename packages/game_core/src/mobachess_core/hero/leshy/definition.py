from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.leshy.expiry_reaction import lifecycle
from mobachess_core.hero.leshy.leshy import LeshyHero
from mobachess_core.hero.leshy.mechanic import passage, restrictions, validate
from mobachess_core.hero.leshy.rules import LeshyRules
from mobachess_core.state.models import Body


def definition(rules: LeshyRules = LeshyRules()) -> HeroDefinition:
    return HeroDefinition(
        "LESHY",
        "Leshy",
        frozenset((Body.PAWN,)),
        (
            AbilityDefinition("leshy.vine", "leshy.vine", "NONE", event_target=False),
            AbilityDefinition("leshy.forest", "leshy.forest", "NONE", event_target=False),
        ),
        LeshyHero(rules),
        lifecycle_hooks=(lifecycle,),
        context_validators=(validate,),
        restriction_hooks=(restrictions,),
        passage_hooks=(passage,),
    )


DEFINITION = definition()
