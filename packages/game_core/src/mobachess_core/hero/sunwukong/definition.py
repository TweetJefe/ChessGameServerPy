from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.sunwukong.form_reaction import lifecycle, revival
from mobachess_core.hero.sunwukong.mechanic import body_changes, validate
from mobachess_core.hero.sunwukong.rules import SunWukongRules
from mobachess_core.hero.sunwukong.sunwukong import SunWukongHero
from mobachess_core.state.models import Body


def definition(rules: SunWukongRules = SunWukongRules()) -> HeroDefinition:
    return HeroDefinition(
        "SUN_WUKONG",
        "Sun Wukong",
        frozenset((Body.PAWN,)),
        (
            AbilityDefinition(
                "sunwukong.shapeshift", "Случайная форма", "NONE", event_target=False
            ),
            AbilityDefinition("sunwukong.clone", "Создать клона", allow_king=False),
        ),
        SunWukongHero(rules),
        lifecycle_hooks=(lifecycle,),
        revival_hooks=(revival,),
        context_validators=(validate,),
        body_change_hooks=(body_changes,),
    )


DEFINITION = definition()
