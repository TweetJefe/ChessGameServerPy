"""Old missing fields keep radius three; new explicit fields stay strict and canonical."""

from copy import deepcopy

import pytest
from mobachess_core.hero.bolotnik.rules import BolotnikRules
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder


@pytest.mark.parametrize("random_ambush", [False, True])
@pytest.mark.parametrize("radius", [1, 3])
def test_old_and_current_bolotnik_profiles_are_exact_in_both_encoders(
    random_ambush: bool, radius: int
) -> None:
    rules = BolotnikRules(random_ambush=random_ambush, ultimate_radius=radius)
    document = encode_value(rules)
    assert decode_value(document) == rules
    assert StateEncoder().encode(rules) == document
    fields = document["value"]["fields"]
    if radius == 3:
        assert "ultimate_radius" not in fields
    if not random_ambush:
        assert "random_ambush" not in fields


def test_decoder_does_not_accept_unknown_or_mandatory_missing_fields() -> None:
    original = encode_value(BolotnikRules())
    extra = deepcopy(original)
    extra["value"]["fields"]["unknown_radius"] = 1
    with pytest.raises(ValueError):
        decode_value(extra)
    missing = deepcopy(original)
    del missing["value"]["fields"]["mud_turns"]
    with pytest.raises(ValueError):
        decode_value(missing)
