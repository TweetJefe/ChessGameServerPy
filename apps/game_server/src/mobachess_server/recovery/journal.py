"""Bounded JSON journal records and structural checkpoint deltas."""

import hashlib
import json
from typing import Any

MAX_FRAME_BYTES = 64 * 1024 * 1024
MAX_OPERATIONS = 100_000
MAX_DEPTH = 128


class JournalError(ValueError):
    pass


def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise JournalError("Duplicate checkpoint field")
        result[key] = value
    return result


def reject_constant(value: str) -> Any:
    raise JournalError(f"Invalid JSON constant: {value}")


def parse(data: bytes | str) -> Any:
    return json.loads(data, object_pairs_hook=unique_pairs, parse_constant=reject_constant)


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def changes(previous: Any, current: Any) -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []

    def emit(operation: dict[str, Any]) -> None:
        if len(operations) >= MAX_OPERATIONS:
            raise JournalError("Too many checkpoint changes")
        operations.append(operation)

    def visit(old: Any, new: Any, path: list[str | int]) -> None:
        if old is new:
            return
        if len(path) > MAX_DEPTH:
            raise JournalError("Checkpoint is too deeply nested")
        if isinstance(old, dict) and isinstance(new, dict):
            for key in old:
                if key not in new:
                    emit({"op": "remove", "path": [*path, key]})
            for key, value in new.items():
                if not isinstance(key, str):
                    raise JournalError("Checkpoint keys must be strings")
                if key in old:
                    visit(old[key], value, [*path, key])
                else:
                    emit({"op": "set", "path": [*path, key], "value": value})
        elif isinstance(old, list) and isinstance(new, list):
            # Shared entries are skipped in O(1), including histories within
            # changed room dictionaries. Only appended/replaced values are encoded.
            common = min(len(old), len(new))
            for index in range(common):
                visit(old[index], new[index], [*path, index])
            if len(old) != len(new):
                emit({"op": "tail", "path": path, "start": common, "value": new[common:]})
        elif type(old) is not type(new) or old != new:
            emit({"op": "set", "path": path, "value": new})

    visit(previous, current, [])
    return operations


def apply(state: dict[str, Any], operations: Any) -> None:
    if not isinstance(operations, list) or len(operations) > MAX_OPERATIONS:
        raise JournalError("Invalid checkpoint operations")
    for operation in operations:
        if not isinstance(operation, dict):
            raise JournalError("Invalid checkpoint operation")
        kind = operation.get("op")
        fields = (
            {"op", "path", "start", "value"}
            if kind == "tail"
            else ({"op", "path"} if kind == "remove" else {"op", "path", "value"})
        )
        if kind not in {"set", "remove", "tail"} or set(operation) != fields:
            raise JournalError("Invalid checkpoint operation fields")
        path = operation["path"]
        if not isinstance(path, list) or len(path) > MAX_DEPTH:
            raise JournalError("Invalid checkpoint path")
        target: Any = state
        for key in path[:-1] if kind != "tail" else path:
            target = child(target, key)
        if kind == "tail":
            start = operation["start"]
            if (
                not isinstance(target, list)
                or type(start) is not int
                or not 0 <= start <= len(target)
                or not isinstance(operation["value"], list)
            ):
                raise JournalError("Invalid checkpoint tail")
            target[start:] = operation["value"]
        else:
            if not path:
                raise JournalError("Invalid checkpoint dictionary path")
            key = path[-1]
            if isinstance(target, list) and type(key) is int and 0 <= key < len(target):
                if kind != "set":
                    raise JournalError("List removal requires a tail operation")
                target[key] = operation["value"]
            elif isinstance(target, dict) and isinstance(key, str):
                if kind == "remove":
                    if key not in target:
                        raise JournalError("Missing checkpoint field")
                    del target[key]
                else:
                    target[key] = operation["value"]
            else:
                raise JournalError("Invalid checkpoint dictionary path")


def child(target: Any, key: Any) -> Any:
    if isinstance(target, dict) and isinstance(key, str) and key in target:
        return target[key]
    if isinstance(target, list) and type(key) is int and 0 <= key < len(target):
        return target[key]
    raise JournalError("Checkpoint path escapes its container")
