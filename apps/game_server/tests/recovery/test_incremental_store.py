"""Real-file journal durability, integrity and structural-sharing checks."""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from mobachess_server.recovery import journal
from mobachess_server.recovery.store import LocalRoomStateStore, RecoveryError, SharedCheckpoint


def test_v1_append_restart_and_owned_load(tmp_path: Path) -> None:
    state = {"history": [{"event": 1}], "clock": 10}
    base = {"schema_version": 1, "sha256": journal.digest(state), "state": state}
    (tmp_path / "runtime.json").write_text(json.dumps(base), encoding="utf-8")
    store = LocalRoomStateStore(tmp_path)
    store.save({**state, "clock": 11})
    loaded = store.load()
    assert loaded == {**state, "clock": 11}
    assert loaded is not None
    loaded["history"].append({"event": 999})
    store.save({**state, "clock": 12})
    assert LocalRoomStateStore(tmp_path).load() == {**state, "clock": 12}
    assert json.loads(store.path.read_bytes()) == {**base, "schema_version": 2}


def test_long_shared_history_clock_frames_are_small(tmp_path: Path, monkeypatch: Any) -> None:
    history = [{"event": number, "payload": "x" * 1000} for number in range(1000)]
    store = LocalRoomStateStore(tmp_path)
    store.save(SharedCheckpoint(history=history, clock=0))
    original_digest = journal.digest

    def no_history_hash(value: Any) -> str:
        assert "history" not in value
        return original_digest(value)

    monkeypatch.setattr(journal, "digest", no_history_hash)
    for clock in range(1, 21):
        store.save(SharedCheckpoint(history=history, clock=clock))
    assert store.wal_path.stat().st_size < 8000
    assert LocalRoomStateStore(tmp_path).load() == {"history": history, "clock": 20}


def test_plain_dict_snapshot_and_shared_append_tail(tmp_path: Path) -> None:
    store = LocalRoomStateStore(tmp_path)
    state: dict[str, Any] = {"history": [{"value": 1}], "clock": 1}
    store.save(state)
    state["history"][0]["value"] = 2
    store.save(state)
    assert LocalRoomStateStore(tmp_path).load() == state
    entries = [{"value": 3}, {"value": 4}]
    store.save(SharedCheckpoint(history=entries))
    store.save(SharedCheckpoint(history=[*entries, {"value": 5}]))
    store.save(SharedCheckpoint(history=entries[:1]))
    assert LocalRoomStateStore(tmp_path).load() == {"history": entries[:1]}


def test_partial_crash_tail_is_discarded_before_next_commit(tmp_path: Path) -> None:
    first = LocalRoomStateStore(tmp_path)
    first.save({"clock": 0})
    first.save({"clock": 1})
    with first.wal_path.open("ab") as stream:
        stream.write(b'{"sequence":2,"patch":')
    restarted = LocalRoomStateStore(tmp_path)
    assert restarted.load() == {"clock": 1}
    restarted.save({"clock": 2})
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 2}
    assert len(first.wal_path.read_bytes().splitlines()) == 2


@pytest.mark.parametrize("failure", ["partial_write", "before_fsync", "after_fsync"])
def test_failed_append_retry_preserves_committed_head(
    tmp_path: Path,
    monkeypatch: Any,
    failure: str,
) -> None:
    store = LocalRoomStateStore(tmp_path)
    store.save({"clock": 0})
    store.save({"clock": 1})
    committed = store.wal_path.read_bytes()
    fsync, write = os.fsync, os.write
    triggered = False

    def failing_fsync(fd: int) -> None:
        nonlocal triggered
        if not triggered:
            triggered = True
            if failure == "after_fsync":
                fsync(fd)
            raise OSError("injected fsync failure")
        fsync(fd)

    def partial_write(fd: int, data: Any) -> int:
        write(fd, data[:7])
        raise OSError("injected partial write")

    with monkeypatch.context() as patch:
        if failure == "partial_write":
            patch.setattr(os, "write", partial_write)
        else:
            patch.setattr(os, "fsync", failing_fsync)
        with pytest.raises(OSError):
            store.save({"clock": 2})
    assert store.wal_path.read_bytes() == committed
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 1}
    store.save({"clock": 2})
    store.save({"clock": 2})
    assert len(store.wal_path.read_bytes().splitlines()) == 2
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 2}


