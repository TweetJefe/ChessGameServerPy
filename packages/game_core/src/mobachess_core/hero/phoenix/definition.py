from mobachess_core.creation.state import RevivalPlan
from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.phoenix.incubation_reaction import lifecycle
from mobachess_core.hero.phoenix.mechanic import PHOENIX, body_changes, origin_hero, validate
from mobachess_core.hero.phoenix.phoenix import PhoenixHero
from mobachess_core.hero.phoenix.return_reaction import returned
from mobachess_core.hero.phoenix.rules import PhoenixRules
from mobachess_core.state.models import Body


def definition(rules: PhoenixRules = PhoenixRules()) -> HeroDefinition:
    return HeroDefinition(
        "PHOENIX",
        "Phoenix",
        frozenset((Body.KNIGHT,)),
        (AbilityDefinition("phoenix.rebirth", "phoenix.rebirth", "NONE", event_target=False),),
        PhoenixHero(rules),
        lifecycle_hooks=(lifecycle,),
        context_validators=(validate,),
        settled_entry_hooks=(
            lambda before, context, events: returned(before, context, events, rules),
        ),
        revival_hooks=(
            lambda context, corpse: (
                RevivalPlan(
                    dict(context.mechanics.get(PHOENIX).shells)[corpse.id].body,
                    corpse.starting_color,
                )
                if corpse.body is Body.EGG
                and corpse.id in dict(context.mechanics.get(PHOENIX).shells)
                else None
            ),
        ),
        body_change_hooks=(body_changes,),
        origin_hero_hooks=(origin_hero,),
    )


DEFINITION = definition()
