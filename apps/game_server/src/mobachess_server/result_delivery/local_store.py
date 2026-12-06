"""Atomic, idempotent local result archive and durable delivery outbox."""

import json
import math
import os
import re
import sys
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import UUID

from ..infrastructure.files import atomic_write_json
from .codec import result_from_dict
from .domain import FinalMatchResult

_METADATA = {
    "storage",
    "backend_confirmed",
    "delivery_status",
    "attempts",
    "next_attempt_at",
    "error_code",
}
_STATES = {"PENDING", "SENDING", "CONFIRMED", "BLOCKED"}


def safe_code(code: str) -> str:
    """Never persist exception messages, transport details or credentials."""
    return code if re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", code) else "DELIVERY_ERROR"


def _timestamp(value: object) -> float:
    if type(value) is not str:
        raise ValueError("Invalid outbox timestamp")
    parsed = datetime.fromisoformat(value)
    offset = parsed.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ValueError("Outbox timestamp must be UTC")
    return parsed.timestamp()


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("Duplicate local result field")
        data[key] = value
    return data


class LocalResultStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._lock = RLock()
        self._lock_descriptor: int | None = None

    def acquire(self) -> None:
        with self._lock:
            if self._lock_descriptor is not None:
                return
            self.directory.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(self.directory / "delivery.lock", os.O_RDWR | os.O_CREAT, 0o600)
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
                raise ValueError("Result directory is already owned by another server") from error
            self._lock_descriptor = descriptor

    def close(self) -> None:
        with self._lock:
            if self._lock_descriptor is not None:
                os.close(self._lock_descriptor)
                self._lock_descriptor = None

    def _path(self, match_id: str) -> Path:
        UUID(match_id)
        return self.directory / f"{match_id}.json"

    def _read(self, path: Path) -> tuple[dict[str, Any], FinalMatchResult]:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
        if type(data) is not dict:
            raise ValueError("Invalid local result document")
        result = result_from_dict(
            {key: value for key, value in data.items() if key not in _METADATA}
        )
        if path.stem != result.match_id:
            raise ValueError("Local result filename contradicts match_id")
        if data.get("storage") != "LOCAL_ONLY" or type(data.get("backend_confirmed")) is not bool:
            raise ValueError("Invalid local result storage metadata")
        if "delivery_status" in data:
            if not _METADATA <= data.keys():
                raise ValueError("Missing outbox metadata")
            if data["delivery_status"] not in _STATES:
                raise ValueError("Invalid outbox status")
            if type(data.get("attempts")) is not int or data["attempts"] < 0:
                raise ValueError("Invalid outbox attempts")
            if data.get("next_attempt_at") is not None:
                _timestamp(data["next_attempt_at"])
            if data.get("error_code") is not None and (
                type(data["error_code"]) is not str
                or safe_code(data["error_code"]) != data["error_code"]
            ):
                raise ValueError("Invalid outbox error code")
            if data["backend_confirmed"] != (data["delivery_status"] == "CONFIRMED"):
                raise ValueError("Contradictory outbox confirmation")
        elif data["backend_confirmed"] or (data.keys() & _METADATA) != {
            "storage",
            "backend_confirmed",
        }:
            raise ValueError("Invalid legacy result metadata")
        return data, result

    def save(self, result: FinalMatchResult) -> None:
        with self._lock:
            destination = self._path(result.match_id)
            # Validate before committing a document that recovery could not read.
            result_from_dict(asdict(result))
            if destination.exists():
                _, existing = self._read(destination)
                if existing != result:
                    raise ValueError("Conflicting local result for the same match_id")
                return
            atomic_write_json(
                destination,
                {
                    **asdict(result),
                    "storage": "LOCAL_ONLY",
                    "backend_confirmed": False,
                    "delivery_status": "PENDING",
                    "attempts": 0,
                    "next_attempt_at": None,
                    "error_code": None,
                },
            )

    def recover(self) -> None:
        with self._lock:
            for path in sorted(self.directory.glob("*.json")):
                data, result = self._read(path)
                legacy = "delivery_status" not in data
                incomplete = any(
                    value is None
                    for value in (
                        result.started_at,
                        result.clock_initial_ms,
                        result.rules_version,
                        result.catalog_version,
                        result.balance_version,
                        result.draft,
                    )
                )
                if legacy:
                    data.update(
                        delivery_status="BLOCKED" if incomplete else "PENDING",
                        attempts=0,
                        next_attempt_at=None,
                        error_code="LEGACY_INCOMPLETE" if incomplete else None,
                    )
                elif data["delivery_status"] == "SENDING":
                    data.update(delivery_status="PENDING", next_attempt_at=None)
                else:
                    continue
                atomic_write_json(path, data)

    def pending(self, now: float) -> tuple[FinalMatchResult, ...]:
        with self._lock:
            results = []
            for path in sorted(self.directory.glob("*.json")):
                data, result = self._read(path)
                if data.get("delivery_status") == "PENDING" and (
                    data.get("next_attempt_at") is None
                    or _timestamp(data["next_attempt_at"]) <= now
                ):
                    results.append(result)
            return tuple(results)

    def _update(self, match_id: str, **changes: Any) -> None:
        path = self._path(match_id)
        data, _ = self._read(path)
        data.update(changes)
        atomic_write_json(path, data)

    def begin(self, match_id: str) -> None:
        with self._lock:
            path = self._path(match_id)
            data, _ = self._read(path)
            if data.get("delivery_status") != "PENDING":
                raise ValueError("Result is not pending delivery")
            self._update(
                match_id,
                delivery_status="SENDING",
                attempts=data["attempts"] + 1,
                next_attempt_at=None,
            )

    def confirm(self, match_id: str) -> None:
        with self._lock:
            self._update(
                match_id,
                delivery_status="CONFIRMED",
                backend_confirmed=True,
                next_attempt_at=None,
                error_code=None,
            )

    def retry(self, match_id: str, code: str, delay: float) -> None:
        if not math.isfinite(delay) or delay < 0:
            raise ValueError("Invalid retry delay")
        with self._lock:
            due = datetime.fromtimestamp(time.time() + delay, UTC).isoformat()
            self._update(
                match_id,
                delivery_status="PENDING",
                backend_confirmed=False,
                next_attempt_at=due,
                error_code=safe_code(code),
            )

    def block(self, match_id: str, code: str) -> None:
        with self._lock:
            self._update(
                match_id,
                delivery_status="BLOCKED",
                backend_confirmed=False,
                next_attempt_at=None,
                error_code=safe_code(code),
            )

    def status(self, match_id: str) -> str:
        with self._lock:
            path = self._path(match_id)
            if not path.exists():
                return "LOCAL_ONLY"
            data, _ = self._read(path)
            return str(data.get("delivery_status", "LOCAL_ONLY"))

    def attempts(self, match_id: str) -> int:
        with self._lock:
            data, _ = self._read(self._path(match_id))
            return int(data.get("attempts", 0))