@pytest.mark.parametrize("corruption", ["checksum", "duplicate", "sequence", "path"])
def test_complete_corrupt_records_fail_closed(tmp_path: Path, corruption: str) -> None:
    store = LocalRoomStateStore(tmp_path)
    store.save({"clock": 0})
    store.save({"clock": 1})
    frame = json.loads(store.wal_path.read_bytes())
    if corruption == "checksum":
        frame["patch"][0]["value"] = 2
    elif corruption == "sequence":
        frame["sequence"] = True
    elif corruption == "path":
        frame["patch"][0]["path"] = ["missing", "clock"]
    if corruption in {"sequence", "path"}:
        frame["sha256"] = journal.digest({k: v for k, v in frame.items() if k != "sha256"})
    data = journal.canonical(frame)
    if corruption == "duplicate":
        data = data[:-1] + b',"sequence":1}'
    store.wal_path.write_bytes(data + b"\n")
    with pytest.raises(RecoveryError):
        LocalRoomStateStore(tmp_path).load()


def test_commit_survives_fresh_store_without_graceful_close(tmp_path: Path) -> None:
    store = LocalRoomStateStore(tmp_path)
    store.save({"clock": 0})
    store.save({"clock": 1})
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 1}


def test_changed_room_inside_list_keeps_shared_history_out_of_wal(tmp_path: Path) -> None:
    history = [{"event": n, "payload": "x" * 1000} for n in range(1000)]
    store = LocalRoomStateStore(tmp_path)
    store.save(SharedCheckpoint(rooms=[{"history": history, "clock": 0}]))
    for clock in range(1, 21):
        store.save(SharedCheckpoint(rooms=[{"history": history, "clock": clock}]))
    assert store.wal_path.stat().st_size < 8000
    assert LocalRoomStateStore(tmp_path).load() == {"rooms": [{"history": history, "clock": 20}]}


def test_failed_rollback_is_repaired_even_when_retry_saves_old_state(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    store = LocalRoomStateStore(tmp_path)
    store.save({"clock": 0})
    store.save({"clock": 1})
    committed = store.wal_path.read_bytes()
    truncate = os.ftruncate
    calls = 0

    def failed_rollback(fd: int, length: int) -> None:
        nonlocal calls
        calls += 1
        if calls > 1:
            raise OSError("rollback failed")
        truncate(fd, length)

    def failed_sync(fd: int) -> None:
        raise OSError("sync failed")

    with monkeypatch.context() as patch:
        patch.setattr(os, "ftruncate", failed_rollback)
        patch.setattr(os, "fsync", failed_sync)
        with pytest.raises(OSError):
            store.save({"clock": 2})
    assert store.wal_path.stat().st_size > len(committed)
    store.save({"clock": 1})
    assert store.wal_path.read_bytes() == committed
    store.save({"clock": 3})
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 3}


@pytest.mark.parametrize("version", [True, False, 1.0, 2.0, 0, 3, "2", None])
def test_unsupported_base_versions_fail_closed(tmp_path: Path, version: Any) -> None:
    state = {"clock": 0}
    base = {"schema_version": version, "sha256": journal.digest(state), "state": state}
    (tmp_path / "runtime.json").write_text(json.dumps(base), encoding="utf-8")
    with pytest.raises(RecoveryError):
        LocalRoomStateStore(tmp_path).load()


