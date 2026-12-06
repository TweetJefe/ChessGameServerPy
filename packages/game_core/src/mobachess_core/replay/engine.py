"""Native command replay with exact clock observations and full-state verification.

Recorder operations belong under the aggregate owner's lock. Startup validation never
executes commands. Offline replay returns a game whose clock is frozen at the cursor.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

from mobachess_core.core.game import Game
from mobachess_core.persistence.codec import decode_value, encode_value
from mobachess_core.persistence.incremental import StateEncoder
from mobachess_core.persistence.recovery import GameState
from mobachess_core.rules.chess import PROMOTIONS
from mobachess_core.state.models import ActionResult, Body, Position, Side

FORMAT = "mobachess-native-replay"
VERSION = 1
ITEM_KINDS = frozenset(("BUY_ITEM", "USE_ITEM", "DESTROY_SIGHT"))
KINDS = frozenset(("TICK", "MOVE", "CAST", "END_TURN", "RESIGN")) | ITEM_KINDS
ORIGINS = frozenset(("NEW_MATCH", "RECOVERED_CHECKPOINT", "DRAFT_COMPLETED"))
MAX_ENTRIES = 1_000_000
_COMMAND_FIELDS = frozenset(
    ("kind", "side", "piece_id", "target", "destination", "promotion", "ability_id", "borrowed")
)
_ENTRY_FIELDS = frozenset(
    (
        "command",
        "clock_reads",
        "accepted",
        "code",
        "before_hash",
        "after_hash",
        "before_version",
        "after_version",
    )
)
_DOCUMENT_FIELDS = frozenset(
    ("format", "version", "origin_kind", "origin", "origin_hash", "entries")
)


class ReplayError(ValueError):
    """Malformed or discontinuous replay data."""


class ReplayMismatch(ReplayError):
    """A command's observed behavior differs from its stored observation."""

    def __init__(self, step: int, message: str) -> None:
        self.step = step
        super().__init__(f"Replay step {step}: {message}")


def _integer(value: object, minimum: int = 0) -> bool:
    return type(value) is int and minimum <= value < (1 << 63)


def _square(value: object) -> bool:
    return (
        type(value) is Position
        and type(value.row) is int
        and type(value.column) is int
        and 0 <= value.row < 8
        and 0 <= value.column < 8
    )


@dataclass(frozen=True)
class ReplayCommand:
    kind: str
    side: Side | None = None
    piece_id: int | None = None
    target: Position | None = None
    destination: Position | None = None
    promotion: Body | None = None
    ability_id: str | None = None
    borrowed: bool = False
    item_id: str | None = None
    slot: int | None = None

    def __post_init__(self) -> None:
        if type(self.kind) is not str or self.kind not in KINDS or type(self.borrowed) is not bool:
            raise ReplayError("Invalid replay command kind or borrowed flag")
        if (
            self.target is not None
            and not _square(self.target)
            or self.destination is not None
            and not _square(self.destination)
        ):
            raise ReplayError("Invalid replay command square")
        if self.kind not in ITEM_KINDS and (self.item_id is not None or self.slot is not None):
            raise ReplayError("Item fields on a legacy replay command")
        if self.kind in ITEM_KINDS:
            valid = (
                isinstance(self.side, Side)
                and _integer(self.piece_id, 1)
                and self.destination is None
                and self.promotion is None
                and self.ability_id is None
                and not self.borrowed
            )
            if self.kind == "BUY_ITEM":
                valid = valid and (
                    type(self.item_id) is str
                    and 0 < len(self.item_id) <= 64
                    and self.slot is None
                    and self.target is None
                )
            elif self.kind == "USE_ITEM":
                valid = (
                    valid and self.item_id is None and type(self.slot) is int and 0 <= self.slot < 3
                )
            else:
                valid = (
                    valid and self.item_id is None and self.slot is None and self.target is not None
                )
        elif self.kind == "TICK":
            valid = (
                self.side is None
                and self.piece_id is None
                and self.target is None
                and self.destination is None
                and self.promotion is None
                and self.ability_id is None
                and not self.borrowed
            )
        elif self.kind in ("END_TURN", "RESIGN"):
            valid = (
                isinstance(self.side, Side)
                and self.piece_id is None
                and self.target is None
                and self.destination is None
                and self.promotion is None
                and self.ability_id is None
                and not self.borrowed
            )
        elif self.kind == "MOVE":
            valid = (
                isinstance(self.side, Side)
                and _integer(self.piece_id, 1)
                and self.target is not None
                and self.destination is None
                and self.promotion in (None, *PROMOTIONS)
                and (self.promotion is None or isinstance(self.promotion, Body))
                and self.ability_id is None
                and not self.borrowed
            )
        else:
            valid = (
                isinstance(self.side, Side)
                and _integer(self.piece_id, 1)
                and self.promotion is None
                and type(self.ability_id) is str
                and 0 < len(self.ability_id) <= 128
            )
        if not valid:
            raise ReplayError("Invalid replay command fields")

    def document(self) -> dict[str, object]:
        def square(value: Position | None) -> object:
            return None if value is None else {"row": value.row, "column": value.column}

        result: dict[str, object] = {
            "kind": self.kind,
            "side": self.side.value if self.side else None,
            "piece_id": self.piece_id,
            "target": square(self.target),
            "destination": square(self.destination),
            "promotion": self.promotion.value if self.promotion else None,
            "ability_id": self.ability_id,
            "borrowed": self.borrowed,
        }
        if self.kind in ITEM_KINDS:
            result.update(item_id=self.item_id, slot=self.slot)
        return result

    @classmethod
    def from_document(cls, data: object) -> "ReplayCommand":
        if type(data) is not dict or set(data) != (
            _COMMAND_FIELDS | {"item_id", "slot"}
            if type(data.get("kind")) is str and data["kind"] in ITEM_KINDS
            else _COMMAND_FIELDS
        ):
            raise ReplayError("Invalid replay command document")

        def square(value: object) -> Position | None:
            if value is None:
                return None
            if type(value) is not dict or set(value) != {"row", "column"}:
                raise ReplayError("Invalid replay square document")
            result = Position(value["row"], value["column"])
            if not _square(result):
                raise ReplayError("Invalid replay square coordinates")
            return result

        try:
            if (
                data["side"] is not None
                and type(data["side"]) is not str
                or data["promotion"] is not None
                and type(data["promotion"]) is not str
            ):
                raise ReplayError("Invalid replay enum representation")
            return cls(
                data["kind"],
                None if data["side"] is None else Side(data["side"]),
                data["piece_id"],
                square(data["target"]),
                square(data["destination"]),
                None if data["promotion"] is None else Body(data["promotion"]),
                data["ability_id"],
                data["borrowed"],
                data.get("item_id"),
                data.get("slot"),
            )
        except (TypeError, ValueError) as error:
            raise ReplayError("Invalid replay command document") from error


