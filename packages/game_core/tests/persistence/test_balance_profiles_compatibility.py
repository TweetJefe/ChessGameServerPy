"""Новые правила не меняют старые профили при чтении и канонической записи."""

from dataclasses import replace

import pytest
from mobachess_core.hero.ares.rules import AresRules
from mobachess_core.hero.clownganger.mechanic import ClownState
from mobachess_core.hero.clownganger.rules import ClowngangerRules
from mobachess_core.hero.kikimora.rules import KikimoraRules
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder


@pytest.mark.parametrize(
    "value,missing",
    [
        (AresRules(spear_cooldown=3, stun_on_ground_collision=False), {"stun_on_ground_collision"}),
        (KikimoraRules(yarn_cooldown=3, adjacent_yarn=False), {"adjacent_yarn"}),
        (
            ClowngangerRules(mobile_boxes=False, independent_box_moves=False),
            {"mobile_boxes", "independent_box_moves"},
        ),
        (
            ClowngangerRules(mobile_boxes=True, independent_box_moves=False),
            {"independent_box_moves"},
        ),
        (ClownState(), {"box_moves"}),
    ],
)
def test_legacy_defaults_roundtrip_without_changing_canonical_encoding(value, missing):
    encoded = encode_value(value)
    assert missing.isdisjoint(encoded["value"]["fields"])
    assert decode_value(encoded) == value
    assert StateEncoder().encode(value) == encoded


@pytest.mark.parametrize(
    "value",
    [AresRules(), KikimoraRules(), ClowngangerRules(), ClownState(box_moves=((3, 5),))],
)
def test_new_flags_and_box_move_budget_survive_both_codecs(value):
    encoded = encode_value(value)
    assert decode_value(encoded) == value
    assert StateEncoder().encode(value) == encoded


def test_old_mobile_box_profile_stays_distinct_from_new_free_move_profile():
    current = ClowngangerRules()
    old_mobile = replace(current, independent_box_moves=False)
    assert encode_value(current) != encode_value(old_mobile)
    assert decode_value(encode_value(old_mobile)).mobile_boxes
    assert not decode_value(encode_value(old_mobile)).independent_box_moves
