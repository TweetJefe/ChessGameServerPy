from typing import Any

import pytest
from mobachess_core.replay.engine import ReplayCommand, ReplayError
from mobachess_core.state.models import Position, Side
from mobachess_server.match.commands import BuyItem, DestroySight, ItemQuery, UseItem
from pydantic import ValidationError


@pytest.mark.parametrize(
    "command",
    [
        ReplayCommand("BUY_ITEM", Side.WHITE, 3, item_id="WITHERED_BRANCH"),
        ReplayCommand("USE_ITEM", Side.BLACK, 4, target=Position(2, 3), slot=2),
        ReplayCommand("USE_ITEM", Side.WHITE, 3, slot=0),
        ReplayCommand("DESTROY_SIGHT", Side.WHITE, 3, target=Position(2, 3)),
    ],
)
def test_item_commands_roundtrip_all_authoritative_arguments(command: ReplayCommand) -> None:
    assert ReplayCommand.from_document(command.document()) == command


def test_legacy_replay_command_documents_keep_the_exact_v1_field_set() -> None:
    legacy = {
        "kind",
        "side",
        "piece_id",
        "target",
        "destination",
        "promotion",
        "ability_id",
        "borrowed",
    }
    for command in [
        ReplayCommand("TICK"),
        ReplayCommand("END_TURN", Side.WHITE),
        ReplayCommand("MOVE", Side.WHITE, 3, Position(2, 3)),
        ReplayCommand("CAST", Side.BLACK, 4, ability_id="HOOK"),
    ]:
        assert set(command.document()) == legacy
        assert ReplayCommand.from_document(command.document()) == command


@pytest.mark.parametrize(
    "kind,fields",
    [
        ("BUY_ITEM", {"item_id": ""}),
        ("BUY_ITEM", {"item_id": 4}),
        ("BUY_ITEM", {"item_id": "PIRATES_SIGHT", "slot": 0}),
        ("USE_ITEM", {"slot": True}),
        ("USE_ITEM", {"slot": -1}),
        ("USE_ITEM", {"slot": 3}),
        ("USE_ITEM", {"slot": 0.0}),
        ("DESTROY_SIGHT", {}),
        ("END_TURN", {"slot": 0}),
    ],
)
def test_invalid_item_replay_fields_are_rejected(kind: str, fields: dict[str, Any]) -> None:
    with pytest.raises(ReplayError):
        ReplayCommand(kind, Side.WHITE, 3, **fields)


def test_malformed_replay_kind_is_a_protocol_error_not_unhashable_type_error() -> None:
    value = ReplayCommand("TICK").document()
    value["kind"] = []
    with pytest.raises(ReplayError):
        ReplayCommand.from_document(value)


@pytest.mark.parametrize("value", [True, -1, 3, 0.0, None, [], {}])
def test_slot_payload_rejects_non_integer_or_out_of_range(value: Any) -> None:
    for model in (ItemQuery, UseItem):
        with pytest.raises(ValidationError):
            model.model_validate({"piece_id": 3, "slot": value})


def test_item_payloads_share_strict_actor_and_square_contract() -> None:
    for model, extra in [
        (BuyItem, {"item_id": "WITHERED_BRANCH"}),
        (UseItem, {"slot": 0}),
        (ItemQuery, {"slot": 2}),
        (DestroySight, {"target": {"row": 2, "column": 3}}),
    ]:
        assert model.model_validate({"piece_id": 3, **extra}).piece_id == 3
        with pytest.raises(ValidationError):
            model.model_validate({"piece_id": 2**63, **extra})
        with pytest.raises(ValidationError):
            model.model_validate({"piece_id": 3, **extra, "player_id": "bob"})