def test_v1_load_is_read_only_and_first_append_upgrades_once(tmp_path: Path) -> None:
    state = {"clock": 0}
    base = {"schema_version": 1, "sha256": journal.digest(state), "state": state}
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps(base, indent=4), encoding="utf-8")
    original = path.read_bytes()
    store = LocalRoomStateStore(tmp_path)
    assert store.load() == state
    assert path.read_bytes() == original
    assert not store.wal_path.exists()
    store.save({"clock": 1})
    upgraded = path.read_bytes()
    assert json.loads(upgraded) == {**base, "schema_version": 2}
    store.save({"clock": 2})
    assert path.read_bytes() == upgraded
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 2}


def test_new_base_uses_schema2(tmp_path: Path) -> None:
    store = LocalRoomStateStore(tmp_path)
    store.save({"clock": 0})
    assert json.loads(store.path.read_bytes())["schema_version"] == 2
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 0}


def test_v1_migration_replace_failure_preserves_base_and_allows_retry(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    state = {"clock": 0}
    base = {"schema_version": 1, "sha256": journal.digest(state), "state": state}
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps(base), encoding="utf-8")
    original = path.read_bytes()
    store = LocalRoomStateStore(tmp_path)

    def failed_replace(*args: Any) -> None:
        raise OSError("migration replace failed")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", failed_replace)
        with pytest.raises(OSError):
            store.save({"clock": 1})
    assert path.read_bytes() == original
    assert not store.wal_path.exists()
    assert LocalRoomStateStore(tmp_path).load() == state
    store.save({"clock": 1})
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 1}


def test_migration_with_existing_wal_keeps_original_base_anchor(tmp_path: Path) -> None:
    store = LocalRoomStateStore(tmp_path)
    store.save({"clock": 0})
    store.save({"clock": 1})
    base = json.loads(store.path.read_bytes())
    base["schema_version"] = 1  # A checkpoint from the initial WAL implementation.
    store.path.write_text(json.dumps(base), encoding="utf-8")
    restarted = LocalRoomStateStore(tmp_path)
    assert restarted.load() == {"clock": 1}
    restarted.save({"clock": 2})
    assert json.loads(store.path.read_bytes()) == {**base, "schema_version": 2}
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 2}


def test_crash_after_upgrade_before_append_retains_previous_state(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    state = {"clock": 0}
    base = {"schema_version": 1, "sha256": journal.digest(state), "state": state}
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps(base), encoding="utf-8")
    store = LocalRoomStateStore(tmp_path)

    def interrupted_append(frame: bytes) -> None:
        raise OSError("interrupted before append")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_append", interrupted_append)
        with pytest.raises(OSError):
            store.save({"clock": 1})
    assert json.loads(path.read_bytes()) == {**base, "schema_version": 2}
    assert LocalRoomStateStore(tmp_path).load() == state
    store.save({"clock": 1})
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 1}


def test_migration_retry_after_replace_succeeded_sync_failed(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    from mobachess_server.recovery import store as store_module

    state = {"clock": 0}
    base = {"schema_version": 1, "sha256": journal.digest(state), "state": state}
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps(base), encoding="utf-8")
    store = LocalRoomStateStore(tmp_path)
    from mobachess_server.infrastructure.files import atomic_write_json

    write = atomic_write_json

    def replaced_then_failed(destination: Path, document: dict[str, Any]) -> None:
        write(destination, document)
        raise OSError("directory sync failed after replace")

    with monkeypatch.context() as patch:
        patch.setattr(store_module, "atomic_write_json", replaced_then_failed)
        with pytest.raises(OSError):
            store.save({"clock": 1})
    assert LocalRoomStateStore(tmp_path).load() == state
    calls = []

    def record_sync() -> None:
        calls.append(True)

    def no_second_base_write(*args: Any) -> None:
        raise AssertionError("migration must reuse replaced base")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_sync_directory", record_sync)
        patch.setattr(store_module, "atomic_write_json", no_second_base_write)
        store.save({"clock": 1})
    assert calls
    assert LocalRoomStateStore(tmp_path).load() == {"clock": 1}
