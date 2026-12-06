import asyncio
import json
import time
from dataclasses import asdict, replace
from pathlib import Path
from uuid import uuid4

import pytest
from mobachess_server.result_delivery.codec import result_from_dict
from mobachess_server.result_delivery.domain import (
    DeliveryBlocked,
    DeliveryRetryable,
    FinalMatchResult,
    ResultDraft,
    ResultDraftAction,
    ResultLineup,
    ResultPlacement,
)
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.result_delivery.worker import DeliveryWorker


def result() -> FinalMatchResult:
    return FinalMatchResult(
        str(uuid4()),
        "alice",
        "bob",
        "BLACK",
        "RESIGNATION",
        "2026-12-02T10:00:00+00:00",
        started_at="2026-12-02T09:00:00+00:00",
        clock_initial_ms=1000,
        rules_version="v1",
        catalog_version="v1",
        balance_version="v1",
        draft=ResultDraft("UNAVAILABLE", "ORDINARY_SETUP"),
    )


def test_nested_roundtrip_and_strict_types() -> None:
    value = replace(
        result(),
        draft=ResultDraft(
            "COMPLETE",
            actions=[
                ResultDraftAction(0, "WHITE", "PICK", "axe", False, 10),
            ],
            lineups=[ResultLineup("WHITE", [ResultPlacement("axe", 1, 2)])],
        ),
    )
    decoded = result_from_dict(json.loads(json.dumps(asdict(value))))
    assert decoded == value
    assert type(decoded.draft.actions) is tuple
    assert type(decoded.draft.lineups[0].heroes) is tuple
    invalid = asdict(value)
    invalid["draft"]["actions"][0]["automatic"] = 1
    with pytest.raises(ValueError):
        result_from_dict(invalid)
    invalid = asdict(value)
    invalid["clock_initial_ms"] = True
    with pytest.raises(ValueError):
        result_from_dict(invalid)


def test_delivery_state_survives_duplicate_save_and_conflicts(tmp_path: Path) -> None:
    store = LocalResultStore(tmp_path)
    value = result()
    store.save(value)
    store.begin(value.match_id)
    store.confirm(value.match_id)
    store.save(value)
    assert store.status(value.match_id) == "CONFIRMED"
    assert not store.pending(time.time())
    with pytest.raises(ValueError, match="Conflicting"):
        store.save(replace(value, winner="WHITE"))
    document = json.loads((tmp_path / f"{value.match_id}.json").read_text())
    assert document["backend_confirmed"] is True
    assert document["attempts"] == 1


def test_legacy_recovery_preserves_unknown_history(tmp_path: Path) -> None:
    value = result()
    document = asdict(value)
    for key in (
        "started_at",
        "clock_initial_ms",
        "clock_increment_ms",
        "rules_version",
        "catalog_version",
        "balance_version",
        "draft",
    ):
        document.pop(key)
    document.update(storage="LOCAL_ONLY", backend_confirmed=False)
    path = tmp_path / f"{value.match_id}.json"
    path.write_text(json.dumps(document))
    store = LocalResultStore(tmp_path)
    store.recover()
    assert store.status(value.match_id) == "BLOCKED"
    assert "started_at" not in json.loads(path.read_text())
    assert not store.pending(time.time())


def test_restart_recovers_inflight_and_backoff(tmp_path: Path) -> None:
    store = LocalResultStore(tmp_path)
    value = result()
    store.save(value)
    store.begin(value.match_id)
    restored = LocalResultStore(tmp_path)
    restored.recover()
    assert restored.pending(time.time()) == (value,)
    restored.retry(value.match_id, "UNAVAILABLE", 30)
    assert not restored.pending(time.time())
    assert restored.pending(time.time() + 31) == (value,)
    restored.recover()
    assert not restored.pending(time.time())


def test_exclusive_directory_ownership(tmp_path: Path) -> None:
    first, second = LocalResultStore(tmp_path), LocalResultStore(tmp_path)
    first.acquire()
    try:
        with pytest.raises(ValueError, match="already owned"):
            second.acquire()
    finally:
        first.close()
    second.acquire()
    second.close()


async def test_confirm_before_callback_and_retry_after_lost_ack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [1000.0]
    monkeypatch.setattr("mobachess_server.result_delivery.worker.time.time", lambda: now[0])
    store = LocalResultStore(tmp_path)
    value = result()
    store.save(value)
    calls = []

    class Reporter:
        async def report(self, sent: FinalMatchResult) -> None:
            calls.append(sent)
            if len(calls) == 1:
                raise DeliveryRetryable("UNAVAILABLE")

    async def on_status(sent: FinalMatchResult, state: str) -> None:
        assert store.status(sent.match_id) == state

    worker = DeliveryWorker(store, Reporter(), on_status, retry_initial=0.01, retry_max=0.01)
    await worker.run_once()
    assert store.status(value.match_id) == "PENDING"
    await worker.run_once()
    assert len(calls) == 1
    now[0] += 0.02
    await worker.run_once()
    assert calls == [value, value]
    assert store.status(value.match_id) == "CONFIRMED"
    assert worker.healthy


