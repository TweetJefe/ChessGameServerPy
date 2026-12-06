from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.strix.rules import StrixRules
from mobachess_core.hero.strix.strix import StrixHero
from mobachess_core.state.models import Body


def definition(rules: StrixRules = StrixRules()) -> HeroDefinition:

    return HeroDefinition(
        "STRIX",
        "Strix",
        frozenset((Body.PAWN,)),
        (
            AbilityDefinition(
                "strix.rewind", "REWIND", allow_potted=True, allow_king=False, allow_illusion=True
            ),
            AbilityDefinition("strix.timeSkip", "TIME_SKIP", "NONE", event_target=False),
        ),
        StrixHero(rules),
        history_requirements=(lambda c: any(p.hero_id == "STRIX" for p in c.pieces.values()),),
    )


DEFINITION = definition()
