from mobachess_core.creation.state import Evolution, RevivalPlan
from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.izba.babayaga import BabaYagaHero
from mobachess_core.hero.izba.izba import IzbaHero
from mobachess_core.hero.izba.rules import IzbaRules
from mobachess_core.hero.izba.summon_reaction import DeathReaction, lifecycle, validate
from mobachess_core.state.models import Body


def definition(rules: IzbaRules = IzbaRules()) -> HeroDefinition:
    return HeroDefinition(
        "IZBA",
        "Izba",
        frozenset((Body.ROOK,)),
        (AbilityDefinition("SUMMON_YAGA", "SUMMON_YAGA", "NONE", event_target=False),),
        IzbaHero(rules),
        deferred_capture_reactions=(DeathReaction(rules),),
        lifecycle_hooks=(lifecycle,),
        context_validators=(validate,),
    )


DEFINITION = definition()
BABA_YAGA = HeroDefinition(
    "BABA_YAGA",
    "Baba Yaga",
    frozenset(),
    (),
    BabaYagaHero(),
    revival_hooks=(
        lambda context, corpse: (
            RevivalPlan(
                corpse.body,
                None,
                evolution=Evolution(
                    "IZBA",
                    Body.ROOK,
                    getattr(
                        next(d for d in context.registry.definitions if d.id == "IZBA").behavior,
                        "rules",
                    ).lifetime_turns
                    if context.registry
                    else 2,
                ),
            )
            if corpse.hero_id == "BABA_YAGA"
            else None
        ),
    ),
)
