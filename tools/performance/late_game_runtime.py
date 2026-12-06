"""Изолированный замер настоящих Runtime.handle/GetTargets и восстановления.

Запуск из корня игрового сервера:
    .venv/Scripts/python.exe tools/performance/late_game_runtime.py --turns 300 --replay-check
Все файлы создаются в TemporaryDirectory; живые комнаты и БД не используются.
"""

import argparse
import asyncio
import json
import statistics
import tempfile
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from mobachess_core.core.game import Game
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, Position, Side
from mobachess_server.connection.admission import Principal
from mobachess_server.connection.protocol import Envelope
from mobachess_server.connection.session import Connection
from mobachess_server.recovery.store import LocalRoomStateStore
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.room.models import Room
from mobachess_server.room.runtime import Runtime
from mobachess_server.settings import Settings


async def benchmark(turns: int, queries: int, replay_check: bool) -> dict:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        now = [0]
        config = Settings(
            local_mode=True,
            game_setup="ordinary",
            seconds=86400,
            result_directory=path / "results",
            room_directory=path / "rooms",
            draft_directory=path / "drafts",
        )
        runtime = Runtime(config, LocalResultStore(config.result_directory), clock=lambda: now[0])
        game = Game.from_pieces(
            (
                Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
                Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
                Piece(3, Side.WHITE, Body.KNIGHT, Position(2, 2)),
                Piece(4, Side.BLACK, Body.KNIGHT, Position(5, 5)),
            ),
            clock=lambda: now[0],
            seconds=86400,
            castling_rights=frozenset(),
        )
        room = Room(str(uuid4()), "white", "black", game, replay=ReplayRecorder.begin(game))
        runtime.rooms[room.id] = room
        runtime.player_rooms = {"white": room.id, "black": room.id}
        for owner in ("white", "black"):
            runtime.connections[owner] = Connection(Principal(owner), None, asyncio.Queue())
        rows = []
        for age in (0, turns):
            if age:
                for _ in range(turns):
                    side = game.snapshot().active
                    piece_id = 3 if side is Side.WHITE else 4
                    piece = next(p for p in game.snapshot().pieces if p.id == piece_id)
                    homes = (
                        (Position(2, 2), Position(3, 0))
                        if side is Side.WHITE
                        else (Position(5, 5), Position(4, 7))
                    )
                    target = homes[1] if piece.position == homes[0] else homes[0]
                    assert runtime._record_game(
                        room, ReplayCommand("MOVE", side, piece_id, target)
                    ).accepted
                    assert runtime._record_game(room, ReplayCommand("END_TURN", side)).accepted
            assert await runtime._persist()
            values = []
            for sample in range(queries + 3):
                now[0] += 200_000_000
                side = game.snapshot().active
                owner = "white" if side is Side.WHITE else "black"
                request = Envelope(
                    protocol_version=1,
                    type="GetTargets",
                    request_id=str(uuid4()),
                    match_id=room.id,
                    expected_version=game.snapshot().version,
                    payload={"piece_id": 3 if side is Side.WHITE else 4},
                )
                start = perf_counter()
                await runtime.handle(runtime.connections[owner], request)
                elapsed = (perf_counter() - start) * 1000
                replies = []
                for connection in runtime.connections.values():
                    while not connection.outgoing.empty():
                        replies.append(connection.outgoing.get_nowait())
                assert any(
                    e["type"] == "Targets" and e.get("request_id") == request.request_id
                    for e in replies
                )
                assert not runtime.recovery_pending
                if sample >= 3:
                    values.append(elapsed)
            row = {
                "turns_played": age,
                "events": len(game.snapshot().events),
                "get_targets_median_ms": round(statistics.median(values), 2),
                "get_targets_max_ms": round(max(values), 2),
                "wal_kb": round(runtime.room_store.wal_path.stat().st_size / 1024, 1),
            }
            rows.append(row)
            print(json.dumps(row), flush=True)
        before = game.snapshot()
        document = LocalRoomStateStore(config.room_directory).load()
        assert document is not None
        now[0] = 0
        recovered = Runtime(config, LocalResultStore(config.result_directory), clock=lambda: now[0])
        await recovered.restore()
        assert recovered.rooms[room.id].game.snapshot() == before
        if replay_check:
            replayed = replay(recovered.rooms[room.id].replay.export_state())
            assert replayed.snapshot() == before
        result = {"samples": rows, "recovery_exact": True, "replay_exact": replay_check}
        print(json.dumps(result), flush=True)
        runtime.room_store.close()
        recovered.room_store.close()
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--turns", type=int, default=300)
    parser.add_argument("--queries", type=int, default=20)
    parser.add_argument("--replay-check", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.turns <= 5000 or not 1 <= args.queries <= 1000:
        parser.error("turns must be 1..5000 and queries 1..1000")
    asyncio.run(benchmark(args.turns, args.queries, args.replay_check))
