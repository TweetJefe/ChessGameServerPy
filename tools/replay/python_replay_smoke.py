"""Два настоящих Python WSS-клиента, внешний restart gate и независимый offline CLI replay."""

import argparse
import hashlib
import json
import ssl
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from mobachess_server.recovery.store import LocalRoomStateStore
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[2]
CASTS = {
    1: (3, "DISPLACE", (1, 3), (2, 3), False),
    2: (7, "sunwukong.shapeshift", None, None, False),
    3: (3, "COPY_SPELL", (5, 6), None, False),
    4: (6, "BOX", (6, 5), None, False),
    5: (3, "sunwukong.shapeshift", None, None, True),
    6: (6, "ILLUSION", (7, 6), (3, 6), False),
    7: (4, "strix.rewind", (3, 3), None, False),
    8: (7, "sunwukong.clone", (6, 5), None, False),
    9: (5, "shiva.rebirth", None, None, False),
    11: (5, "shiva.lotus", (4, 5), None, False),
    13: (4, "strix.timeSkip", None, None, False),
}
MOVES = {
    1: (1, 1, 0),
    2: (2, 7, 6),
    3: (4, 3, 3),
    4: (2, 6, 7),
    5: (1, 0, 0),
    7: (5, 3, 6),
    8: (2, 7, 6),
    9: (1, 1, 0),
    10: (2, 7, 5),
    11: (5, 3, 7),
    12: (2, 7, 6),
    13: (5, 3, 6),
}


def square(value: tuple[int, int]) -> dict[str, int]:
    return {"row": value[0], "column": value[1]}


