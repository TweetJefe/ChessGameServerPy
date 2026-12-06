from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.clownganger.illusion_reaction import lifecycle as clown_lifecycle
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.faun.faun import FaunHero
from mobachess_core.hero.faun.faun_reaction import action, capture, lifecycle, project, silence
from mobachess_core.hero.faun.mechanic import hidden_piece, validate
from mobachess_core.hero.faun.rules import FaunRules
from mobachess_core.hero.lifecycle import LifecycleDependency, LifecyclePhase
from mobachess_core.state.models import Body


def definition(rules: FaunRules = FaunRules()) -> HeroDefinition:

    return HeroDefinition(
        "FAUN",
        "Faun",
        frozenset((Body.KNIGHT,)),
        (
            AbilityDefinition(
                "CLOUD",
                "CLOUD",
                event_target=False,
                allow_potted=True,
                allow_invisible=True,
                allow_illusion=True,
                allow_boxed=True,
            ),
            AbilityDefinition("INVISIBILITY", "INVISIBILITY", "NONE", event_target=False),
        ),
        FaunHero(rules),
        capture_reactions=(capture,),
        lifecycle_hooks=(lifecycle,),
        lifecycle_dependencies=(
            LifecycleDependency(
                clown_lifecycle,
                lifecycle,
                frozenset((LifecyclePhase.SETTLED, LifecyclePhase.END_TURN)),
            ),
        ),
        context_validators=(validate,),
        action_hooks=(action,),
        ability_guards=(silence,),
        visibility_hooks=(hidden_piece,),
        projection_hooks=(project,),
    )


DEFINITION = definition()
