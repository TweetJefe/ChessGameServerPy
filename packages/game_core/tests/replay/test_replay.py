import json
from copy import deepcopy
from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.sunwukong.mechanic import WUKONG, WukongState
from mobachess_core.hero.supernova.mechanic import SUPERNOVA, SupernovaState
from mobachess_core.mechanic.spells import SPELLS, BorrowedAbility, SpellState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.replay.engine import (
    ReplayCommand,
    ReplayError,
    ReplayMismatch,
    ReplayRecorder,
    game_state_hash,
    replay,
)
from mobachess_core.state.models import Body, Piece, Position, Side

W, B = Side.WHITE, Side.BLACK


class Clock:
    def __init__(self, now: int = 0, step: int = 0) -> None:
        self.now, self.step, self.reads = now, step, 0

    def __call__(self) -> int:
        now = self.now
        self.now += self.step
        self.reads += 1
        return now


def sq(value: str) -> Position:
    return Position(int(value[1]) - 1, ord(value[0]) - 97)


def unit(identity: int, side: Side, body: Body, square: str, hero: str | None = None) -> Piece:
    return Piece(identity, side, body, sq(square), hero)


def custom(*pieces: Piece, mechanics: MechanicStates = MechanicStates(), turn: int = 1) -> Game:
    return Game.from_pieces(
        (unit(1, W, Body.KING, "a1"), unit(2, B, Body.KING, "h8"), *pieces),
        clock=Clock(),
        mechanics=mechanics,
        turn_number=turn,
        castling_rights=frozenset(),
    )


def wire(recorder: ReplayRecorder):
    return json.loads(json.dumps(recorder.export_state()))


def test_exact_multiple_clock_reads_and_denied_command_are_verified() -> None:
    clock = Clock(step=1000)
    game = Game(clock=clock)
    recorder = ReplayRecorder.begin(game)
    assert clock.reads == 1
    assert recorder.record(game, ReplayCommand("MOVE", W, 9, sq("a3"))).accepted
    result = recorder.record(game, ReplayCommand("MOVE", B, 17, sq("a6")))
    assert not result.accepted and result.code == "WRONG_PLAYER"
    document = wire(recorder)
    assert document["entries"][0]["clock_reads"] == [1000, 2000]
    assert document["entries"][1]["clock_reads"] == [3000]
    assert document["entries"][1]["before_version"] == document["entries"][1]["after_version"]
    assert game._clock is clock
    assert replay(document).export_state() == game.export_state()


def test_tick_coalescing_preserves_first_before_and_latest_after_and_seek() -> None:
    clock = Clock()
    game = Game(seconds=10, clock=clock)
    recorder = ReplayRecorder.begin(game)
    initial = game.export_state()
    for now in (1, 2, 3):
        clock.now = now * 1_000_000_000
        recorder.record(game, ReplayCommand("TICK"))
    document = wire(recorder)
    assert len(document["entries"]) == 1
    assert document["entries"][0]["clock_reads"] == [3_000_000_000]
    assert document["entries"][0]["before_hash"] == game_state_hash(initial)
    states = [initial, game.export_state()]
    clock.now = 4_000_000_000
    recorder.record(game, ReplayCommand("MOVE", W, 9, sq("a3")))
    states.append(game.export_state())
    for now in (5, 6):
        clock.now = now * 1_000_000_000
        recorder.record(game, ReplayCommand("TICK"))
    states.append(game.export_state())
    document = wire(recorder)
    assert len(document["entries"]) == 3
    for through, state in enumerate(states):
        assert replay(document, through=through).export_state() == state
    assert replay(document).export_state() == states[-1]


def test_restart_rebases_epoch_and_coalesces_tick_without_charging_downtime() -> None:
    clock = Clock()
    game = Game(seconds=10, clock=clock)
    recorder = ReplayRecorder.begin(game)
    clock.now = 3_000_000_000
    recorder.record(game, ReplayCommand("TICK"))
    fresh = Clock(999_000_000_000_000)
    recovered = Game.restore_state(game.export_state(), clock=fresh)
    restored = ReplayRecorder.restore_state(wire(recorder), recovered)
    calls = fresh.reads
    assert calls == 1
    fresh.now += 2_000_000_000
    restored.record(recovered, ReplayCommand("TICK"))
    document = wire(restored)
    assert len(document["entries"]) == 1
    assert document["entries"][0]["clock_reads"] == [5_000_000_000]
    assert recovered.snapshot().clock.white_ns == 5_000_000_000
    assert recovered._clock is fresh
    assert replay(document).export_state() == recovered.export_state()


