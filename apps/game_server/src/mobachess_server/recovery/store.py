"""Durable room checkpoint with a versioned base and incremental commit journal."""

import copy
import os
import sys
from pathlib import Path
from typing import Any

from ..infrastructure.files import atomic_write_json
from . import journal


class RecoveryError(ValueError):
    pass


class SharedCheckpoint(dict[str, Any]):
    """Caller promises that this entire JSON tree stays immutable after save.

    Shared subtrees may be retained and skipped by identity on subsequent saves.
    Ordinary dictionaries retain the historical defensive snapshot semantics.
    """


_digest = journal.digest
_unique_pairs = journal.unique_pairs


class LocalRoomStateStore:
    def __init__(self, directory: Path) -> None:
        self.path = directory / "runtime.json"
        self.wal_path = directory / "runtime.wal"
        self._lock_descriptor: int | None = None
        self._head: dict[str, Any] | None = None
        self._sequence = 0
        self._chain = ""
        self._offset = 0
        self._initialized = False
        self._repair_required = False
        self._directory_pending = False
        self._base_version = 2

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.path.parent / "runtime.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if sys.platform == "win32":
                import msvcrt

                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            os.close(descriptor)
            raise RecoveryError("Room directory is already owned by another server") from error
        self._lock_descriptor = descriptor

    def close(self) -> None:
        if self._lock_descriptor is not None:
            os.close(self._lock_descriptor)
            self._lock_descriptor = None

    def save(self, state: dict[str, Any]) -> None:
        snapshot = state if isinstance(state, SharedCheckpoint) else copy.deepcopy(state)
        if not self._initialized:
            self.load()
        if self._head is None:
            checksum = _digest(snapshot)
            atomic_write_json(
                self.path, {"schema_version": 2, "sha256": checksum, "state": snapshot}
            )
            self._head = snapshot
            self._base_version = 2
            self._chain = checksum
            self._initialized = True
            return
        try:
            operations = journal.changes(self._head, snapshot)
            if not operations:
                if self._repair_required:
                    self._append(b"")
                self._head = snapshot
                return
            payload = {"sequence": self._sequence + 1, "previous": self._chain, "patch": operations}
            checksum = journal.digest(payload)
            frame = journal.canonical({**payload, "sha256": checksum}) + b"\n"
            if len(frame) > journal.MAX_FRAME_BYTES:
                raise journal.JournalError("Checkpoint frame exceeds size limit")
        except (ValueError, TypeError, RecursionError) as error:
            raise RecoveryError("Cannot encode room checkpoint changes") from error
        self._upgrade_base()
        self._append(frame)
        # An acknowledged head only advances after the commit is durable.
        self._head = snapshot
        self._sequence += 1
        self._chain = checksum
        self._offset += len(frame)

    def _read_base(self) -> dict[str, Any]:
        document = journal.parse(self.path.read_bytes())
        if not isinstance(document, dict) or set(document) != {
            "schema_version",
            "sha256",
            "state",
        }:
            raise RecoveryError("Invalid checkpoint envelope")
        if type(document["schema_version"]) is not int or document["schema_version"] not in (1, 2):
            raise RecoveryError("Unsupported checkpoint version")
        if not isinstance(document["state"], dict) or document["sha256"] != _digest(
            document["state"]
        ):
            raise RecoveryError("Invalid checkpoint integrity")
        return document

    def _sync_directory(self) -> None:
        if os.name != "nt":
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)

    def _upgrade_base(self) -> None:
        if self._base_version == 2:
            return
        # Read the original base, not the folded in-memory head: existing WAL
        # frames must keep their original checksum anchor and application order.
        document = self._read_base()
        if document["schema_version"] == 1:
            document["schema_version"] = 2
            atomic_write_json(self.path, document)
        else:
            # A prior replace may have succeeded before directory fsync failed.
            self._sync_directory()
        self._base_version = 2

    def _append(self, frame: bytes) -> None:
        self._directory_pending |= not self.wal_path.exists()
        self._repair_required = True
        descriptor = os.open(
            self.wal_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600
        )
        try:
            # Also repairs a failed write/fsync or an incomplete crash tail.
            os.ftruncate(descriptor, self._offset)
            os.lseek(descriptor, self._offset, os.SEEK_SET)
            remaining = memoryview(frame)
            while remaining:
                written = os.write(descriptor, remaining)
                if written <= 0:
                    raise OSError("Room journal write made no progress")
                remaining = remaining[written:]
            os.fsync(descriptor)
            if self._directory_pending:
                self._sync_directory()
            self._directory_pending = False
            self._repair_required = False
        except BaseException:
            # Keep successful earlier commits, discard this unacknowledged one.
            # If rollback itself fails, the next append retries before writing.
            try:
                os.ftruncate(descriptor, self._offset)
                os.fsync(descriptor)
            except OSError:
                pass
            raise
        finally:
            os.close(descriptor)

    def load(self) -> dict[str, Any] | None:
        if not self.path.exists():
            if self.wal_path.exists() and self.wal_path.stat().st_size:
                raise RecoveryError("Room journal has no checkpoint base")
            self._head = None
            self._sequence = self._offset = 0
            self._chain = ""
            self._initialized = True
            return None
        try:
            document = self._read_base()
            state: dict[str, Any] = document["state"]
            sequence, chain, offset = 0, document["sha256"], 0
            if self.wal_path.exists():
                with self.wal_path.open("rb") as stream:
                    while line := stream.readline(journal.MAX_FRAME_BYTES + 1):
                        if len(line) > journal.MAX_FRAME_BYTES:
                            raise RecoveryError("Checkpoint frame exceeds size limit")
                        if not line.endswith(b"\n"):
                            break  # Only an incomplete final frame is recoverable.
                        frame = journal.parse(line)
                        if not isinstance(frame, dict) or set(frame) != {
                            "sequence",
                            "previous",
                            "patch",
                            "sha256",
                        }:
                            raise RecoveryError("Invalid checkpoint frame")
                        checksum = frame.pop("sha256")
                        if (
                            type(frame["sequence"]) is not int
                            or frame["sequence"] != sequence + 1
                            or frame["previous"] != chain
                            or checksum != journal.digest(frame)
                        ):
                            raise RecoveryError("Invalid checkpoint journal integrity")
                        journal.apply(state, frame["patch"])
                        sequence, chain = frame["sequence"], checksum
                        offset += len(line)
            # Do not expose mutable internal trees through load().
            owned = copy.deepcopy(state)
            self._head = state
            self._base_version = document["schema_version"]
            self._sequence, self._chain, self._offset = sequence, chain, offset
            self._repair_required = (
                self.wal_path.exists() and self.wal_path.stat().st_size != offset
            )
            self._initialized = True
            return owned
        except (OSError, ValueError, TypeError, RecursionError) as error:
            raise RecoveryError(f"Cannot restore room checkpoint: {self.path}") from error
