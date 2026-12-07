from copy import deepcopy
from dataclasses import replace

import pytest
from mobachess_core.hero.faun.mechanic import FAUN, Cloud, FaunState
from mobachess_core.state.models import Position, Side
from mobachess_server.match.identities import RecipientIdentities
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext
from mobachess_server.match.visibility import RecipientEventHistory
from support.scenarios import illusion_game


def test_illusion_projection_has_no_origin_order_or_historical_identity_link() -> None:
    game = illusion_game()
    state = game.snapshot()
    values = iter([1_000_000_102, 1_000_000_101, 1_000_000_203, 1_000_000_202, 1_000_000_201])
    identities = RecipientIdentities(issue_token=lambda: next(values))
    history = RecipientEventHistory()
    builder = PlayerViewBuilder()

    def view():
        snapshot = game.snapshot()
        history.observe(snapshot)
        identities.observe(snapshot)
        return builder.build(
            snapshot, ViewerContext("alice", Side.WHITE), history.for_side(Side.WHITE), identities
        )

    first = view()
    source_alias = identities.alias(Side.WHITE, 6)
    group = [p for p in first["pieces"] if p["hero_id"] == "CLOWNGANGER"]
    assert len(group) == 2 and {p["id"] for p in group} == {1_000_000_101, 1_000_000_102}
    assert [p["id"] for p in first["pieces"]] == sorted(p["id"] for p in first["pieces"])
    assert not {6, 10} & {p["id"] for p in first["pieces"]}
    assert all(not p["is_illusion"] for p in group) and first["final"]["illusions"] == []
    old_box = next(e for e in first["events"] if e["ability_id"] == "BOX")
    assert old_box["actor_id"] == 6  # This public cast predates the new mask.
    assert identities.private_actor(Side.WHITE, 6)
    assert identities.private_actor(Side.WHITE, source_alias)
    assert not identities.private_actor(Side.BLACK, 6)
    assert game.snapshot() == state
    assert view() == first
    owner = builder.build(state, ViewerContext("bob", Side.BLACK), identities=identities)
    assert next(p for p in owner["pieces"] if p["id"] == 10)["is_illusion"]
    assert next(p for p in owner["pieces"] if p["id"] == 10)["hero_id"] == "ILLUSION"
    # DISPLACE now needs four own turns after its first cast.
    assert game.move(Side.WHITE, 1, Position(0, 1)).accepted
    assert game.end_turn(Side.WHITE).accepted
    assert game.move(Side.BLACK, 2, Position(6, 6)).accepted
    assert game.end_turn(Side.BLACK).accepted
    assert game.move(Side.WHITE, 3, Position(1, 3)).accepted
    assert game.cast(Side.WHITE, 3, "DISPLACE", Position(3, 6), Position(4, 6)).accepted
    middle = view()
    moved = next(
        e for e in middle["events"] if e["ability_id"] == "DISPLACE" and e["turn_number"] == 9
    )
    assert moved["target_id"] == source_alias
    frozen_event = deepcopy(moved)
    assert game.end_turn(Side.WHITE).accepted
    assert game.move(Side.BLACK, 2, Position(5, 7)).accepted
    assert game.end_turn(Side.BLACK).accepted
    assert game.move(Side.WHITE, 1, Position(1, 0)).accepted
    assert game.end_turn(Side.WHITE).accepted
    assert game.move(Side.BLACK, 2, Position(6, 7)).accepted
    assert game.end_turn(Side.BLACK).accepted
    assert game.move(Side.WHITE, 1, Position(0, 0)).accepted
    assert game.end_turn(Side.WHITE).accepted
    assert game.cast(Side.BLACK, 6, "ILLUSION", Position(5, 4), Position(2, 5)).accepted
    last = view()
    assert identities.alias(Side.WHITE, 6) != source_alias
    assert {p["id"] for p in last["pieces"] if p["hero_id"] == "CLOWNGANGER"} == {
        1_000_000_202,
        1_000_000_203,
    }
    assert next(e for e in last["events"] if e["id"] == moved["id"]) == frozen_event


def test_illusion_projection_requires_room_identity_context() -> None:
    game = illusion_game()
    with pytest.raises(ValueError, match="recipient identities"):
        PlayerViewBuilder().build(game.snapshot(), ViewerContext("alice", Side.WHITE))


def test_identity_tokens_skip_collisions_and_clocks_do_not_rotate_masks() -> None:
    game = illusion_game()
    tokens = iter([6, 10, 1_000_000_010, 1_000_000_010, 1_000_000_011])
    identities = RecipientIdentities(issue_token=lambda: next(tokens))
    state = game.snapshot()
    identities.observe(state)
    before = deepcopy(identities.aliases)
    identities.observe(state)
    assert identities.aliases == before
    assert len(set(identities.aliases[Side.WHITE].values())) == 2
    assert identities.alias(Side.BLACK, 6) == 6


def test_persistent_effect_origin_does_not_identify_the_real_group_member() -> None:
    game = illusion_game()
    state = game.snapshot()
    # A recipient projection must also compose correctly for a copied cloud;
    # this test isolates origin attribution, not the domain spell sequence.
    state = replace(
        state,
        mechanics=state.mechanics.with_state(
            FAUN, FaunState(clouds=(Cloud(6, Position(4, 5), 7, 11),))
        ),
    )
    identities = RecipientIdentities()
    identities.observe(state)
    builder = PlayerViewBuilder()
    enemy = builder.build(state, ViewerContext("alice", Side.WHITE), identities=identities)
    owner = builder.build(state, ViewerContext("bob", Side.BLACK), identities=identities)
    assert enemy["terrain"]["clouds"][0]["caster_id"] == 0
    assert owner["terrain"]["clouds"][0]["caster_id"] == 6
    assert enemy["terrain"]["clouds"][0]["cells"] == owner["terrain"]["clouds"][0]["cells"]
    assert {p["id"] for p in enemy["pieces"] if p["hero_id"] == "CLOWNGANGER"} == set(
        identities.aliases[Side.WHITE].values()
    )