def test_restart_after_multi_read_move_preserves_cursor_offset() -> None:
    clock = Clock(step=1000)
    game = Game(clock=clock)
    recorder = ReplayRecorder.begin(game)
    recorder.record(game, ReplayCommand("MOVE", W, 9, sq("a3")))
    fresh = Clock(999_000_000_000)
    recovered = Game.restore_state(game.export_state(), clock=fresh)
    restored = ReplayRecorder.restore_state(wire(recorder), recovered)
    fresh.now += 500
    restored.record(recovered, ReplayCommand("END_TURN", W))
    assert wire(restored)["entries"][-1]["clock_reads"] == [2500]
    assert replay(wire(restored)).export_state() == recovered.export_state()


@pytest.mark.parametrize("origin_kind", ("RECOVERED_CHECKPOINT", "DRAFT_COMPLETED"))
def test_origin_kind_is_explicit_and_never_invents_earlier_commands(origin_kind: str) -> None:
    game = Game(clock=Clock())
    if origin_kind == "RECOVERED_CHECKPOINT":
        assert game.move(W, 9, sq("a3")).accepted
    recorder = ReplayRecorder.begin(game, origin_kind=origin_kind)
    state = game.export_state()
    assert wire(recorder)["entries"] == [] and wire(recorder)["origin_kind"] == origin_kind
    assert replay(wire(recorder), through=0).export_state() == state
    if origin_kind == "RECOVERED_CHECKPOINT":
        recorder.record(game, ReplayCommand("END_TURN", W))
        assert wire(recorder)["entries"][0]["command"]["kind"] == "END_TURN"
        assert replay(wire(recorder)).export_state() == game.export_state()


@pytest.mark.parametrize("family", ("wukong", "supernova"))
def test_rng_effects_are_recomputed_from_the_full_origin(family: str) -> None:
    if family == "wukong":
        game = custom(
            unit(3, W, Body.PAWN, "d4", "SUN_WUKONG"),
            mechanics=MechanicStates().with_state(WUKONG, WukongState(31, -31)),
        )
        command = ReplayCommand("CAST", W, 3, ability_id="sunwukong.shapeshift")
    else:
        actor = replace(unit(3, W, Body.ARCHBISHOP, "d4", "SUPERNOVA"), ultimate_charge=1)
        game = custom(
            actor,
            unit(4, W, Body.ROOK, "c4"),
            unit(5, B, Body.KNIGHT, "e4"),
            mechanics=MechanicStates().with_state(SUPERNOVA, SupernovaState(31, -71)),
        )
        command = ReplayCommand("CAST", W, 3, sq("d4"), ability_id="supernova.shuffle")
    recorder = ReplayRecorder.begin(game)
    assert recorder.record(game, command).accepted
    assert replay(wire(recorder)).export_state() == game.export_state()


def test_borrowed_cast_and_composite_auto_end_turn_preserve_all_state() -> None:
    actor = replace(unit(3, W, Body.BISHOP, "d4", "GINSENG"), cooldown=2, ultimate_charge=1)
    memory = SpellState(borrowed=((3, BorrowedAbility("HOOK", 4, 1)),))
    borrowed = custom(
        actor,
        unit(4, B, Body.ROOK, "d6", "PUDGE"),
        mechanics=MechanicStates().with_state(SPELLS, memory),
        turn=3,
    )
    recorder = ReplayRecorder.begin(borrowed, origin_kind="RECOVERED_CHECKPOINT")
    assert recorder.record(
        borrowed, ReplayCommand("CAST", W, 3, sq("d6"), ability_id="HOOK", borrowed=True)
    ).accepted
    assert wire(recorder)["entries"][0]["command"]["borrowed"]
    assert replay(wire(recorder)).export_state() == borrowed.export_state()
    clown = replace(unit(3, W, Body.KNIGHT, "d4", "CLOWNGANGER"), ultimate_charge=1)
    composite = custom(clown)
    recorder = ReplayRecorder.begin(composite)
    assert recorder.record(
        composite, ReplayCommand("CAST", W, 3, sq("f5"), sq("f3"), ability_id="ILLUSION")
    ).accepted
    assert composite.snapshot().active is B and not composite.snapshot().move_used
    assert replay(wire(recorder)).export_state() == composite.export_state()


