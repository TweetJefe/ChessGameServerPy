"""Регистрация Ebisu со стабильными идентификаторами Java-эталона."""

from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.ebisu.ebisu import EbisuHero, luck_inventory_guard
from mobachess_core.hero.ebisu.luck import LUCK_ABILITY, initialize_luck
from mobachess_core.hero.ebisu.rules import EbisuRules
from mobachess_core.hero.ebisu.swallow_reaction import release
from mobachess_core.state.models import Body


def definition(
    rules: EbisuRules = EbisuRules(ultimate_captures=1, luck_ultimate=True),
) -> HeroDefinition:

    return HeroDefinition(
        "PUDGE",
        "Ebisu",
        frozenset((Body.ROOK,)),
        (
            AbilityDefinition("HOOK", "\u0425\u0443\u043a", allow_potted=True, allow_illusion=True),
            AbilityDefinition(LUCK_ABILITY, "Испытать удачу", "NONE", event_target=False)
            if rules.luck_ultimate
            else AbilityDefinition("SWALLOW", "Проглотить"),
        ),
        EbisuHero(rules),
        (release,),
        ability_guards=(luck_inventory_guard,) if rules.luck_ultimate else (),
        mechanic_initializers=(initialize_luck,) if rules.luck_ultimate else (),
    )


DEFINITION = definition()