async def test_internal_bounded_and_permanent_blocked(tmp_path: Path) -> None:
    store = LocalResultStore(tmp_path)
    value = result()
    store.save(value)

    class Reporter:
        async def report(self, sent: FinalMatchResult) -> None:
            raise DeliveryRetryable("INTERNAL")

    worker = DeliveryWorker(store, Reporter(), retry_initial=0.001, retry_max=0.001)
    for _ in range(3):
        await worker.run_once()
        await asyncio.sleep(0.01)
    assert store.status(value.match_id) == "BLOCKED"
    assert store.attempts(value.match_id) == 3

    other = result()
    store.save(other)

    class Blocked:
        async def report(self, sent: FinalMatchResult) -> None:
            raise DeliveryBlocked("UNAUTHENTICATED")

    await DeliveryWorker(store, Blocked()).run_once()
    assert store.status(other.match_id) == "BLOCKED"


async def test_cancelled_send_is_recovered_without_loss(tmp_path: Path) -> None:
    store = LocalResultStore(tmp_path)
    value = result()
    store.save(value)
    entered = asyncio.Event()

    class Reporter:
        async def report(self, sent: FinalMatchResult) -> None:
            entered.set()
            await asyncio.Event().wait()

    worker = DeliveryWorker(store, Reporter())
    task = asyncio.create_task(worker.run())
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert store.status(value.match_id) == "SENDING"
    restored = LocalResultStore(tmp_path)
    restored.recover()
    assert restored.pending(time.time()) == (value,)
    assert worker.healthy


async def test_corruption_and_io_errors_fail_readiness(tmp_path: Path, monkeypatch) -> None:
    store = LocalResultStore(tmp_path)

    class Reporter:
        async def report(self, sent: FinalMatchResult) -> None:
            pass

    path = tmp_path / f"{uuid4()}.json"
    path.write_text("{")
    worker = DeliveryWorker(store, Reporter())
    with pytest.raises(ValueError):
        await worker.run_once()
    assert not worker.healthy
    path.unlink()
    value = result()
    store.save(value)

    def fail(*args, **kwargs):
        raise OSError("disk failure")

    monkeypatch.setattr("mobachess_server.result_delivery.local_store.atomic_write_json", fail)
    worker = DeliveryWorker(store, Reporter())
    with pytest.raises(OSError):
        await worker.run_once()
    assert not worker.healthy
    assert store.status(value.match_id) == "PENDING"


async def test_commit_ack_then_local_confirmation_failure_retries_identical_result(
    tmp_path: Path, monkeypatch
) -> None:
    store = LocalResultStore(tmp_path)
    value = result()
    store.save(value)
    committed = []
    notified = []

    class Reporter:
        async def report(self, sent: FinalMatchResult) -> None:
            committed.append(sent)

    async def callback(sent: FinalMatchResult, state: str) -> None:
        notified.append(state)

    def fail_confirm(match_id: str) -> None:
        raise OSError("disk failure after backend commit")

    original = store.confirm
    monkeypatch.setattr(store, "confirm", fail_confirm)
    worker = DeliveryWorker(store, Reporter(), callback)
    with pytest.raises(OSError):
        await worker.run_once()
    assert not worker.healthy
    assert store.status(value.match_id) == "SENDING"
    assert notified == []
    monkeypatch.setattr(store, "confirm", original)
    await DeliveryWorker(store, Reporter(), callback).run_once()
    assert committed == [value, value]
    assert notified == ["CONFIRMED"]


@pytest.mark.parametrize("corruption", ["duplicate", "metadata", "nested", "filename"])
def test_corruption_is_never_silently_discarded(tmp_path: Path, corruption: str) -> None:
    store = LocalResultStore(tmp_path)
    value = result()
    store.save(value)
    path = tmp_path / f"{value.match_id}.json"
    data = json.loads(path.read_text())
    if corruption == "duplicate":
        path.write_text(path.read_text().replace("{", '{"winner":"WHITE",', 1))
    elif corruption == "metadata":
        del data["attempts"]
        path.write_text(json.dumps(data))
    elif corruption == "nested":
        data["draft"]["lineups"] = [None]
        path.write_text(json.dumps(data))
    else:
        data["match_id"] = str(uuid4())
        path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        store.recover()
    assert path.exists()


async def test_cancellation_waits_for_inflight_disk_confirmation(
    tmp_path: Path, monkeypatch
) -> None:
    from threading import Event

    store = LocalResultStore(tmp_path)
    value = result()
    store.save(value)
    started, release, completed = Event(), Event(), Event()
    original = store.confirm

    def gated_confirmation(match_id: str) -> None:
        started.set()
        assert release.wait(5)
        original(match_id)
        completed.set()

    monkeypatch.setattr(store, "confirm", gated_confirmation)

    class Reporter:
        async def report(self, sent: FinalMatchResult) -> None:
            pass

    worker = DeliveryWorker(store, Reporter())
    task = asyncio.create_task(worker.run())
    try:
        assert await asyncio.to_thread(started.wait, 5)
        task.cancel()
        await asyncio.sleep(0.01)
        assert not task.done()
        assert not completed.is_set()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert completed.is_set()
    assert store.status(value.match_id) == "CONFIRMED"
    assert worker.healthy