def test_timeout_denial_is_kept_and_terminal_noop_ticks_are_omitted() -> None:
    clock = Clock()
    game = Game(seconds=1, clock=clock)
    recorder = ReplayRecorder.begin(game)
    clock.now = 2_000_000_000
    result = recorder.record(game, ReplayCommand("MOVE", W, 9, sq("a3")))
    assert not result.accepted and result.code == "GAME_OVER"
    assert game.snapshot().outcome.reason == "TIMEOUT"
    for _ in range(100):
        recorder.record(game, ReplayCommand("TICK"))
    document = wire(recorder)
    assert len(document["entries"]) == 1
    assert replay(document).export_state() == game.export_state()


def test_resign_is_replayed_with_its_result_and_outcome() -> None:
    game = Game(clock=Clock())
    recorder = ReplayRecorder.begin(game)
    assert recorder.record(game, ReplayCommand("RESIGN", B)).accepted
    assert game.snapshot().outcome.winner is W
    assert replay(wire(recorder)).export_state() == game.export_state()


def test_startup_restore_only_checks_structure_chain_and_final_state(monkeypatch) -> None:
    game = Game(clock=Clock())
    recorder = ReplayRecorder.begin(game)
    recorder.record(game, ReplayCommand("MOVE", W, 9, sq("a3")))
    document = wire(recorder)

    def unexpected_move(*args, **kwargs):
        raise RuntimeError("startup must not replay commands")

    monkeypatch.setattr(Game, "move", unexpected_move)
    restored = ReplayRecorder.restore_state(document, game)
    assert restored.export_state() == document
    with pytest.raises(ReplayMismatch) as error:
        replay(document)
    assert error.value.step == 1


def test_tampering_commands_and_clock_read_counts_fails_at_the_actual_step() -> None:
    game = Game(clock=Clock())
    recorder = ReplayRecorder.begin(game)
    recorder.record(game, ReplayCommand("MOVE", W, 9, sq("a3")))
    for tamper in ("command", "missing_read", "unused_read"):
        document = wire(recorder)
        entry = document["entries"][0]
        if tamper == "command":
            entry["command"]["target"] = {"row": 3, "column": 0}
        elif tamper == "missing_read":
            entry["clock_reads"] = []
        else:
            entry["clock_reads"].append(entry["clock_reads"][-1])
        # Startup cannot prove command execution and intentionally does not try.
        ReplayRecorder.restore_state(document, game)
        with pytest.raises(ReplayMismatch) as error:
            replay(document)
        assert error.value.step == 1


@pytest.mark.parametrize(
    "tamper",
    (
        "version",
        "extra_field",
        "origin_hash",
        "chain",
        "wrong_kind",
        "clock_type",
        "result",
        "cursor",
    ),
)
def test_strict_document_and_chain_validation(tamper: str) -> None:
    game = Game(clock=Clock())
    recorder = ReplayRecorder.begin(game)
    recorder.record(game, ReplayCommand("MOVE", W, 9, sq("a3")))
    document = wire(recorder)
    if tamper == "version":
        document["version"] = True
    elif tamper == "extra_field":
        document["unknown"] = None
    elif tamper == "origin_hash":
        document["origin_hash"] = "0" * 64
    elif tamper == "chain":
        document["entries"][0]["before_hash"] = "0" * 64
    elif tamper == "wrong_kind":
        document["entries"][0]["command"]["kind"] = "IMPORT_JAVA"
    elif tamper == "clock_type":
        document["entries"][0]["clock_reads"] = [False]
    elif tamper == "result":
        document["entries"][0]["accepted"] = False
    else:
        with pytest.raises(ReplayError):
            replay(document, through=True)
        with pytest.raises(ReplayError):
            replay(document, through=2)
        return
    with pytest.raises(ReplayError):
        ReplayRecorder.restore_state(document, game)


