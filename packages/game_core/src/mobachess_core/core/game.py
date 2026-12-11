"""Single-owner game aggregate with pure hero previews and atomic publication."""

from collections import Counter, deque
from collections.abc import Callable, Mapping
from copy import copy
from dataclasses import replace
from time import monotonic_ns
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mobachess_core.persistence.recovery import GameState

from mobachess_core.core.action_engine import ActionEngine, Context, Prepared
from mobachess_core.economy.gold import GOLD
from mobachess_core.economy.income import TURN_INCOME, TurnIncomeRules, finish_turn_income
from mobachess_core.economy.rules import ECONOMY_RULES, EconomyRules
from mobachess_core.hero.ability import AbilityDefinition, AbilityRequest
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.definition import HeroDefinition
from mobachess_core.hero.lifecycle import LifecyclePhase
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.history.positions import POSITION_HISTORY, PositionFrame
from mobachess_core.items.actions import holder, nearby, prepare_purchase, prepare_use
from mobachess_core.items.catalog import CATALOG
from mobachess_core.items.continuations import (
    continuation_key,
    hopeless_king_contact,
    item_continuations,
)
from mobachess_core.items.state import ITEMS
from mobachess_core.items.terrain import prepare_destroy
from mobachess_core.items.turn_limits import ITEM_TURN_LIMITS, ItemTurnLimits
from mobachess_core.items.views import visible_sights
from mobachess_core.mechanic.spells import SPELLS
from mobachess_core.mechanic.storage import MechanicStates
from mobachess_core.rules import chess as rules
from mobachess_core.sandbox.policy import SANDBOX
from mobachess_core.state.models import (
    REMOVED,
    ActionResult,
    Body,
    ClockSnapshot,
    GameEvent,
    GameMode,
    GameSnapshot,
    Outcome,
    Piece,
    PieceStatus,
    Position,
    Side,
)
from mobachess_core.turn.state import TURN_FLOW, TurnFlowState


