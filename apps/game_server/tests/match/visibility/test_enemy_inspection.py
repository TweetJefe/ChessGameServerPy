from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.clownganger.mechanic import CLOWN, ClownState, Illusion
from mobachess_core.hero.faun.mechanic import FAUN, FaunState, Invisibility
from mobachess_core.items.state import ITEMS, BoardItem, EquippedItem, ItemState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.match.identities import RecipientIdentities
from mobachess_server.match.view_builder import PlayerViewBuilder
from mobachess_server.match.views import ViewerContext

W, B = Side.WHITE, Side.BLACK


def game() -> Game:
    return Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(3, W, Body.ROOK, Position(2, 2), "PUDGE", cooldown=2, ultimate_charge=1),
            Piece(4, B, Body.BISHOP, Position(5, 5), "LUMESHARD", cooldown=3, ultimate_charge=2),
            Piece(5, B, Body.KNIGHT, Position(5, 4), "FAUN", cooldown=3, ultimate_charge=2),
        ),
        mechanics=MechanicStates()
        .with_state(
            ITEMS,
            ItemState(
                inventory=(
                    EquippedItem(3, 0, "WITHERED_BRANCH"),
                    EquippedItem(4, 1, "LOST_TELESCOPE"),
                    EquippedItem(5, 0, "KINGS_IMMUNITY"),
                )
            ),
        )
        .with_state(FAUN, FaunState(invisible=((5, Invisibility(1, 5)),))),
        clock=lambda: 0,
    )


def inventories(view):
    return {entry["piece_id"]: entry["slots"] for entry in view["items"]["inventories"]}


def test_visible_enemy_inventory_is_public_while_all_enemy_cooldowns_are_private() -> None:
    match = game()
    before = match.snapshot()
    white = PlayerViewBuilder().build(before, ViewerContext("white", W))
    black = PlayerViewBuilder().build(before, ViewerContext("black", B))
    assert inventories(white)[4] == [None, "LOST_TELESCOPE", None]
    assert inventories(black)[3] == ["WITHERED_BRANCH", None, None]
    for view, side in ((white, W), (black, B)):
        for piece in view["pieces"]:
            own = piece["side"] == side.value
            assert piece["resources_visible"] is own
            if not own:
                assert piece["cooldown"] == piece["ultimate_charge"] == 0
    assert next(p for p in black["pieces"] if p["id"] == 4)["cooldown"] == 3
    assert match.snapshot() == before


def test_hidden_inventory_stays_hidden_and_becomes_inspectable_only_after_reveal() -> None:
    match = game()
    before = match.snapshot()
    view = PlayerViewBuilder().build(before, ViewerContext("white", W))
    assert 5 not in inventories(view)
    items = before.mechanics.get(ITEMS)
    revealed = replace(
        before,
        mechanics=before.mechanics.with_state(
            ITEMS, replace(items, sights=(BoardItem(W, Position(4, 4), 7),))
        ),
    )
    view = PlayerViewBuilder().build(revealed, ViewerContext("white", W))
    assert inventories(view)[5] == ["KINGS_IMMUNITY", None, None]
    enemy = next(p for p in view["pieces"] if p["id"] == 5)
    assert not enemy["resources_visible"] and enemy["cooldown"] == 0
    assert enemy["ultimate_ready"]


@pytest.mark.parametrize("charge", (0, 1))
def test_illusion_inventory_matches_source_and_uses_recipient_aliases(charge: int) -> None:
    match = Game.from_pieces(
        (
            Piece(1, W, Body.KING, Position(0, 0)),
            Piece(2, B, Body.KING, Position(7, 7)),
            Piece(4, B, Body.KNIGHT, Position(5, 5), "CLOWNGANGER", ultimate_charge=charge),
            Piece(6, B, Body.KNIGHT, Position(4, 5), "ILLUSION"),
        ),
        mechanics=MechanicStates()
        .with_state(ITEMS, ItemState(inventory=(EquippedItem(4, 0, "LOST_TELESCOPE"),)))
        .with_state(CLOWN, ClownState(illusions=(Illusion(6, 4, Position(4, 5), 1, 5),))),
        clock=lambda: 0,
    )
    before = match.snapshot()
    tokens = iter((1_000_000_005, 1_000_000_001))
    ids = RecipientIdentities(issue_token=lambda: next(tokens))
    ids.observe(before)
    enemy = PlayerViewBuilder().build(before, ViewerContext("white", W), identities=ids)
    inv = inventories(enemy)
    assert list(inv) == sorted(inv)
    assert inv[ids.alias(W, 4)] == inv[ids.alias(W, 6)] == ["LOST_TELESCOPE", None, None]
    assert 4 not in inv and 6 not in inv
    owner = PlayerViewBuilder().build(before, ViewerContext("black", B), identities=ids)
    assert inventories(owner)[6] == [None, None, None]
    enemy_pieces = {p["id"]: p for p in enemy["pieces"]}
    for identity in (4, 6):
        projected = enemy_pieces[ids.alias(W, identity)]
        assert projected["ultimate_ready"] is bool(charge)
        assert projected["ultimate_charge"] == projected["cooldown"] == 0
    owner_pieces = {p["id"]: p for p in owner["pieces"]}
    assert owner_pieces[4]["ultimate_ready"] is bool(charge)
    assert not owner_pieces[6]["ultimate_ready"]
    assert match.snapshot() == before


def test_ultimate_price_and_readiness_are_public_while_charges_stay_private() -> None:
    match = game()
    snapshot = match.snapshot()
    for side in (W, B):
        view = PlayerViewBuilder().build(snapshot, ViewerContext(side.value, side))
        pieces = {p["id"]: p for p in view["pieces"]}
        assert pieces[1]["ultimate_cost"] == pieces[2]["ultimate_cost"] == 0
        assert pieces[3]["ultimate_cost"] == 1  # Ebisu has its own resource strategy.
        assert pieces[3]["ultimate_charge"] == (1 if side is W else 0)
        assert pieces[3]["ultimate_ready"]
        assert not pieces[1]["ultimate_ready"] and not pieces[2]["ultimate_ready"]
        assert pieces[4]["ultimate_cost"] > 0
        assert pieces[4]["ultimate_charge"] == (2 if side is B else 0)
    assert match.snapshot() == snapshot


def test_ultimate_price_uses_the_match_rules_including_legacy_profiles() -> None:
    from mobachess_core.hero.bolotnik.definition import definition
    from mobachess_core.hero.bolotnik.rules import BolotnikRules
    from mobachess_core.hero.registry import HeroRegistry

    for cost in (2, 3):
        match = Game.from_pieces(
            (
                Piece(1, W, Body.KING, Position(0, 0)),
                Piece(2, B, Body.KING, Position(7, 7)),
                Piece(3, W, Body.KNIGHT, Position(3, 3), "BOLOTNIK", ultimate_charge=2),
            ),
            registry=HeroRegistry(
                (definition(BolotnikRules(ultimate_captures=cost, random_ambush=cost == 3)),)
            ),
            clock=lambda: 0,
        )
        before = match.snapshot()
        for side in (W, B):
            view = PlayerViewBuilder().build(
                before, ViewerContext(side.value, side), hero_definition=match.hero_definition
            )
            piece = next(p for p in view["pieces"] if p["id"] == 3)
            assert piece["ultimate_cost"] == cost
            assert piece["ultimate_ready"] is (cost == 2)
            assert piece["ultimate_charge"] == (2 if side is W else 0)
        assert match.snapshot() == before
