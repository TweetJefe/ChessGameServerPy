from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.moleminer.mine_reaction import blast, entry, king_path, project
from mobachess_core.hero.moleminer.mines import validate
from mobachess_core.hero.moleminer.moleminer import MoleminerHero
from mobachess_core.hero.moleminer.rules import MoleminerRules
from mobachess_core.state.models import Body


def definition(rules: MoleminerRules = MoleminerRules()) -> HeroDefinition:

    return HeroDefinition(
        "MOLEMINER",
        "Moleminer",
        frozenset((Body.PAWN,)),
        (
            AbilityDefinition("PLANT_MINE", "PLANT_MINE", "NONE", event_target=False),
            AbilityDefinition(
                "DETONATE",
                "DETONATE",
                event_target=False,
                allow_potted=False,
                allow_invisible=True,
                allow_king=False,
                allow_illusion=True,
            ),
        ),
        MoleminerHero(rules),
        context_validators=(validate,),
        entry_hooks=(entry,),
        move_guards=(king_path,),
        post_entry_hooks=(blast,),
        projection_hooks=(project,),
        entry_priority=10,
    )


DEFINITION = definition()