class Game:
    def __init__(
        self,
        mode: GameMode = GameMode.MOBA,
        seconds: int = 600,
        clock: Callable[[], int] = monotonic_ns,
        hero_assignments: Mapping[Position, str] | None = None,
        registry: HeroRegistry | None = None,
    ) -> None:
        if seconds <= 0:
            raise ValueError("Time control must be positive")
        self.mode = GameMode(mode)
        self._registry = registry or default_registry()
        self._engine = ActionEngine(self._registry)
        self._hidden: dict[int, Piece] = {}
        self._ability_used = False
        self._events: tuple[GameEvent, ...] = ()
        self._mechanics = MechanicStates()
        if self.mode is GameMode.MOBA:
            self._mechanics = self._registry.initialize_mechanics(self._mechanics)
            self._mechanics = self._mechanics.with_state(ECONOMY_RULES, EconomyRules())
            self._mechanics = self._mechanics.with_state(TURN_INCOME, TurnIncomeRules())
            self._mechanics = self._mechanics.with_state(ITEM_TURN_LIMITS, ItemTurnLimits())
        self._clock = clock
        self._last_update = clock()
        self._remaining = {side: seconds * 1_000_000_000 for side in Side}
        self._active = Side.WHITE
        self._turn = 1
        self._version = 1
        self._move_used = False
        self._outcome = Outcome()
        self._board: rules.Board = {}
        back_rank = (
            Body.ROOK,
            Body.KNIGHT,
            Body.BISHOP,
            Body.QUEEN,
            Body.KING,
            Body.BISHOP,
            Body.KNIGHT,
            Body.ROOK,
        )
        for row, side, bodies in (
            (0, Side.WHITE, back_rank),
            (1, Side.WHITE, (Body.PAWN,) * 8),
            (6, Side.BLACK, (Body.PAWN,) * 8),
            (7, Side.BLACK, back_rank),
        ):
            for column, body in enumerate(bodies):
                square = Position(row, column)
                self._board[square] = Piece(len(self._board) + 1, side, body, square)
        for square, hero_id in (hero_assignments or {}).items():
            definition = self._registry.get(hero_id)
            piece = self._board.get(square)
            if definition is None or piece is None or piece.body not in definition.supported_bodies:
                raise ValueError("Invalid hero assignment")
            self._board[square] = self._registry.initialize(replace(piece, hero_id=hero_id))
        self._registry.validate_context(
            HeroActionContext({p.id: p for p in self._board.values()}, self._turn, self._mechanics)
        )
        self._record_position_frame()
        self._rights: rules.Rights = frozenset((s, k) for s in Side for k in (False, True))
        self._ep: Position | None = None
        self._halfmove = 0
        self._repetitions: Counter[tuple[object, ...]] = Counter({self._key(): 1})

    def export_state(self) -> "GameState":
        from mobachess_core.persistence.recovery import export_game

        return export_game(self)

    @classmethod
    def restore_state(
        cls, state: "GameState", *, clock: Callable[[], int] = monotonic_ns
    ) -> "Game":
        from mobachess_core.persistence.recovery import restore_game

        return restore_game(state, clock)

    def fork(self) -> "Game":
        """Private candidate with identical time anchor and independent mutable containers."""
        candidate = copy(self)
        candidate._board = dict(self._board)
        candidate._hidden = dict(self._hidden)
        candidate._remaining = dict(self._remaining)
        candidate._repetitions = Counter(self._repetitions)
        candidate._engine = ActionEngine(self._registry, validate=self._engine.validate)
        return candidate

    def snapshot(self) -> GameSnapshot:
        return GameSnapshot(
            self._version,
            tuple(sorted((*self._board.values(), *self._hidden.values()), key=lambda p: p.id)),
            self._active,
            self._turn,
            self._move_used,
            ClockSnapshot(
                self._remaining[Side.WHITE],
                self._remaining[Side.BLACK],
                None if self._outcome.finished else self._active,
            ),
            self._outcome,
            self._ability_used,
            self._events,
            self._mechanics.get(GOLD).white_halves,
            self._mechanics.get(GOLD).black_halves,
            castling_rights=self._rights,
            en_passant_target=self._ep,
            mechanics=self._mechanics,
        )

    def tick(self) -> None:
        if self._mechanics.get(SANDBOX).enabled:
            self._last_update = self._clock()
            return
        if self._outcome.finished:
            return
        now = self._clock()
        elapsed = max(0, now - self._last_update)
        self._last_update = now
        self._remaining[self._active] = max(0, self._remaining[self._active] - elapsed)
        if self._remaining[self._active] == 0:
            winner = self._active.opponent
            possible = self.mode is GameMode.MOBA or rules.can_mate(self._board, winner)
            self._finish("TIMEOUT" if possible else "TIMEOUT_DRAW", winner if possible else None)

    def _guard(self, side: Side) -> ActionResult | None:
        self.tick()
        if self._outcome.finished:
            return ActionResult(False, "GAME_OVER")
        if not isinstance(side, Side) or side is not self._active:
            return ActionResult(False, "WRONG_PLAYER")
        return None

    def move(
        self,
        side: Side,
        piece_id: int,
        destination: Position,
        promotion: Body | None = None,
    ) -> ActionResult:
        rejected = self._guard(side)
        if rejected is not None:
            return rejected
        actor = self._piece(piece_id)
        budget = self.hero_context()
        if self.mode is GameMode.MOBA and (
            self._move_used if actor is None else not budget.move_available(actor, self._move_used)
        ):
            return ActionResult(False, "MOVE_ALREADY_USED")
        move_used = self._move_used or budget.uses_ordinary_move(actor)
        prepared = self._engine.move(
            self._context(),
            side,
            piece_id,
            destination,
            promotion,
            self.mode is GameMode.MOBA,
        )
        if prepared.context is None:
            return ActionResult(False, prepared.code)
        if self.mode is GameMode.MOBA and not self._finishable(
            prepared.context, side, move_used, not self._ability_used
        ):
            return ActionResult(False, "KING_IN_CHECK")
        self.tick()
        if self._outcome.finished:
            return ActionResult(False, "GAME_OVER")
        self._publish(prepared)
        self._halfmove = (
            0 if prepared.capture or (actor and actor.body is Body.PAWN) else self._halfmove + 1
        )
        if self.mode is GameMode.CLASSIC:
            self._advance()
        else:
            self._move_used = move_used
        self._version += 1
        return ActionResult(True, "SUCCESS")

    def end_turn(self, side: Side) -> ActionResult:
        rejected = self._guard(side)
        if rejected is not None:
            return rejected
        if self.mode is not GameMode.MOBA:
            return ActionResult(False, "UNSUPPORTED_ACTION")
        if not self._move_used and not self._mechanics.get(SANDBOX).enabled:
            return ActionResult(False, "MOVE_REQUIRED")
        ending = self._ending_context(self._context(), side, decrement_blindness=False)
        if self._in_check(ending, side):
            return ActionResult(False, "KING_IN_CHECK")
        if self._mechanics.get(TURN_INCOME).enabled:
            income = finish_turn_income(self._mechanics.get(GOLD), side, self._turn, self._events)
            self._mechanics = self._mechanics.with_state(GOLD, income)
        self._advance()
        self._version += 1
        return ActionResult(True, "SUCCESS")

    def _item_guard(self, side: Side) -> ActionResult | None:
        rejection = self._guard(side)
        if rejection is None and self.mode is not GameMode.MOBA:
            return ActionResult(False, "UNSUPPORTED_ACTION")
        return rejection

    def buy_item(self, side: Side, piece_id: int, item_id: str) -> ActionResult:
        rejected = self._item_guard(side)
        if rejected is not None:
            return rejected
        prepared = prepare_purchase(self._context(), side, piece_id, item_id)
        return self._commit_item(side, prepared)

    def use_item(
        self, side: Side, piece_id: int, slot: int, target: Position | None = None
    ) -> ActionResult:
        rejected = self._item_guard(side)
        if rejected is not None:
            return rejected
        prepared = prepare_use(self._context(), self._engine, side, piece_id, slot, target)
        return self._commit_item(side, prepared)

    def destroy_sight(self, side: Side, piece_id: int, target: Position) -> ActionResult:
        rejected = self._item_guard(side)
        if rejected is not None:
            return rejected
        if self._move_used:
            return ActionResult(False, "MOVE_ALREADY_USED")
        prepared = prepare_destroy(self._context(), self._engine, side, piece_id, target)
        return self._commit_item(side, prepared, ordinary_move=True)

    def _commit_item(
        self, side: Side, prepared: Prepared, ordinary_move: bool = False
    ) -> ActionResult:
        if prepared.context is None:
            return ActionResult(False, prepared.code)
        if not self._finishable(
            prepared.context, side, self._move_used or ordinary_move, not self._ability_used
        ):
            return ActionResult(False, "NO_LEGAL_CONTINUATION")
        self.tick()
        if self._outcome.finished:
            return ActionResult(False, "GAME_OVER")
        self._publish(prepared)
        if ordinary_move:
            self._move_used = True
        self._version += 1
        return ActionResult(True, "SUCCESS")

    def visible_item_targets(self, side: Side, piece_id: int, slot: int) -> tuple[Position, ...]:
        if (
            self._outcome.finished
            or self.mode is not GameMode.MOBA
            or self._active is not side
            or type(slot) is not int
        ):
            return ()
        query = self._visible_query(side)
        context = query._context()
        actor = holder(context, side, piece_id)
        equipped = context.mechanics.get(ITEMS).get_slot(piece_id, slot)
        if (
            not actor
            or actor.position is None
            or not equipped
            or not CATALOG[equipped.item_id].targeted
        ):
            return ()
        result = []
        for target in nearby(actor.position):
            prepared = prepare_use(context, query._engine, side, piece_id, slot, target)
            if prepared.context is not None and query._finishable(
                prepared.context, side, self._move_used, not self._ability_used
            ):
                result.append(target)
        return tuple(result)

    def visible_sight_targets(self, side: Side, piece_id: int) -> tuple[Position, ...]:
        """Цели стационарной атаки только по разрешённой получателю проекции."""
        if (
            self._outcome.finished
            or self.mode is not GameMode.MOBA
            or self._active is not side
            or self._move_used
        ):
            return ()
        query = self._visible_query(side)
        context = query._context()
        result = set()
        for sight in context.mechanics.get(ITEMS).sights:
            if sight.owner is side:
                continue
            prepared = prepare_destroy(context, query._engine, side, piece_id, sight.position)
            if prepared.context is not None and query._finishable(
                prepared.context, side, True, not self._ability_used
            ):
                result.add(sight.position)
        return tuple(sorted(result))

    def resign(self, side: Side) -> ActionResult:
        self.tick()
        if self._outcome.finished:
            return ActionResult(False, "GAME_OVER")
        if not isinstance(side, Side):
            return ActionResult(False, "WRONG_PLAYER")
        winner = side.opponent
        possible = self.mode is GameMode.MOBA or rules.can_mate(self._board, winner)
        self._finish(
            "RESIGNATION" if possible else "RESIGNATION_DRAW",
            winner if possible else None,
        )
        return ActionResult(True, "SUCCESS")

    def legal_moves(self, side: Side, piece_id: int) -> tuple[Position, ...]:
        if self._outcome.finished or side is not self._active:
            return ()
        actor = self._piece(piece_id)
        if actor is None or actor.side is not side:
            return ()
        budget = self.hero_context()
        if self.mode is GameMode.MOBA and not budget.move_available(actor, self._move_used):
            return ()
        return self._targets(actor, self._move_used or budget.uses_ordinary_move(actor))

    def _visible_query(self, viewer: Side) -> "Game":
        state = self._registry.project(
            self._registry.context(
                {p.id: p for p in self.snapshot().pieces}, self._turn, self._mechanics
            ),
            viewer,
        )
        query = copy(self)
        query._board = {p.position: p for p in state.pieces.values() if p.position is not None}
        query._hidden = {p.id: p for p in state.pieces.values() if p.position is None}
        query._mechanics = state.mechanics
        items = state.mechanics.get(ITEMS)
        if items.sights:
            query._mechanics = state.mechanics.with_state(
                ITEMS, replace(items, sights=visible_sights(state, viewer))
            )
        query._engine = ActionEngine(self._registry, validate=False)
        return query

    def visible_legal_moves(self, side: Side, piece_id: int) -> tuple[Position, ...]:
        return self._visible_query(side).legal_moves(side, piece_id)

    def visible_ability_targets(
        self, side: Side, piece_id: int, ability_id: str
    ) -> tuple[Position, ...]:
        return self._visible_query(side).ability_targets(side, piece_id, ability_id)

    def visible_ability_availability(
        self, side: Side, piece_id: int, ability_id: str, borrowed: bool = False
    ) -> ActionResult:
        return self._visible_query(side).ability_availability(side, piece_id, ability_id, borrowed)

    def visible_ability_availability_batch(
        self, side: Side, queries: tuple[tuple[int, str, bool], ...]
    ) -> tuple[ActionResult, ...]:
        """One permitted board projection, with the same pure checks as single queries."""
        if not queries:
            return ()
        query = self._visible_query(side)
        return tuple(
            query.ability_availability(side, piece_id, ability_id, borrowed)
            for piece_id, ability_id, borrowed in queries
        )

    def visible_ability_requests(
        self, side: Side, piece_id: int, ability_id: str, borrowed: bool = False
    ) -> tuple[AbilityRequest, ...]:
        return self._visible_query(side).ability_requests(side, piece_id, ability_id, borrowed)

    @classmethod
    def from_pieces(
        cls,
        pieces: tuple[Piece, ...],
        active: Side = Side.WHITE,
        mode: GameMode = GameMode.MOBA,
        seconds: int = 600,
        clock: Callable[[], int] = monotonic_ns,
        registry: HeroRegistry | None = None,
        castling_rights: rules.Rights | None = None,
        en_passant_target: Position | None = None,
        mechanics: MechanicStates | None = None,
        turn_number: int = 1,
    ) -> "Game":
        if not isinstance(active, Side):
            raise ValueError("Invalid active side")
        game = cls(mode, seconds, clock, registry=registry)
        pieces = tuple(game._registry.initialize(p) for p in pieces)
        states = {p.id: p for p in pieces}
        if len(states) != len(pieces):
            raise ValueError("Duplicate piece ID")
        game._registry.validate(states)
        for side in Side:
            if (
                sum(
                    p.body is Body.KING and p.side is side and p.status is PieceStatus.BOARD
                    for p in pieces
                )
                != 1
            ):
                raise ValueError("Each side must have exactly one board king")
        game._board = {p.position: p for p in pieces if p.position is not None}
        game._hidden = {p.id: p for p in pieces if p.position is None}
        game._active = active
        game._turn = turn_number
        if turn_number < 1:
            raise ValueError("Invalid turn number")
        if mechanics is not None:
            game._mechanics = (
                game._registry.initialize_mechanics(mechanics)
                if game.mode is GameMode.MOBA
                else mechanics
            )
            if game.mode is GameMode.MOBA and not any(
                key == TURN_INCOME for key, _ in mechanics.entries
            ):
                game._mechanics = game._mechanics.with_state(TURN_INCOME, TurnIncomeRules())
        if game.mode is GameMode.MOBA and not any(
            key == ECONOMY_RULES for key, _ in game._mechanics.entries
        ):
            game._mechanics = game._mechanics.with_state(ECONOMY_RULES, EconomyRules())
        if game.mode is GameMode.MOBA and not any(
            key == ITEM_TURN_LIMITS for key, _ in game._mechanics.entries
        ):
            game._mechanics = game._mechanics.with_state(ITEM_TURN_LIMITS, ItemTurnLimits())
        if castling_rights is not None:
            if not isinstance(castling_rights, frozenset) or any(
                not isinstance(right, tuple)
                or len(right) != 2
                or not isinstance(right[0], Side)
                or not isinstance(right[1], bool)
                for right in castling_rights
            ):
                raise ValueError("Invalid castling rights")
            for side, king_side in castling_rights:
                king = game._board.get(Position(rules.home(side), 4))
                rook = game._board.get(Position(rules.home(side), 7 if king_side else 0))
                if (
                    king is None
                    or king.body is not Body.KING
                    or king.side is not side
                    or rook is None
                    or rook.body is not Body.ROOK
                    or rook.side is not side
                ):
                    raise ValueError("Castling right requires home king and rook")
            game._rights = castling_rights
        if en_passant_target is not None:
            ep = en_passant_target
            if not rules.inside(ep) or ep.row not in (2, 5):
                raise ValueError("Invalid en passant target")
            pawn_side = Side.WHITE if ep.row == 2 else Side.BLACK
            direction = 1 if pawn_side is Side.WHITE else -1
            pawn = game._board.get(Position(ep.row + direction, ep.column))
            if (
                ep in game._board
                or (
                    Position(ep.row - direction, ep.column) in game._board
                    and game._registry.requires_empty_en_passant_origin(
                        moba=game.mode is GameMode.MOBA
                    )
                )
                or pawn is None
                or pawn.body is not Body.PAWN
                or pawn.side is not pawn_side
            ):
                raise ValueError("En passant target requires preceding double pawn move")
        game._ep = en_passant_target
        game._mechanics.get(ITEMS).validate_position(pieces, turn_number)
        game._record_position_frame()
        game._registry.validate_context(
            game._registry.context(states, turn_number, game._mechanics, active)
        )
        game._repetitions = Counter({game._key(): 1})
        return game

    def ability_definition(self, ability_id: str) -> AbilityDefinition | None:
        return self._registry.ability_definition(ability_id)

    def _record_position_frame(self) -> None:
        context = self._registry.context(
            {p.id: p for p in (*self._board.values(), *self._hidden.values())},
            self._turn,
            self._mechanics,
            self._active,
        )
        history = self._mechanics.get(POSITION_HISTORY)
        if any(f.turn == self._turn for f in history.frames):
            return
        if not history.frames and not any(
            h(context) for d in self._registry.definitions for h in d.history_requirements
        ):
            return
        frame = PositionFrame(
            self._turn,
            self._active,
            tuple(
                sorted(
                    (p.id, p.position) for p in context.pieces.values() if p.position is not None
                )
            ),
        )
        self._mechanics = self._mechanics.with_state(POSITION_HISTORY, history.add(frame))
        self._events += (
            GameEvent(
                len(self._events) + 1,
                "MECHANIC_EFFECT",
                self._turn,
                effect_type="positionHistory.frame",
                effect_attributes=(("turn", str(self._turn)), ("side", self._active.value))
                + tuple((f"p.{i}", f"{p.row},{p.column}") for i, p in frame.positions),
            ),
        )

    def hero_context(self) -> HeroActionContext:
        return self._registry.context(
            {p.id: p for p in self._context().pieces}, self._turn, self._mechanics, self._active
        )

    def hero_definition(self, hero_id: str) -> HeroDefinition | None:
        return self._registry.get(hero_id)

    def _context(self) -> Context:
        return Context(
            tuple((*self._board.values(), *self._hidden.values())),
            self._rights,
            self._ep,
            self._mechanics,
            self._turn,
        )

    def _publish(self, prepared: Prepared) -> None:
        context = prepared.context
        assert context is not None
        self._board = context.board
        self._hidden = (
            {p.id: p for p in context.pieces if p.position is None}
            if self.mode is GameMode.MOBA
            else {}
        )
        self._rights, self._ep = context.rights, context.ep
        self._mechanics = context.mechanics
        self._prune_items()
        self._events += tuple(
            replace(e, id=len(self._events) + i + 1, turn_number=self._turn)
            for i, e in enumerate(prepared.events)
        )

    def _prune_items(self) -> None:
        items = self._mechanics.get(ITEMS)
        if items.inventory or items.roots or items.immunities or items.resting_pawns:
            living = {
                p.id
                for p in (*self._board.values(), *self._hidden.values())
                if p.status not in REMOVED
            }
            kept = items.retain_holders(living)
            if kept != items:
                self._mechanics = self._mechanics.with_state(ITEMS, kept)

    def ability_availability(
        self, side: Side, piece_id: int, ability_id: str, borrowed: bool = False
    ) -> ActionResult:
        if self._outcome.finished:
            return ActionResult(False, "GAME_OVER")
        if side is not self._active:
            return ActionResult(False, "WRONG_PLAYER")
        if self.mode is not GameMode.MOBA:
            return ActionResult(False, "UNSUPPORTED_ACTION")
        if self._ability_used:
            return ActionResult(False, "ABILITY_ALREADY_USED")
        code = self._engine.availability(self._context(), side, piece_id, ability_id, borrowed)
        return ActionResult(code == "SUCCESS", code)

    def cast(
        self,
        side: Side,
        piece_id: int,
        ability_id: str,
        target: Position | None = None,
        destination: Position | None = None,
        borrowed: bool = False,
    ) -> ActionResult:
        rejected = self._guard(side)
        if rejected is not None:
            return rejected
        ready = self.ability_availability(side, piece_id, ability_id, borrowed)
        if not ready.accepted:
            return ready
        prepared = self._engine.ability(
            self._context(),
            side,
            AbilityRequest(piece_id, ability_id, target, destination, borrowed),
        )
        if prepared.context is None:
            return ActionResult(False, prepared.code)
        if not self._finishable(
            prepared.context, side, self._move_used or prepared.finishes_turn, False
        ):
            return ActionResult(
                False,
                "NO_MOVE_AFTER_ABILITY" if not self._move_used else "KING_IN_CHECK",
            )
        self.tick()
        if self._outcome.finished:
            return ActionResult(False, "GAME_OVER")
        self._publish(prepared)
        self._ability_used = not self._mechanics.get(SANDBOX).enabled
        self._move_used = self._move_used or any(e.kind == "MOVE" for e in prepared.events)
        if prepared.finishes_turn:
            self._advance()
        self._version += 1
        return ActionResult(True, "SUCCESS")

    def _requests(
        self, context: Context, piece_id: int, ability_id: str, borrowed: bool = False
    ) -> tuple[AbilityRequest, ...]:
        ability = self.ability_definition(ability_id)
        if ability is None:
            return ()
        actor = next(p for p in context.pieces if p.id == piece_id)
        hero_context = self._registry.context(
            {p.id: p for p in context.pieces}, context.turn_number, context.mechanics, actor.side
        )
        owner = self._registry.ability_owner(hero_context, actor, ability_id, borrowed)
        factory = getattr(owner.behavior, "requests", None) if owner else None
        if factory is not None:
            return tuple(factory(hero_context, actor, ability_id, borrowed))
        if ability.selection == "NONE":
            return (AbilityRequest(piece_id, ability_id, None, borrowed=borrowed),)
        candidates = getattr(owner.behavior, "candidate_targets", None) if owner else None
        targets = (
            tuple(candidates(actor))
            if candidates is not None
            else tuple(Position(r, c) for r in range(8) for c in range(8))
        )
        if ability.selection == "TARGET_AND_DESTINATION":
            return tuple(
                AbilityRequest(piece_id, ability_id, target, dest, borrowed)
                for target in targets
                for dest in targets
            )
        return tuple(
            AbilityRequest(piece_id, ability_id, target, borrowed=borrowed) for target in targets
        )

    def ability_requests(
        self, side: Side, piece_id: int, ability_id: str, borrowed: bool = False
    ) -> tuple[AbilityRequest, ...]:
        if not self.ability_availability(side, piece_id, ability_id, borrowed).accepted:
            return ()
        requests = []
        for request in self._requests(self._context(), piece_id, ability_id, borrowed):
            prepared = self._engine.ability(self._context(), side, request)
            if prepared.context is not None and self._finishable(
                prepared.context,
                side,
                self._move_used
                or request.destination is not None
                and any(e.kind == "MOVE" for e in prepared.events),
                False,
            ):
                requests.append(request)
        return tuple(requests)

    def ability_destinations(
        self, side: Side, piece_id: int, ability_id: str, target: Position, borrowed: bool = False
    ) -> tuple[Position, ...]:
        return tuple(
            sorted(
                {
                    r.destination
                    for r in self.ability_requests(side, piece_id, ability_id, borrowed)
                    if r.target == target and r.destination is not None
                }
            )
        )

    def visible_ability_destinations(
        self, side: Side, piece_id: int, ability_id: str, target: Position, borrowed: bool = False
    ) -> tuple[Position, ...]:
        return self._visible_query(side).ability_destinations(
            side, piece_id, ability_id, target, borrowed
        )

    def ability_targets(
        self, side: Side, piece_id: int, ability_id: str, borrowed: bool = False
    ) -> tuple[Position, ...]:
        return tuple(
            sorted(
                {
                    r.target
                    for r in self.ability_requests(side, piece_id, ability_id, borrowed)
                    if r.target is not None
                }
            )
        )

    def _finishable(
        self, context: Context, side: Side, move_used: bool, ability_remaining: bool
    ) -> bool:
        pending = deque([(context, move_used, ability_remaining)])
        visited: set[object] = set()
        while pending:
            context, move_used, ability_remaining = pending.popleft()
            if move_used and not self._in_check(
                self._ending_context(context, side, decrement_blindness=False), side
            ):
                return True
            key = continuation_key(context, move_used, ability_remaining)
            if key is not None:
                if key in visited:
                    continue
                visited.add(key)
            if hopeless_king_contact(context, side, move_used):
                continue
            move_context = self._registry.context(
                {p.id: p for p in context.pieces}, context.turn_number, context.mechanics, side
            )
            # Sandbox can end without an ordinary move when exercising a separate step.
            if (
                not move_used
                and context.mechanics.get(SANDBOX).enabled
                and any(
                    not move_context.uses_ordinary_move(p)
                    for p in context.board.values()
                    if p.side is side
                )
                and not self._in_check(
                    self._ending_context(context, side, decrement_blindness=False), side
                )
            ):
                return True
            for p in context.board.values():
                if p.side is not side or not move_context.move_available(p, move_used):
                    continue
                next_used = move_used or move_context.uses_ordinary_move(p)
                for row in range(8):
                    for column in range(8):
                        promotion = (
                            Body.QUEEN
                            if p.body is Body.PAWN and row == (7 if side is Side.WHITE else 0)
                            else None
                        )
                        prepared = self._engine.move(
                            context, side, p.id, Position(row, column), promotion
                        )
                        if prepared.context is not None:
                            # Preserve the fast normal-move path before expanding items.
                            if next_used and not self._in_check(
                                self._ending_context(
                                    prepared.context, side, decrement_blindness=False
                                ),
                                side,
                            ):
                                return True
                            pending.append((prepared.context, next_used, ability_remaining))
            if ability_remaining:
                for p in context.board.values():
                    definition = self._registry.get(p.hero_id)
                    if p.side is not side or definition is None:
                        continue
                    channels = [(a.id, False) for a in definition.abilities]
                    copied = dict(context.mechanics.get(SPELLS).borrowed).get(p.id)
                    if copied is not None:
                        channels.append((copied.ability_id, True))
                    for ability_id, borrowed in channels:
                        if (
                            self._engine.availability(context, side, p.id, ability_id, borrowed)
                            != "SUCCESS"
                        ):
                            continue
                        for request in self._requests(context, p.id, ability_id, borrowed):
                            prepared = self._engine.ability(context, side, request)
                            if prepared.context is not None:
                                pending.append(
                                    (prepared.context, move_used or prepared.finishes_turn, False)
                                )
            for following, ordinary_used in item_continuations(
                context, self._engine, side, move_used, ability_remaining
            ):
                pending.append((following, ordinary_used, ability_remaining))

        return False

    def _ending_context(
        self, context: Context, side: Side, decrement_blindness: bool = True
    ) -> Context:
        phase = LifecyclePhase.END_TURN if decrement_blindness else LifecyclePhase.CAN_END
        result = self._registry.lifecycle(
            HeroActionContext(
                {p.id: p for p in context.pieces},
                context.turn_number,
                context.mechanics,
            ),
            side,
            phase,
        )
        mechanics = result.mechanics
        items = mechanics.get(ITEMS)
        if any(branch.expires_on_turn == context.turn_number + 1 for branch in items.branches):
            mechanics = mechanics.with_state(ITEMS, items.expire(context.turn_number + 1))
        return replace(context, pieces=tuple(result.pieces.values()), mechanics=mechanics)

    def _in_check(self, context: Context, side: Side) -> bool:
        effects = self._registry.context(
            {p.id: p for p in context.pieces}, context.turn_number, context.mechanics
        )
        return rules.in_check(
            context.board,
            side,
            effects.movement_obstacles(side.opponent),
            effects.attack_disabled,
            effects.passage,
        )

    def _piece(self, piece_id: int) -> Piece | None:
        return next((p for p in self._board.values() if p.id == piece_id), None)

    def _targets(self, piece: Piece, move_used_after: bool = True) -> tuple[Position, ...]:
        targets = []
        for row in range(8):
            for column in range(8):
                target = Position(row, column)
                promotion = (
                    Body.QUEEN
                    if piece.body is Body.PAWN and row == (7 if piece.side is Side.WHITE else 0)
                    else None
                )
                prepared = self._engine.move(
                    self._context(),
                    piece.side,
                    piece.id,
                    target,
                    promotion,
                    self.mode is GameMode.MOBA,
                )
                if prepared.context is not None and (
                    self.mode is not GameMode.MOBA
                    or self._finishable(
                        prepared.context, piece.side, move_used_after, not self._ability_used
                    )
                ):
                    targets.append(target)
        return tuple(targets)

    def _advance(self) -> None:
        ending_effect = self._registry.lifecycle_effect(
            self._registry.context(
                {p.id: p for p in self._context().pieces}, self._turn, self._mechanics, self._active
            ),
            self._active,
            LifecyclePhase.END_TURN,
        )
        ending_pieces = {p.id: p for p in self._context().pieces}
        ending_pieces.update((p.id, p) for p in ending_effect.updates)
        ending = replace(
            self._context(),
            pieces=tuple(ending_pieces.values()),
            mechanics=ending_effect.mechanics or self._mechanics,
        )
        self._board = ending.board
        self._hidden = {p.id: p for p in ending.pieces if p.position is None}
        self._mechanics = ending.mechanics
        for event in ending_effect.events:
            self._events += (replace(event, id=len(self._events) + 1, turn_number=self._turn),)
        self._events += (GameEvent(len(self._events) + 1, "END_TURN", self._turn),)
        self._active = self._active.opponent
        self._turn += 1
        items = self._mechanics.get(ITEMS)
        if items.branches or items.sights or items.immunities or items.resting_pawns:
            remaining = items.expire(self._turn)
            if remaining != items:
                self._mechanics = self._mechanics.with_state(ITEMS, remaining)
        self._ability_used = False
        begin = self._registry.lifecycle(
            HeroActionContext(
                {p.id: p for p in (*self._board.values(), *self._hidden.values())},
                self._turn,
                self._mechanics,
            ),
            self._active,
            LifecyclePhase.BEGIN_TURN,
        )
        self._board = {p.position: p for p in begin.pieces.values() if p.position is not None}
        self._hidden = {p.id: p for p in begin.pieces.values() if p.position is None}
        self._mechanics = begin.mechanics
        self._prune_items()
        self._move_used = False
        self._record_position_frame()
        self._evaluate()
        if self._outcome.finished:
            return
        pending = self._mechanics.get(TURN_FLOW).pending
        if pending is not None and pending.turn == self._turn and pending.side is self._active:
            if not self._outcome.finished:
                self._mechanics = self._mechanics.with_state(TURN_FLOW, TurnFlowState())
                self._events += (
                    GameEvent(
                        len(self._events) + 1,
                        "MECHANIC_EFFECT",
                        self._turn,
                        pending.source,
                        effect_type="turnFlow.skipped",
                        effect_attributes=(
                            ("source", str(pending.source)),
                            ("turn", str(pending.turn)),
                            ("side", pending.side.value),
                        ),
                    ),
                )
                self._ep = None
                self._advance()
                return
        self._repetitions[self._key()] += 1
        self._evaluate()

    def _evaluate(self) -> None:
        has_turn = (
            self._finishable(self._context(), self._active, False, True)
            if self.mode is GameMode.MOBA
            else any(self._targets(p) for p in self._board.values() if p.side is self._active)
        )
        if not has_turn:
            check = self._in_check(self._context(), self._active)
            self._finish(
                "CHECKMATE" if check else "STALEMATE",
                self._active.opponent if check else None,
            )
        elif self.mode is GameMode.CLASSIC:
            if not any(rules.can_mate(self._board, s) for s in Side):
                self._finish("INSUFFICIENT_MATERIAL", None)
            elif self._halfmove >= 150:
                self._finish("SEVENTY_FIVE_MOVE_RULE", None)
            elif self._repetitions[self._key()] >= 5:
                self._finish("FIVEFOLD_REPETITION", None)

    def _key(self) -> tuple[object, ...]:
        # Java includes en-passant only when a legal capture exists.
        ep = self._ep
        if ep is not None and not any(
            p.side is self._active
            and p.body is Body.PAWN
            and rules.preview(self._board, self._rights, ep, p.side, p, ep, None).board is not None
            for p in self._board.values()
        ):
            ep = None
        pieces = tuple(
            sorted(
                (p.position.row, p.position.column, p.side.value, p.body.value)
                for p in self._board.values()
                if p.position is not None
            )
        )
        return pieces, self._active, self._rights, ep

    def _finish(self, reason: str, winner: Side | None) -> None:
        self._outcome = Outcome(winner, reason)
        self._version += 1