@dataclass(frozen=True)
class _Entry:
    command: ReplayCommand
    clock_reads: tuple[int, ...]
    accepted: bool
    code: str
    before_hash: str
    after_hash: str
    before_version: int
    after_version: int

    def document(self) -> dict[str, object]:
        return {
            "command": self.command.document(),
            "clock_reads": list(self.clock_reads),
            "accepted": self.accepted,
            "code": self.code,
            "before_hash": self.before_hash,
            "after_hash": self.after_hash,
            "before_version": self.before_version,
            "after_version": self.after_version,
        }


def game_state_hash(state: GameState) -> str:
    encoded = json.dumps(
        encode_value(state), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _hash(value: object) -> bool:
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None


def _dispatch(game: Game, command: ReplayCommand) -> ActionResult:
    if command.kind == "TICK":
        game.tick()
        return ActionResult(True, "SUCCESS")
    assert command.side is not None
    if command.kind == "MOVE":
        assert command.piece_id is not None and command.target is not None
        return game.move(command.side, command.piece_id, command.target, command.promotion)
    if command.kind == "CAST":
        assert command.piece_id is not None and command.ability_id is not None
        return game.cast(
            command.side,
            command.piece_id,
            command.ability_id,
            command.target,
            command.destination,
            command.borrowed,
        )
    if command.kind == "BUY_ITEM":
        assert command.piece_id is not None and command.item_id is not None
        return game.buy_item(command.side, command.piece_id, command.item_id)
    if command.kind == "USE_ITEM":
        assert command.piece_id is not None and command.slot is not None
        return game.use_item(command.side, command.piece_id, command.slot, command.target)
    if command.kind == "DESTROY_SIGHT":
        assert command.piece_id is not None and command.target is not None
        return game.destroy_sight(command.side, command.piece_id, command.target)
    if command.kind == "END_TURN":
        return game.end_turn(command.side)
    return game.resign(command.side)


def _cursor(entries: tuple[_Entry, ...]) -> int:
    return next((entry.clock_reads[-1] for entry in reversed(entries) if entry.clock_reads), 0)


def _parse(document: object) -> tuple[GameState, str, tuple[_Entry, ...]]:
    if (
        type(document) is not dict
        or set(document) != _DOCUMENT_FIELDS
        or document["format"] != FORMAT
        or type(document["version"]) is not int
        or document["version"] != VERSION
    ):
        raise ReplayError("Unsupported native replay format")
    if (
        type(document["origin_kind"]) is not str
        or document["origin_kind"] not in ORIGINS
        or not _hash(document["origin_hash"])
    ):
        raise ReplayError("Invalid replay origin metadata")
    try:
        origin = decode_value(document["origin"])
        if not isinstance(origin, GameState):
            raise ReplayError("Replay origin is not a full GameState")
        Game.restore_state(origin, clock=lambda: 0)
    except (ValueError, TypeError, KeyError) as error:
        raise ReplayError("Invalid replay origin state") from error
    if game_state_hash(origin) != document["origin_hash"]:
        raise ReplayError("Replay origin hash differs")
    raw_entries = document["entries"]
    if type(raw_entries) is not list or len(raw_entries) > MAX_ENTRIES:
        raise ReplayError("Invalid replay entries")
    head, version, cursor = document["origin_hash"], origin.snapshot.version, 0
    entries = []
    for step, raw in enumerate(raw_entries, 1):
        if type(raw) is not dict or set(raw) != _ENTRY_FIELDS:
            raise ReplayError(f"Invalid replay entry fields at step {step}")
        command = ReplayCommand.from_document(raw["command"])
        reads = raw["clock_reads"]
        if (
            type(reads) is not list
            or len(reads) > 1024
            or any(not _integer(read) for read in reads)
        ):
            raise ReplayError(f"Invalid clock observations at step {step}")
        for read in reads:
            if read < cursor:
                raise ReplayError(f"Clock observations went backwards at step {step}")
            cursor = read
        if (
            type(raw["accepted"]) is not bool
            or type(raw["code"]) is not str
            or not 0 < len(raw["code"]) <= 128
            or raw["accepted"] != (raw["code"] == "SUCCESS")
        ):
            raise ReplayError(f"Invalid replay action result at step {step}")
        if (
            not _hash(raw["before_hash"])
            or not _hash(raw["after_hash"])
            or not _integer(raw["before_version"], 1)
            or not _integer(raw["after_version"], 1)
            or raw["after_version"] < raw["before_version"]
        ):
            raise ReplayError(f"Invalid replay hashes or versions at step {step}")
        if raw["before_hash"] != head or raw["before_version"] != version:
            raise ReplayError(f"Broken replay hash chain at step {step}")
        if command.kind == "TICK" and (not raw["accepted"] or raw["code"] != "SUCCESS"):
            raise ReplayError(f"Invalid normalized tick result at step {step}")
        entries.append(
            _Entry(
                command,
                tuple(reads),
                raw["accepted"],
                raw["code"],
                raw["before_hash"],
                raw["after_hash"],
                raw["before_version"],
                raw["after_version"],
            )
        )
        head, version = raw["after_hash"], raw["after_version"]
    return origin, document["origin_kind"], tuple(entries)


class ReplayRecorder:
    def __init__(
        self,
        origin: GameState,
        origin_kind: str,
        entries: tuple[_Entry, ...],
        epoch_anchor: int,
        cursor_offset: int,
    ) -> None:
        self._origin, self._origin_kind, self._entries = origin, origin_kind, entries
        self._encoder = StateEncoder()
        self._origin_hash = self._encoder.digest(origin)
        self._shared_origin = self._encoder.encode(origin)
        self._shared_entries: tuple[_Entry, ...] = ()
        self._shared_documents: list[dict[str, object]] = []
        self._epoch_anchor, self._cursor_offset = epoch_anchor, cursor_offset

    @classmethod
    def begin(cls, game: Game, origin_kind: str = "NEW_MATCH") -> "ReplayRecorder":
        if type(origin_kind) is not str or origin_kind not in ORIGINS:
            raise ReplayError("Unsupported replay origin kind")
        return cls(game.export_state(), origin_kind, (), game._last_update, 0)

    def record(self, game: Game, command: ReplayCommand) -> ActionResult:
        if type(command) is not ReplayCommand:
            raise ReplayError("Expected an immutable ReplayCommand")
        before = game.export_state()
        before_hash = self._encoder.digest(before)
        head = self._entries[-1].after_hash if self._entries else self._origin_hash
        head_version = (
            self._entries[-1].after_version if self._entries else self._origin.snapshot.version
        )
        if before_hash != head or before.snapshot.version != head_version:
            raise ReplayError("Recorder does not match the live game")
        if len(self._entries) >= MAX_ENTRIES and not (
            command.kind == "TICK" and before.snapshot.outcome.finished
        ):
            raise ReplayError("Native replay entry limit reached before dispatch")
        original_clock = game._clock
        observations: list[int] = []
        last = _cursor(self._entries)

        def observe() -> int:
            nonlocal last
            actual = original_clock()
            normalized = actual - self._epoch_anchor + self._cursor_offset
            if not _integer(normalized) or normalized < last:
                raise ReplayError(
                    "Recorded clock observations must be monotonic integer nanoseconds"
                )
            last = normalized
            observations.append(normalized)
            return actual

        game._clock = observe
        try:
            result = _dispatch(game, command)
        finally:
            game._clock = original_clock
        after = game.export_state()
        entry = _Entry(
            command,
            tuple(observations),
            result.accepted,
            result.code,
            before_hash,
            self._encoder.digest(after),
            before.snapshot.version,
            after.snapshot.version,
        )
        if (
            command.kind == "TICK"
            and after.snapshot.outcome.finished
            and not entry.clock_reads
            and entry.accepted
            and entry.code == "SUCCESS"
            and entry.before_hash == entry.after_hash
            and entry.before_version == entry.after_version
        ):
            return result
        if (
            command.kind == "TICK"
            and not after.snapshot.outcome.finished
            and entry.before_version == entry.after_version
            and self._entries
        ):
            previous = self._entries[-1]
            if (
                previous.command.kind == "TICK"
                and previous.before_version == previous.after_version == entry.before_version
            ):
                combined = _Entry(
                    command,
                    entry.clock_reads,
                    entry.accepted,
                    entry.code,
                    previous.before_hash,
                    entry.after_hash,
                    previous.before_version,
                    entry.after_version,
                )
                self._entries = self._entries[:-1] + (combined,)
                return result
        self._entries += (entry,)
        return result

    def export_state(self, *, shared: bool = False) -> dict[str, object]:
        """Export owned JSON by default; shared trees are private read-only values."""
        if shared:
            if self._shared_entries is not self._entries:
                previous = self._shared_entries
                count = min(len(previous), len(self._entries))
                # Commands can append or coalesce the final tick. Check the actual
                # prefix identities rather than trusting a length or a version.
                if tuple(map(id, previous[:count])) == tuple(map(id, self._entries[:count])):
                    prefix = count
                elif count and tuple(map(id, previous[: count - 1])) == tuple(
                    map(id, self._entries[: count - 1])
                ):
                    prefix = count - 1
                else:
                    prefix = 0
                self._shared_documents = self._shared_documents[:prefix] + [
                    entry.document() for entry in self._entries[prefix:]
                ]
                self._shared_entries = self._entries
            origin, documents = self._shared_origin, self._shared_documents
        else:
            origin = encode_value(self._origin)
            documents = [entry.document() for entry in self._entries]
        return {
            "format": FORMAT,
            "version": VERSION,
            "origin_kind": self._origin_kind,
            "origin": origin,
            "origin_hash": self._origin_hash,
            "entries": documents,
        }

    @classmethod
    def restore_state(cls, document: Mapping[str, object], game: Game) -> "ReplayRecorder":
        origin, kind, entries = _parse(document)
        expected = entries[-1].after_hash if entries else game_state_hash(origin)
        version = entries[-1].after_version if entries else origin.snapshot.version
        state = game.export_state()
        if state.snapshot.version != version or game_state_hash(state) != expected:
            raise ReplayError("Replay final state differs from the recovered room game")
        return cls(origin, kind, entries, game._last_update, _cursor(entries))


class _FeedingClock:
    def __init__(self) -> None:
        self.current = 0
        self.reads: tuple[int, ...] = ()
        self.index = 0
        self.step = 0

    def __call__(self) -> int:
        if self.index >= len(self.reads):
            raise ReplayMismatch(self.step, "game requested an additional clock read")
        self.current = self.reads[self.index]
        self.index += 1
        return self.current


def replay(document: Mapping[str, object], through: int | None = None) -> Game:
    origin, _, entries = _parse(document)
    if through is not None and (type(through) is not int or not 0 <= through <= len(entries)):
        raise ReplayError("Replay cursor is outside the entry range")
    game = Game.restore_state(origin, clock=lambda: 0)
    feeding = _FeedingClock()
    game._clock = feeding
    for step, entry in enumerate(entries[:through], 1):
        if (
            game.snapshot().version != entry.before_version
            or game_state_hash(game.export_state()) != entry.before_hash
        ):
            raise ReplayMismatch(step, "state before command differs")
        feeding.reads, feeding.index, feeding.step = entry.clock_reads, 0, step
        try:
            result = _dispatch(game, entry.command)
        except ReplayMismatch:
            raise
        except Exception as error:
            raise ReplayMismatch(step, f"command raised {type(error).__name__}") from error
        if feeding.index != len(feeding.reads):
            raise ReplayMismatch(step, "game did not consume all clock observations")
        if result.accepted != entry.accepted or result.code != entry.code:
            raise ReplayMismatch(step, "action result differs")
        if (
            game.snapshot().version != entry.after_version
            or game_state_hash(game.export_state()) != entry.after_hash
        ):
            raise ReplayMismatch(step, "state after command differs")
    frozen_time = feeding.current
    game._clock = lambda: frozen_time
    return game
