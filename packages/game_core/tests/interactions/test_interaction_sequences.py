"""Bounded seeded multi-hero play: state invariants, pure queries, recovery and replay."""

import json
import random
from collections import Counter
from collections.abc import Callable

import pytest
from mobachess_core.core.game import Game
from mobachess_core.hero.bolotnik.volley import BOLOTNIK_VOLLEY, BolotnikState
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.ebisu.luck import EBISU_LUCK, EbisuLuckState
from mobachess_core.mechanic.spells import SPELLS
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.replay.engine import ReplayCommand, ReplayRecorder, replay
from mobachess_core.state.models import Body, Piece, PieceStatus, Position, Side


def sq(value: str) -> Position:
    return Position(int(value[1]) - 1, ord(value[0]) - ord("a"))


def mixed_game(seed: int = 0) -> Game:
    registry = default_registry()
    pieces = [Piece(1, Side.WHITE, Body.KING, sq("a1")), Piece(2, Side.BLACK, Body.KING, sq("h8"))]
    layout = {
        Side.WHITE: (
            "PUDGE a3",
            "LUMESHARD c2",
            "GINSENG e2",
            "CHRONOMLIN b3",
            "SUN_WUKONG d3",
            "STRIX f2",
            "FAUN c3",
            "IZBA g2",
            "PHOENIX f3",
        ),
        Side.BLACK: (
            "ARES c6",
            "KIKIMORA e6",
            "CLOWNGANGER f6",
            "BOLOTNIK d6",
            "MOLEMINER g6",
            "BOUNTY_CROW b6",
            "ZEUS a6",
            "LESHY f5",
            "SHIVA g5",
        ),
    }
    for side, entries in layout.items():
        for value in entries:
            hero, square = value.split()
            definition = registry.get(hero)
            assert definition is not None
            body = next(iter(definition.supported_bodies))
            charge = (
                definition.behavior.charge_cap
                if hasattr(definition.behavior, "charge_cap")
                else definition.behavior.rules.ultimate_captures
            )
            pieces.append(
                Piece(len(pieces) + 1, side, body, sq(square), hero, ultimate_charge=charge)
            )
    for side, square in (
        (Side.WHITE, "a4"),
        (Side.WHITE, "e4"),
        (Side.BLACK, "b5"),
        (Side.BLACK, "d5"),
    ):
        pieces.append(Piece(len(pieces) + 1, side, Body.PAWN, sq(square)))
    return Game.from_pieces(
        tuple(pieces),
        clock=lambda: 0,
        castling_rights=frozenset(),
        mechanics=MechanicStates()
        .with_state(BOLOTNIK_VOLLEY, BolotnikState(seed))
        .with_state(EBISU_LUCK, EbisuLuckState(seed)),
    )


@pytest.mark.parametrize("seed", [0, 7, 23, 61])
def test_seeded_interactions_keep_queries_recovery_and_replay_consistent(
    seed: int, record_property: Callable[[str, object], None]
) -> None:
    rng = random.Random(seed)
    game = mixed_game(seed)
    recorder = ReplayRecorder.begin(game)
    executed: Counter[str] = Counter()
    trace: list[dict[str, object]] = []

    def apply(command: ReplayCommand) -> bool:
        before = game.export_state()
        trace.append(command.document())
        try:
            result = recorder.record(game, command)
            after = game.export_state()
            if result.accepted:
                assert after.snapshot.version == before.snapshot.version + 1
                executed[command.kind] += 1
                if command.ability_id is not None:
                    executed[command.ability_id] += 1
            else:
                assert after == before  # Constant test clock: refusal must be atomic.
            restored = Game.restore_state(after, clock=lambda: 0)
            assert restored.export_state() == after
            for side in Side:
                assert (
                    sum(
                        p.side is side and p.body is Body.KING and p.status is PieceStatus.BOARD
                        for p in after.snapshot.pieces
                    )
                    == 1
                )
            return result.accepted
        except Exception as error:
            raise AssertionError(f"seed={seed}; trace={trace!r}") from error

    for step in range(36):
        if step == 18:
            game = Game.restore_state(game.export_state(), clock=lambda: 0)
            recorder = ReplayRecorder.restore_state(recorder.export_state(), game)
        state = game.snapshot()
        if state.outcome.finished:
            break
        assert len({p.id for p in state.pieces}) == len(state.pieces)
        own = [p for p in state.pieces if p.side is state.active and p.position is not None]
        rng.shuffle(own)
        if step % 6 == 0:
            baseline = game.export_state()
            actor = own[0]
            first = game.visible_legal_moves(state.active, actor.id)
            assert game.visible_legal_moves(state.active, actor.id) == first
            assert game.export_state() == baseline
        casted = False
        if not state.ability_used and rng.random() < 0.85:
            choices = []
            for actor in own:
                definition = game.hero_definition(actor.hero_id)
                if definition is not None:
                    choices.extend((actor.id, a.id, False) for a in definition.abilities)
                copied = dict(state.mechanics.get(SPELLS).borrowed).get(actor.id)
                if copied is not None:
                    choices.append((actor.id, copied.ability_id, True))
            rng.shuffle(choices)
            for identity, ability, borrowed in choices[:6]:
                if not game.ability_availability(
                    state.active, identity, ability, borrowed
                ).accepted:
                    continue
                # Sample the pure candidate factory, not thousands of preview branches.
                before = game.export_state()
                candidates = list(game._requests(game._context(), identity, ability, borrowed))
                assert game.export_state() == before
                rng.shuffle(candidates)
                for request in candidates[:5]:
                    if apply(
                        ReplayCommand(
                            "CAST",
                            state.active,
                            identity,
                            request.target,
                            request.destination,
                            ability_id=ability,
                            borrowed=borrowed,
                        )
                    ):
                        casted = True
                        break
                if casted:
                    break
        if casted:
            continue
        if state.move_used:
            assert apply(ReplayCommand("END_TURN", state.active)), (seed, trace)
            continue
        moves = [(p.id, target) for p in own for target in game.legal_moves(state.active, p.id)]
        if not moves:
            break
        targets = {
            p.position
            for p in state.pieces
            if p.side is not state.active and p.position is not None
        }
        captures = [item for item in moves if item[1] in targets]
        identity, target = rng.choice(captures if captures and rng.random() < 0.7 else moves)
        assert apply(ReplayCommand("MOVE", state.active, identity, target)), (seed, trace)
    assert executed["CAST"] >= 3, (seed, executed, trace)
    assert executed["MOVE"] >= 3, (seed, executed, trace)
    assert replay(recorder.export_state()).export_state() == game.export_state(), (seed, trace)
    record_property("seed", seed)
    record_property("commands_attempted", len(trace))
    record_property("accepted_actions", json.dumps(dict(executed), sort_keys=True))
