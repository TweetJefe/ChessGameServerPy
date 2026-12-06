from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.clownganger.illusion_reaction import lifecycle as clown_lifecycle
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.faun.faun_reaction import lifecycle as faun_lifecycle
from mobachess_core.hero.lifecycle import LifecycleDependency, LifecyclePhase
from mobachess_core.hero.zeus.lightning_reaction import lifecycle, validate
from mobachess_core.hero.zeus.rules import ZeusRules
from mobachess_core.hero.zeus.zeus import ZeusHero
from mobachess_core.state.models import Body


def definition(rules: ZeusRules = ZeusRules()) -> HeroDefinition:

    return HeroDefinition(
        "ZEUS",
        "Zeus",
        frozenset((Body.ROOK,)),
        (
            AbilityDefinition("CHAIN_LIGHTNING", "Цепная молния", allow_illusion=True),
            AbilityDefinition("THUNDERSTORM", "Разряд", "NONE", False),
        ),
        ZeusHero(rules),
        lifecycle_hooks=(lifecycle,),
        lifecycle_dependencies=tuple(
            LifecycleDependency(
                predecessor,
                lifecycle,
                frozenset((LifecyclePhase.SETTLED, LifecyclePhase.END_TURN)),
            )
            for predecessor in (clown_lifecycle, faun_lifecycle)
        ),
        context_validators=(validate,),
    )


DEFINITION = definition()
