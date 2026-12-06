"""Локальная атомарная запись полного состояния одного процесса сервера."""

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

from ..infrastructure.files import atomic_write_json


class RecoveryError(ValueError):
    pass


def _digest(state: dict[str, Any]) -> str:
    data = json.dumps(state, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RecoveryError("Duplicate checkpoint field")
        result[key] = value
    return result


class LocalRoomStateStore:
    def __init__(self, directory: Path) -> None:
        self.path = directory / "runtime.json"
        self._lock_descriptor: int | None = None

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
        atomic_write_json(
            self.path, {"schema_version": 1, "sha256": _digest(state), "state": state}
        )

    def load(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        try:
            document = json.loads(
                self.path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs
            )
            if not isinstance(document, dict) or set(document) != {
                "schema_version",
                "sha256",
                "state",
            }:
                raise RecoveryError("Invalid checkpoint envelope")
            if type(document["schema_version"]) is not int or document["schema_version"] != 1:
                raise RecoveryError("Unsupported checkpoint version")
            state = document["state"]
            if not isinstance(state, dict) or document["sha256"] != _digest(state):
                raise RecoveryError("Invalid checkpoint integrity")
            return state
        except (OSError, ValueError, TypeError) as error:
            raise RecoveryError(f"Cannot restore room checkpoint: {self.path}") from error
