"""Persistent borrowed effects survive a public Ginseng/Phoenix hatching sequence."""

from dataclasses import replace

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.leshy.mechanic import LESHY
from mobachess_core.hero.phoenix.mechanic import PHOENIX, Incubation, PhoenixState
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, Position, Side
from support.legacy_heroes import legacy_ebisu_registry

W, B = Side.WHITE, Side.BLACK


def square(cell: str) -> Position:
    return Position(int(cell[1]) - 1, ord(cell[0]) - ord("a"))


def piece(
    identity: int, side: Side, body: Body, cell: str, hero: str | None = None, charge: int = 0
) -> Piece:
    return Piece(identity, side, body, square(cell), hero, ultimate_charge=charge)


def test_public_borrowed_forest_survives_hatching_recovery_and_verified_replay() -> None:
    # Only the starting board/resources are configured; every spell is cast and
    # copied through public commands, and both later COPY charges are earned.
    game = Game.from_pieces(
        (
            piece(1, W, Body.KING, "a1"),
            piece(2, B, Body.KING, "h8"),
            piece(3, W, Body.BISHOP, "g2", "GINSENG", 2),
            piece(5, B, Body.PAWN, "d5", "LESHY", 2),
            piece(6, B, Body.PAWN, "h2"),
            piece(7, B, Body.KNIGHT, "f7", "PHOENIX", 1),
            piece(8, B, Body.PAWN, "f3"),
            piece(9, B, Body.PAWN, "e4"),
            piece(10, B, Body.PAWN, "c5"),
        ),
        active=B,
        registry=legacy_ebisu_registry(),
        clock=lambda: 0,
        castling_rights=frozenset(),
    )
    recorder = ReplayRecorder.begin(game)

    def record(command: ReplayCommand) -> None:
        result = recorder.record(game, command)
        assert result.accepted, (game.snapshot().turn_number, command, result)

    def cast(
        side: Side, identity: int, ability: str, target: str | None = None, borrowed: bool = False
    ) -> None:
        record(
            ReplayCommand(
                "CAST",
                side,
                identity,
                square(target) if target else None,
                ability_id=ability,
                borrowed=borrowed,
            )
        )

    def move_end(side: Side, target: str, identity: int | None = None) -> None:
        record(ReplayCommand("MOVE", side, identity or (1 if side is W else 2), square(target)))
        record(ReplayCommand("END_TURN", side))

    cast(B, 5, "leshy.forest")
    move_end(B, "g8")
    cast(W, 3, "COPY_SPELL", "d5")
    move_end(W, "b1")
    move_end(B, "h8")
    cast(W, 3, "leshy.forest", borrowed=True)
    tree = next(t for t in game.snapshot().mechanics.get(LESHY).trees if t.source == 3)
    assert tree.target == 6 and tree.until == 0
    move_end(W, "f3", 3)
    cast(B, 7, "phoenix.rebirth")
    move_end(B, "g8")
    move_end(W, "e4", 3)
    assert next(p.ultimate_charge for p in game.snapshot().pieces if p.id == 3) == 2
    move_end(B, "h8")
    cast(W, 3, "COPY_SPELL", "f7")
    move_end(W, "a1")
    move_end(B, "g8")
    cast(W, 3, "phoenix.rebirth", borrowed=True)
    move_end(W, "b1")
    move_end(B, "h8")
    move_end(W, "a1")
    move_end(B, "g8")
    assert game.snapshot().turn_number == 14
    move_end(W, "b1")

    snapshot = game.snapshot()
    assert snapshot.turn_number == 15
    assert next(p.hero_id for p in snapshot.pieces if p.id == 3) == "SUPERNOVA"
    assert snapshot.mechanics.get(LESHY).trees == (tree,)
    assert dict(snapshot.mechanics.get(PHOENIX).origins) == {3: "GINSENG", 7: "PHOENIX"}
    state = game.export_state()
    assert Game.restore_state(state, clock=lambda: 0).export_state() == state
    assert replay(recorder.export_state()).export_state() == state


@pytest.mark.parametrize("origin", ("PHOENIX", "GINSENG"))
def test_native_phoenix_shell_does_not_authorize_foreign_borrowed_effects(origin: str) -> None:
    # PHOENIX is a genuine native origin; GINSENG here is a forged origin that
    # contradicts the native shell. Neither may authorize a Leshy effect.
    native = piece(3, W, Body.ARCHBISHOP, "e4", "SUPERNOVA")
    state = PhoenixState(
        origins=((3, origin),), shells=((3, Incubation("PHOENIX", Body.KNIGHT, 5)),)
    )
    context = default_registry().context(
        {3: native}, 6, MechanicStates().with_state(PHOENIX, state)
    )
    assert not context.owns_effect(native, "LESHY")
    assert not context.owns_effect(native, "FAUN")
    assert context.owns_effect(native, "SUPERNOVA")
    assert not context.owns_effect(replace(native, id=4), "LESHY")