def test_recorder_rejects_unrecorded_mutations_and_export_is_independent() -> None:
    game = Game(clock=Clock())
    recorder = ReplayRecorder.begin(game)
    original = deepcopy(recorder.export_state())
    document = recorder.export_state()
    document["origin"]["version"] = 999
    assert recorder.export_state() == original
    assert game.move(W, 9, sq("a3")).accepted
    with pytest.raises(ReplayError, match="match"):
        recorder.record(game, ReplayCommand("END_TURN", W))
    with pytest.raises(ReplayError):
        ReplayRecorder.restore_state(original, game)


def test_clock_is_restored_even_when_command_raises() -> None:
    game = Game(clock=Clock())
    calls = [0]

    def broken_clock() -> int:
        calls[0] += 1
        if calls[0] == 2:
            raise RuntimeError("clock failed")
        return 0

    game._clock = broken_clock
    recorder = ReplayRecorder.begin(game)
    with pytest.raises(RuntimeError, match="clock failed"):
        recorder.record(game, ReplayCommand("MOVE", W, 9, sq("a3")))
    assert game._clock is broken_clock and wire(recorder)["entries"] == []


def test_command_shape_rejects_extra_channels_and_noncanonical_values() -> None:
    with pytest.raises(ReplayError):
        ReplayCommand("TICK", W)
    with pytest.raises(ReplayError):
        ReplayCommand("MOVE", W, 9, sq("a3"), ability_id="HOOK")
    with pytest.raises(ReplayError):
        ReplayCommand("CAST", W, True, ability_id="HOOK")
    with pytest.raises(ReplayError):
        ReplayCommand("CAST", W, 3, promotion=Body.QUEEN, ability_id="HOOK")
    with pytest.raises(ReplayError):
        ReplayCommand("MOVE", W, 9, Position(True, 0))


def test_entry_limit_rejects_before_dispatch_but_terminal_noop_ticks_stay_valid(
    monkeypatch,
) -> None:
    import mobachess_core.replay.engine as module

    monkeypatch.setattr(module, "MAX_ENTRIES", 1)
    clock = Clock(step=1000)
    game = Game(clock=clock)
    recorder = ReplayRecorder.begin(game)
    recorder.record(game, ReplayCommand("MOVE", W, 9, sq("a3")))
    before, calls = game.export_state(), clock.reads
    with pytest.raises(ReplayError, match="limit"):
        recorder.record(game, ReplayCommand("END_TURN", W))
    assert game.export_state() == before and clock.reads == calls
    assert replay(wire(recorder)).export_state() == before
    ended = Game(clock=Clock())
    terminal = ReplayRecorder.begin(ended)
    terminal.record(ended, ReplayCommand("RESIGN", W))
    frozen = ended.export_state()
    for _ in range(100):
        assert terminal.record(ended, ReplayCommand("TICK")).accepted
    assert len(wire(terminal)["entries"]) == 1
    assert replay(wire(terminal)).export_state() == frozen


def test_timeout_tick_itself_is_kept_after_coalescible_ticks() -> None:
    clock = Clock()
    game = Game(seconds=1, clock=clock)
    recorder = ReplayRecorder.begin(game)
    clock.now = 500_000_000
    recorder.record(game, ReplayCommand("TICK"))
    clock.now = 2_000_000_000
    recorder.record(game, ReplayCommand("TICK"))
    document = wire(recorder)
    assert len(document["entries"]) == 2
    assert document["entries"][-1]["after_version"] > document["entries"][-1]["before_version"]
    assert document["entries"][-1]["clock_reads"] == [2_000_000_000]
    assert game.snapshot().outcome.reason == "TIMEOUT"
    for _ in range(100):
        recorder.record(game, ReplayCommand("TICK"))
    assert wire(recorder) == document
    assert replay(document).export_state() == game.export_state()


def test_replay_origin_accepts_native_custom_board_latent_castling_rights() -> None:
    game = Game.from_pieces(
        (unit(1, W, Body.KING, "a1"), unit(2, B, Body.KING, "h8")), clock=Clock()
    )
    recorder = ReplayRecorder.begin(game)
    origin = game.export_state()
    assert len(origin.snapshot.castling_rights) == 4
    assert replay(wire(recorder), through=0).export_state() == origin
    assert not recorder.record(game, ReplayCommand("MOVE", W, 1, sq("c1"))).accepted
    assert recorder.record(game, ReplayCommand("MOVE", W, 1, sq("a2"))).accepted
    assert replay(wire(recorder)).export_state() == game.export_state()
