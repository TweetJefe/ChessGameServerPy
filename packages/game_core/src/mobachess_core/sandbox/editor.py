"""Atomic editor for isolated training aggregates. Hero effects remain in Game."""

from collections import Counter
from dataclasses import replace

from mobachess_core.core.game import Game
from mobachess_core.economy.gold import GOLD
from mobachess_core.hero.defaults import default_registry
from mobachess_core.items.turn_limits import ITEM_TURN_LIMITS, ItemTurnLimits
from mobachess_core.sandbox.policy import SANDBOX, SandboxPolicy
from mobachess_core.state.models import Body, Outcome, Piece, Position, Side

STANDARD_BODIES = (Body.PAWN, Body.KNIGHT, Body.BISHOP, Body.ROOK, Body.QUEEN, Body.KING)


def catalog() -> list[dict[str, str | None]]:
    entries: list[dict[str, str | None]] = [
        {"body": body.value, "hero_id": None, "title": body.value} for body in STANDARD_BODIES
    ]
    entries.extend(
        {"body": body.value, "hero_id": hero.id, "title": hero.display_name}
        for hero in default_registry().definitions
        for body in sorted(hero.supported_bodies)
        if body in STANDARD_BODIES and hero.editor_placeable
    )
    return entries


def create_sandbox() -> Game:
    game = Game.from_pieces(
        (
            Piece(1, Side.WHITE, Body.KING, Position(0, 0)),
            Piece(2, Side.BLACK, Body.KING, Position(7, 7)),
        ),
        castling_rights=frozenset(),
    )
    game._mechanics = game._mechanics.with_state(SANDBOX, SandboxPolicy(True))
    return reset_resources(game, increment=False)


def require_sandbox(game: Game) -> None:
    if not game.snapshot().mechanics.get(SANDBOX).enabled:
        raise ValueError("Editor requires an isolated sandbox")


def reset_resources(game: Game, *, increment: bool = True) -> Game:
    require_sandbox(game)
    candidate = game.fork()
    candidate._board = {square: game._registry.replenish(p) for square, p in game._board.items()}
    candidate._hidden = {
        identity: game._registry.replenish(p) for identity, p in game._hidden.items()
    }
    candidate._mechanics = candidate._mechanics.with_state(
        GOLD,
        replace(candidate._mechanics.get(GOLD), enabled=True, white_halves=2000, black_halves=2000),
    ).with_state(ITEM_TURN_LIMITS, ItemTurnLimits())
    candidate._ability_used = False
    candidate._version += int(increment)
    return candidate


def clear(game: Game) -> Game:
    require_sandbox(game)
    candidate = create_sandbox()
    # Never reuse an addressable figure identity within the same room.
    first = max(p.id for p in game.snapshot().pieces) + 1
    candidate._board = {
        square: replace(p, id=first + i) for i, (square, p) in enumerate(candidate._board.items())
    }
    candidate._version = game.snapshot().version + 1
    candidate._turn = game.snapshot().turn_number
    candidate._active = game.snapshot().active
    candidate._events = game.snapshot().events
    candidate._repetitions = Counter({candidate._key(): 1})
    return candidate


def place(game: Game, body: Body, hero_id: str | None, side: Side, position: Position) -> Game:
    require_sandbox(game)
    if not any(e["body"] == body.value and e["hero_id"] == hero_id for e in catalog()):
        raise ValueError("NOT_IN_CATALOG")
    if position in game._board:
        raise ValueError("OCCUPIED")
    candidate = game.fork()
    if body is Body.KING:
        king = next(p for p in game._board.values() if p.side is side and p.body is Body.KING)
        assert king.position is not None
        del candidate._board[king.position]
        actor = replace(king, position=position)
    else:
        actor = game._registry.initialize(
            Piece(max(p.id for p in game.snapshot().pieces) + 1, side, body, position, hero_id)
        )
    candidate._board[position] = game._registry.replenish(actor)
    candidate._registry.validate_context(
        candidate._registry.context(
            {p.id: p for p in (*candidate._board.values(), *candidate._hidden.values())},
            candidate._turn,
            candidate._mechanics,
            candidate._active,
        )
    )
    candidate._rights = frozenset()
    candidate._ep = None
    candidate._outcome = Outcome()
    candidate._move_used = False
    candidate._ability_used = False
    candidate._version += 1
    candidate._repetitions = Counter({candidate._key(): 1})
    candidate._record_position_frame()
    return candidate