def digest(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def confirmed(message: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in message["payload"].items() if k != "clock"}


class Peer:
    def __init__(self, url: str, ca: Path, ticket: str):
        self.url, self.context, self.ticket = (
            url,
            ssl.create_default_context(cafile=str(ca)),
            ticket,
        )
        self.socket: Any = None
        self.view: dict[str, Any] = {}
        self.match: str | None = None

    def connect(self) -> None:
        if self.socket is not None:
            self.socket.close()
        self.socket = connect(self.url, ssl=self.context, open_timeout=10)
        self.socket.send(
            json.dumps(
                {
                    "protocol_version": 1,
                    "type": "Authenticate",
                    "request_id": str(uuid4()),
                    "payload": {"ticket": self.ticket},
                }
            )
        )
        self.until("Authenticated")

    def send(
        self,
        kind: str,
        payload: dict[str, Any] | None = None,
        request: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        request = request or {
            "protocol_version": 1,
            "type": kind,
            "request_id": str(uuid4()),
            "payload": payload or {},
            **({"match_id": self.match} if self.match else {}),
            **({"expected_version": self.view["state_version"]} if self.view else {}),
        }
        self.socket.send(json.dumps(request))
        return request

    def until(
        self, kind: str, request_id: str | None = None, version: int | None = None
    ) -> dict[str, Any]:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            message = json.loads(self.socket.recv(timeout=max(0.1, deadline - time.monotonic())))
            assert message["type"] not in ("Error", "ProtocolError"), message
            if (
                message["type"] == kind
                and (request_id is None or message.get("request_id") == request_id)
                and (version is None or message.get("state_version", 0) >= version)
            ):
                return message
        raise AssertionError(f"Timed out: {kind}")

    def snapshot(self, version: int) -> dict[str, Any]:
        self.view = self.until("Snapshot", version=version)
        assert self.match == self.view["match_id"]
        return self.view

    def resume(self) -> None:
        before = self.view
        self.connect()
        request = self.send("ResumeMatch")
        assert self.until("CommandResult", request["request_id"])["payload"]["accepted"]
        after = self.snapshot(before["state_version"])
        assert after["state_version"] == before["state_version"]
        assert confirmed(before) == confirmed(after)

    def close(self) -> None:
        if self.socket is not None:
            self.socket.close()


def run_cli(*arguments: str) -> dict[str, Any]:
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools/replay/replay_match.py"), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="wss://localhost:8765/ws")
    parser.add_argument("--ca-file", type=Path, required=True)
    parser.add_argument("--room-directory", type=Path, required=True)
    parser.add_argument("--signal-directory", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    signals = args.signal_directory.resolve()
    signals.mkdir(parents=True, exist_ok=True)
    ready, resume = signals / "ready.json", signals / "resume.signal"
    assert not ready.exists() and not resume.exists(), "Use a fresh signal directory"
    a, b = Peer(args.url, args.ca_file, "alice-local"), Peer(args.url, args.ca_file, "bob-local")
    try:
        a.connect()
        b.connect()
        a.send("QueueJoin", {"mode": "MOBA"})
        b.send("QueueJoin", {"mode": "MOBA"})
        for peer in (a, b):
            peer.match = peer.until("MatchFound")["match_id"]
            peer.snapshot(1)
        assert a.match == b.match
        match = a.match
        white, black = (a, b) if a.view["payload"]["viewer_side"] == "WHITE" else (b, a)

        def room() -> dict[str, Any]:
            runtime = LocalRoomStateStore(args.room_directory).load()
            assert runtime is not None
            return next(r for r in runtime["rooms"] if r["id"] == match)

        def cast_count() -> int:
            return sum(e["command"]["kind"] == "CAST" for e in room()["replay"]["entries"])

        def sync(version: int) -> None:
            for peer in (a, b):
                peer.snapshot(version)
                assert peer.view["state_version"] == version
                payload = peer.view["payload"]
                assert all(
                    e.get("effect_type") != "positionHistory.frame" for e in payload["events"]
                )
                assert all(
                    not any(
                        "random" in k.lower() or "seed" in k.lower() for k in e["effect_attributes"]
                    )
                    for e in payload["events"]
                )

        saved: tuple[Peer, dict[str, Any], dict[str, Any]] | None = None

        def act(peer: Peer, kind: str, payload: dict[str, Any] | None = None) -> None:
            nonlocal saved
            version = peer.view["state_version"]
            before_casts = cast_count() if kind == "CastAbility" else None
            request = peer.send(kind, payload)
            receipt = peer.until("CommandResult", request["request_id"])
            assert receipt["payload"]["accepted"], receipt
            sync(version + 1)
            if kind == "CastAbility":
                count = cast_count()
                assert count == before_casts + 1
                before = confirmed(peer.view)
                peer.send(kind, request=request)
                assert peer.until("CommandResult", request["request_id"]) == receipt
                sync(version + 1)
                assert confirmed(peer.view) == before
                assert cast_count() == count
                if payload["ability_id"] == "ILLUSION":
                    saved = peer, request, receipt

        def play(turn: int) -> None:
            peer = white if turn % 2 else black
            assert peer.view["payload"]["turn_number"] == turn
            if turn == 9:
                actor, row, column = MOVES[turn]
                act(peer, "MovePiece", {"piece_id": actor, "destination": square((row, column))})
            if turn in CASTS:
                actor, ability, target, destination, borrowed = CASTS[turn]
                payload = {"piece_id": actor, "ability_id": ability, "borrowed": borrowed}
                if target is not None:
                    payload["target"] = square(target)
                if destination is not None:
                    payload["destination"] = square(destination)
                act(peer, "CastAbility", payload)
            if turn == 6:
                return
            if turn != 9:
                actor, row, column = MOVES[turn]
                act(peer, "MovePiece", {"piece_id": actor, "destination": square((row, column))})
            act(peer, "EndTurn")

        for turn in range(1, 7):
            play(turn)
        assert a.view["state_version"] == 17 and a.view["payload"]["turn_number"] == 7
        hidden = white.view["payload"]
        group = [p for p in hidden["pieces"] if p["hero_id"] == "CLOWNGANGER"]
        assert len(group) == 2 and all(1_000_000_000 <= p["id"] <= 1_900_000_000 for p in group)
        assert hidden["final"]["illusions"] == []
        assert saved is not None
        origin_hash = room()["replay"]["origin_hash"]
        manifest = {
            "match_id": match,
            "state_version": 17,
            "turn_number": 7,
            "request_id": saved[1]["request_id"],
            "casts": cast_count(),
        }
        temporary = signals / "ready.tmp"
        temporary.write_text(json.dumps(manifest), encoding="utf-8")
        temporary.replace(ready)
        print("PYTHON_REPLAY_SMOKE_READY " + json.dumps(manifest), flush=True)
        deadline = time.monotonic() + args.timeout
        while not resume.exists():
            assert time.monotonic() < deadline, "Timed out waiting for resume.signal"
            time.sleep(0.1)
        a.resume()
        b.resume()
        assert room()["replay"]["origin_hash"] == origin_hash
        peer, request, receipt = saved
        before, count = confirmed(peer.view), cast_count()
        peer.send("CastAbility", request=request)
        assert peer.until("CommandResult", request["request_id"]) == receipt
        sync(17)
        assert confirmed(peer.view) == before and cast_count() == count
        for turn in range(7, 14):
            play(turn)
        assert a.view["state_version"] == 36
        assert a.view["payload"]["turn_number"] == 15
        assert len(a.view["payload"]["pieces"]) == 10
        assert a.view["payload"]["economy"]["white_halves"] == 6
        assert a.view["payload"]["economy"]["black_halves"] == 2
        assert cast_count() == 11
        # Атомарный snapshot файла даёт независимую пару replay+authoritative GameState.
        frozen = signals / "checkpoint"
        frozen.mkdir()
        (frozen / "runtime.json").write_bytes((args.room_directory / "runtime.json").read_bytes())
        runtime = LocalRoomStateStore(frozen).load()
        stored = next(r for r in runtime["rooms"] if r["id"] == match)
        document = stored["replay"]
        exported, snapshot = signals / "standalone.replay.json", signals / "final-state.json"
        summary = run_cli(
            "--room-directory",
            str(frozen),
            "--match-id",
            match,
            "--export",
            str(exported),
            "--snapshot",
            str(snapshot),
        )
        assert summary["state_version"] == 36 and summary["turn_number"] == 15
        assert json.loads(exported.read_text(encoding="utf-8")) == document
        assert json.loads(snapshot.read_text(encoding="utf-8")) == stored["game"]
        entries = document["entries"]
        cursors = {0, len(entries) // 2, len(entries)}
        for ability in ("ILLUSION", "sunwukong.shapeshift"):
            cursors.add(
                next(
                    i + 1
                    for i, entry in enumerate(entries)
                    if entry["command"]["ability_id"] == ability
                )
            )
        for cursor in sorted(cursors):
            output = signals / "seek-state.json"
            seek = run_cli(
                "--replay-file", str(exported), "--through", str(cursor), "--snapshot", str(output)
            )
            expected_hash = (
                document["origin_hash"]
                if cursor == 0
                else document["entries"][cursor - 1]["after_hash"]
            )
            assert digest(json.loads(output.read_text(encoding="utf-8"))) == expected_hash
            assert seek["verified_steps"] == cursor
        result = {
            **summary,
            "match_id": match,
            "cast_entries": 11,
            "seek_cursors_checked": len(cursors),
            "restart_receipt_deduplicated": True,
        }
        (signals / "passed.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print("PYTHON_REPLAY_WSS_SMOKE_PASSED " + json.dumps(result), flush=True)
    finally:
        a.close()
        b.close()


if __name__ == "__main__":
    main()
