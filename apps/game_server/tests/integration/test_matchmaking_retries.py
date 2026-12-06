from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import WebSocket
from mobachess_server.connection.admission import Principal
from mobachess_server.connection.protocol import Envelope
from mobachess_server.connection.session import Connection
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.room.runtime import Runtime
from support.settings import settings
from support.ws import command


def server(directory: Path) -> Runtime:
    config = settings(directory)
    config.command_cache_size = 8
    return Runtime(config, LocalResultStore(config.result_directory), clock=lambda: 0)


async def connect(runtime: Runtime, user: str) -> Connection:
    peer, _ = await runtime.attach(Principal(user), cast(WebSocket, None))
    return peer


async def submit(runtime: Runtime, peer: Connection, request: dict[str, Any]) -> dict[str, Any]:
    await runtime.handle(peer, Envelope.model_validate(request))
    while not peer.outgoing.empty():
        reply = peer.outgoing.get_nowait()
        if reply.get("request_id") == request["request_id"]:
            return reply
    raise AssertionError("Missing command receipt")


@pytest.mark.parametrize("restart", [False, True])
async def test_abandoned_search_retry_but_not_cancelled_search(
    tmp_path: Path, restart: bool
) -> None:
    runtime = server(tmp_path)
    alice = await connect(runtime, "alice")
    old, active = command("QueueJoin"), command("QueueJoin")
    old_reply = await submit(runtime, alice, old)
    assert (await submit(runtime, alice, command("QueueLeave")))["payload"]["accepted"]
    await submit(runtime, alice, active)
    if restart:
        runtime = server(tmp_path)
        await runtime.restore()
    else:
        await runtime.detach(alice)
    alice = await connect(runtime, "alice")
    conflict = await submit(runtime, alice, {**active, "type": "QueueLeave"})
    assert conflict["payload"]["code"] == "REQUEST_ID_CONFLICT"
    assert await submit(runtime, alice, old) == old_reply
    assert "alice" not in runtime.queue
    assert (await submit(runtime, alice, active))["payload"]["accepted"]
    assert list(runtime.queue) == ["alice"]
    bob = await connect(runtime, "bob")
    await submit(runtime, bob, command("QueueJoin"))
    assert runtime.player_rooms["alice"] == runtime.player_rooms["bob"]


async def test_lobby_remains_available_past_receipt_limit_and_restart(tmp_path: Path) -> None:
    runtime = server(tmp_path)
    alice = await connect(runtime, "alice")
    for _ in range(5):
        await submit(runtime, alice, command("QueueJoin"))
        leave = command("QueueLeave")
        receipt = await submit(runtime, alice, leave)
        assert receipt["payload"]["code"] == "QUEUE_LEFT"
    assert len(runtime.lobby_receipts) <= runtime.settings.command_cache_size
    runtime = server(tmp_path)
    await runtime.restore()
    alice = await connect(runtime, "alice")
    assert await submit(runtime, alice, leave) == receipt
    conflicting = {**leave, "type": "QueueJoin"}
    assert (await submit(runtime, alice, conflicting))["payload"]["code"] == "REQUEST_ID_CONFLICT"
    assert (await submit(runtime, alice, command("QueueJoin")))["payload"]["code"] == "QUEUED"
    bob = await connect(runtime, "bob")
    assert (await submit(runtime, bob, command("QueueJoin")))["payload"]["code"] == "QUEUED"
    assert runtime.player_rooms["alice"] == runtime.player_rooms["bob"]


async def test_old_checkpoint_preserves_cancelled_join_and_retries_current_search(
    tmp_path: Path,
) -> None:
    runtime = server(tmp_path)
    alice = await connect(runtime, "alice")
    first = command("QueueJoin")
    active = command("QueueJoin")
    await submit(runtime, alice, first)
    await submit(runtime, alice, command("QueueLeave"))
    await submit(runtime, alice, active)
    checkpoint = runtime.room_store.load()
    assert checkpoint is not None
    del checkpoint["waiting_requests"]
    runtime.room_store.save(checkpoint)
    runtime = server(tmp_path)
    await runtime.restore()
    alice = await connect(runtime, "alice")
    await submit(runtime, alice, first)
    assert not runtime.queue
    await submit(runtime, alice, active)
    assert list(runtime.queue) == ["alice"]


async def test_cancel_search_while_unrelated_result_store_is_unavailable(tmp_path: Path) -> None:
    class FailingResults:
        def save(self, result: Any) -> None:
            raise OSError("Temporary result failure")

    config = settings(tmp_path)
    runtime = Runtime(config, FailingResults(), clock=lambda: 0)
    alice = await connect(runtime, "alice")
    bob = await connect(runtime, "bob")
    carol = await connect(runtime, "carol")
    await submit(runtime, alice, command("QueueJoin"))
    await submit(runtime, bob, command("QueueJoin"))
    match = runtime.player_rooms["alice"]
    join = command("QueueJoin")
    await submit(runtime, carol, join)
    await submit(runtime, bob, command("Resign", match_id=match, expected_version=1))
    assert not runtime.storage_healthy
    reply = await submit(runtime, carol, command("QueueLeave"))
    assert reply["payload"]["code"] == "QUEUE_LEFT"
    await submit(runtime, carol, join)
    assert not runtime.queue
