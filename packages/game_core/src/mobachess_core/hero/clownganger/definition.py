from mobachess_core.hero.ability import AbilityDefinition
from mobachess_core.hero.clownganger.box_reaction import BoxRestrictions
from mobachess_core.hero.clownganger.clownganger import ClowngangerHero, IllusionHero
from mobachess_core.hero.clownganger.illusion_reaction import (
    RecordMovement,
    attack_restriction,
    extra_move,
    hit,
    lifecycle,
    move_guard,
    move_interceptor,
)
from mobachess_core.hero.clownganger.mechanic import validate
from mobachess_core.hero.clownganger.rules import ClowngangerRules
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.state.models import Body


def definition(rules: ClowngangerRules = ClowngangerRules()) -> HeroDefinition:
    return HeroDefinition(
        "CLOWNGANGER",
        "Clownganger",
        frozenset((Body.KNIGHT,)),
        (
            AbilityDefinition("BOX", "Коробка", allow_illusion=True),
            AbilityDefinition(
                "ILLUSION",
                "Иллюзия",
                "TARGET_AND_DESTINATION",
                allow_king=False,
                allow_illusion=True,
            ),
        ),
        ClowngangerHero(rules),
        lifecycle_hooks=(lifecycle,),
        context_validators=(validate,),
        move_guards=(move_guard,),
        restriction_hooks=(attack_restriction, BoxRestrictions(rules)),
        move_interceptors=(move_interceptor,),
        capture_interceptors=(hit,),
        after_move_hooks=(RecordMovement(rules),),
        permits_occupied_en_passant_origin=rules.mobile_boxes and rules.independent_box_moves,
        extra_move_hooks=(extra_move,),
    )


DEFINITION = definition()
ILLUSION_DEFINITION = HeroDefinition(
    "ILLUSION",
    "Иллюзия",
    frozenset((Body.KNIGHT, Body.BISHOP, Body.ROOK)),
    (),
    IllusionHero(),
    target_permission="ILLUSION",
    resurrectable=False,
    editor_placeable=False,
)
