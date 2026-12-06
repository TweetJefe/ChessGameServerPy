"""Проверить и воспроизвести Python-партию локально, без изменения живой комнаты."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

from mobachess_core.persistence.codec import encode_value
from mobachess_core.replay.engine import replay
from mobachess_server.infrastructure.files import atomic_write_json
from mobachess_server.recovery.store import LocalRoomStateStore


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def read_replay(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    if len(raw) > 128 * 1024 * 1024:
        raise ValueError("Replay file exceeds 128 MiB")
    result = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(result, dict):
        raise ValueError("Expected replay object")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--room-directory", type=Path, help="Каталог с runtime.json и runtime.wal")
    source.add_argument("--replay-file", type=Path, help="Отдельный файл replay")
    parser.add_argument("--match-id", help="ID комнаты; необязателен при единственной партии")
    parser.add_argument(
        "--through", type=int, help="Число шагов для воспроизведения; 0 — исходная позиция"
    )
    parser.add_argument("--export", type=Path, help="Экспортировать полный журнал в отдельный JSON")
    parser.add_argument("--snapshot", type=Path, help="Записать полное состояние выбранного шага")
    args = parser.parse_args(argv)
    try:
        input_path = args.replay_file or args.room_directory / "runtime.json"
        outputs = [p.resolve() for p in (args.export, args.snapshot) if p is not None]
        inputs = {input_path.resolve()}
        if args.room_directory is not None:
            inputs.add((args.room_directory / "runtime.wal").resolve())
        if len(set(outputs)) != len(outputs) or inputs.intersection(outputs):
            raise ValueError("Output must not overwrite input or another output")
        match_id = args.match_id
        if args.replay_file is not None:
            if match_id is not None:
                raise ValueError("--match-id only applies to --room-directory")
            document = read_replay(args.replay_file)
        else:
            runtime = LocalRoomStateStore(args.room_directory).load()
            if runtime is None:
                raise ValueError("No saved rooms")
            if match_id is not None:
                UUID(match_id)
            candidates = [
                r
                for r in runtime["rooms"]
                if r["game"] is not None and (match_id is None or r["id"] == match_id)
            ]
            if len(candidates) != 1:
                raise ValueError("Select one saved game using --match-id")
            room = candidates[0]
            match_id = room["id"]
            document = room.get("replay")
            if not isinstance(document, dict):
                raise ValueError(
                    "This checkpoint predates command recording; no replay is available"
                )
        game = replay(document, through=args.through)
        if args.export is not None:
            atomic_write_json(args.export, document)
        if args.snapshot is not None:
            atomic_write_json(args.snapshot, encode_value(game.export_state()))
        state = game.snapshot()
        print(
            json.dumps(
                {
                    "match_id": match_id,
                    "origin_kind": document["origin_kind"],
                    "verified_steps": len(document["entries"])
                    if args.through is None
                    else args.through,
                    "recorded_steps": len(document["entries"]),
                    "state_version": state.version,
                    "turn_number": state.turn_number,
                    "outcome": {
                        "finished": state.outcome.finished,
                        "reason": state.outcome.reason,
                        "winner": state.outcome.winner.value if state.outcome.winner else None,
                    },
                },
                ensure_ascii=False,
            )
        )
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Replay verification failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
