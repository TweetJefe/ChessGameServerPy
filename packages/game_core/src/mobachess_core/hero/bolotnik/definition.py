from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.bolotnik.bolotnik import BolotnikHero
from mobachess_core.hero.bolotnik.rules import BolotnikRules
from mobachess_core.hero.bolotnik.terrain import hostile_squares, validate
from mobachess_core.hero.bolotnik.terrain_reaction import entry, lifecycle
from mobachess_core.hero.bolotnik.volley import initialize_volley
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.state.models import Body


def definition(rules: BolotnikRules = BolotnikRules()) -> HeroDefinition:

    return HeroDefinition(
        "BOLOTNIK",
        "Bolotnik",
        frozenset((Body.KNIGHT,)),
        (
            AbilityDefinition("MUD", "MUD", allow_potted=True, allow_illusion=True),
            AbilityDefinition("AMBUSH", "AMBUSH", "NONE", event_target=False),
        ),
        BolotnikHero(rules),
        lifecycle_hooks=(lifecycle,),
        context_validators=(validate,),
        mechanic_initializers=(initialize_volley,) if rules.random_ambush else (),
        entry_hooks=(entry,),
        obstacle_hooks=(hostile_squares,),
        entry_priority=20,
    )


DEFINITION = definition()
