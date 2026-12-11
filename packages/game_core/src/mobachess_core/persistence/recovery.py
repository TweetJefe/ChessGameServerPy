"""Full authoritative checkpoints. No viewer projection or portable monotonic timestamps."""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, is_dataclass
from types import FunctionType, MappingProxyType
from typing import TYPE_CHECKING, Any

from mobachess_core.draft.catalog import DraftCatalog
from mobachess_core.draft.state import CURRENT_DRAFT_RULES, Action, CompletedDraft, Kind, Phase
from mobachess_core.economy.gold import GOLD
from mobachess_core.hero.ares.definition import definition as ares
from mobachess_core.hero.bolotnik.definition import definition as bolotnik
from mobachess_core.hero.bountycrow.definition import definition as crow
from mobachess_core.hero.chronomlin.definition import definition as chronomlin
from mobachess_core.hero.clownganger.definition import ILLUSION_DEFINITION
from mobachess_core.hero.clownganger.definition import definition as clown
from mobachess_core.hero.ebisu.definition import definition as pudge
from mobachess_core.hero.faun.definition import definition as faun
from mobachess_core.hero.ginseng.definition import definition as ginseng
from mobachess_core.hero.izba.definition import BABA_YAGA
from mobachess_core.hero.izba.definition import definition as izba
from mobachess_core.hero.kikimora.definition import definition as kikimora
from mobachess_core.hero.leshy.definition import definition as leshy
from mobachess_core.hero.lumeshard.definition import definition as lumeshard
from mobachess_core.hero.moleminer.definition import definition as moleminer
from mobachess_core.hero.phoenix.definition import definition as phoenix
from mobachess_core.hero.registry import HeroRegistry
from mobachess_core.hero.shiva.definition import definition as shiva
from mobachess_core.hero.strix.definition import definition as strix
from mobachess_core.hero.sunwukong.definition import definition as wukong
from mobachess_core.hero.supernova.definition import definition as supernova
from mobachess_core.hero.zeus.definition import definition as zeus
from mobachess_core.items.state import ITEMS
from mobachess_core.state.models import Body, GameMode, GameSnapshot, PieceStatus, Position, Side

if TYPE_CHECKING:
    from mobachess_core.core.game import Game
    from mobachess_core.draft.session import MatchDraft


# Only local factories are executable. Checkpoint values never select a module to import.
RULE_FACTORIES: dict[str, Callable[..., Any]] = {
    "PUDGE": pudge,
    "LUMESHARD": lumeshard,
    "BOUNTY_CROW": crow,
    "ARES": ares,
    "ZEUS": zeus,
    "CHRONOMLIN": chronomlin,
    "KIKIMORA": kikimora,
    "FAUN": faun,
    "BOLOTNIK": bolotnik,
    "MOLEMINER": moleminer,
    "IZBA": izba,
    "LESHY": leshy,
    "PHOENIX": phoenix,
    "SUPERNOVA": supernova,
    "GINSENG": ginseng,
    "STRIX": strix,
    "SHIVA": shiva,
    "SUN_WUKONG": wukong,
    "CLOWNGANGER": clown,
}
HELPERS = {"BABA_YAGA": BABA_YAGA, "ILLUSION": ILLUSION_DEFINITION}
LEGACY_DRAFT_PREPARATION_NS = 15_000_000_000


@dataclass(frozen=True)
class GameState:
    mode: GameMode
    snapshot: GameSnapshot
    halfmove_clock: int
    repetitions: tuple[tuple[tuple[object, ...], int], ...]
    board_order: tuple[int, ...]
    hidden_order: tuple[int, ...]
    hero_rules: tuple[tuple[str, object], ...]

    def __post_init__(self) -> None:
        for field in ("repetitions", "hero_rules"):
            object.__setattr__(self, field, tuple((k, v) for k, v in getattr(self, field)))
        object.__setattr__(self, "board_order", tuple(self.board_order))
        object.__setattr__(self, "hidden_order", tuple(self.hidden_order))


@dataclass(frozen=True)
class MatchDraftState:
    catalog: DraftCatalog
    phase: Phase
    step: int
    bans: tuple[str, ...]
    rosters: Mapping[Side, tuple[str, ...]]
    reserve_ns: Mapping[Side, int]
    assignments: Mapping[Position, str]
    actions: tuple[Action, ...]
    completed: CompletedDraft | None
    elapsed_ns: int
    rules_version: str = CURRENT_DRAFT_RULES

    def __post_init__(self) -> None:
        object.__setattr__(self, "bans", tuple(self.bans))
        object.__setattr__(self, "actions", tuple(self.actions))
        object.__setattr__(
            self, "rosters", MappingProxyType({s: tuple(v) for s, v in self.rosters.items()})
        )
        object.__setattr__(self, "reserve_ns", MappingProxyType(dict(self.reserve_ns)))
        object.__setattr__(self, "assignments", MappingProxyType(dict(self.assignments)))


def _same_local(left: object, right: object) -> bool:
    if left is right:
        return True
    if type(left) is not type(right):
        return False
    if isinstance(left, FunctionType) and isinstance(right, FunctionType):
        return (
            left.__code__ is right.__code__
            and left.__globals__ is right.__globals__
            and left.__defaults__ == right.__defaults__
            and left.__kwdefaults__ == right.__kwdefaults__
            and tuple(c.cell_contents for c in left.__closure__ or ())
            == tuple(c.cell_contents for c in right.__closure__ or ())
        )
    if is_dataclass(left) and not isinstance(left, type):
        return all(_same_local(getattr(left, f.name), getattr(right, f.name)) for f in fields(left))
    if isinstance(left, tuple) and isinstance(right, tuple):
        return len(left) == len(right) and all(
            _same_local(a, b) for a, b in zip(left, right, strict=True)
        )
    return bool(left == right)


def restore_registry(profile: tuple[tuple[str, object], ...]) -> HeroRegistry:
    if (
        len(profile) != len(RULE_FACTORIES) + len(HELPERS)
        or {i for i, _ in profile} != RULE_FACTORIES.keys() | HELPERS.keys()
    ):
        raise ValueError("Unsupported recovery hero registry")
    definitions = []
    for hero_id, parameters in profile:
        if hero_id in HELPERS:
            if parameters is not None:
                raise ValueError("Helper has no configurable rules")
            definitions.append(HELPERS[hero_id])
        else:
            factory = RULE_FACTORIES[hero_id]
            expected_type = type(getattr(factory().behavior, "rules"))
            if type(parameters) is not expected_type:
                raise ValueError("Wrong recovery hero rules type")
            definitions.append(factory(parameters))
    return HeroRegistry(tuple(definitions))


def registry_profile(registry: HeroRegistry) -> tuple[tuple[str, object], ...]:
    profile = tuple((d.id, getattr(d.behavior, "rules", None)) for d in registry.definitions)
    canonical = restore_registry(profile)
    if not _same_local(registry.definitions, canonical.definitions) or not _same_local(
        registry._lifecycle_hooks, canonical._lifecycle_hooks
    ):
        raise ValueError("Custom recovery callbacks are unsupported")
    return profile


def export_game(game: "Game") -> GameState:
    if not game._engine.validate:
        raise ValueError("Cannot checkpoint a viewer query")
    return GameState(
        game.mode,
        game.snapshot(),
        game._halfmove,
        tuple(game._repetitions.items()),
        tuple(p.id for p in game._board.values()),
        tuple(game._hidden),
        registry_profile(game._registry),
    )


def _positive_int(value: object, minimum: int = 0) -> bool:
    return type(value) is int and value >= minimum


def _validate_repetition(key: tuple[object, ...], count: int) -> None:
    if not _positive_int(count, 1) or len(key) != 4:
        raise ValueError("Invalid repetition counter")
    pieces, active, rights, ep = key
    if (
        not isinstance(pieces, tuple)
        or not isinstance(active, Side)
        or not isinstance(rights, frozenset)
        or ep is not None
        and not isinstance(ep, Position)
    ):
        raise ValueError("Invalid repetition key")
    for cell in pieces:
        if not isinstance(cell, tuple) or len(cell) != 4:
            raise ValueError("Invalid repetition square")
        row, column, side, body = cell
        if (
            not _positive_int(row)
            or not _positive_int(column)
            or row > 7
            or column > 7
            or type(side) is not str
            or type(body) is not str
            or side not in {s.value for s in Side}
            or body not in {b.value for b in Body}
        ):
            raise ValueError("Invalid repetition piece")
    if len({cell[:2] for cell in pieces}) != len(pieces):
        raise ValueError("Duplicate historical repetition square")
    if ep is not None and (not 0 <= ep.row < 8 or not 0 <= ep.column < 8):
        raise ValueError("Invalid historical en passant square")
    for right in rights:
        if (
            not isinstance(right, tuple)
            or len(right) != 2
            or not isinstance(right[0], Side)
            or type(right[1]) is not bool
        ):
            raise ValueError("Invalid historical castling right")


def restore_game(state: GameState, clock: Callable[[], int]) -> "Game":
    from mobachess_core.core.action_engine import ActionEngine
    from mobachess_core.core.game import Game
    from mobachess_core.rules import chess as rules

    if (
        not isinstance(state, GameState)
        or not isinstance(state.mode, GameMode)
        or not isinstance(state.snapshot, GameSnapshot)
    ):
        raise ValueError("Invalid game recovery state")
    snapshot = state.snapshot
    registry = restore_registry(state.hero_rules)
    if (
        not all(
            (
                _positive_int(snapshot.version, 1),
                _positive_int(snapshot.turn_number, 1),
                _positive_int(state.halfmove_clock),
                _positive_int(snapshot.clock.white_ns),
                _positive_int(snapshot.clock.black_ns),
            )
        )
        or not isinstance(snapshot.active, Side)
        or type(snapshot.move_used) is not bool
        or type(snapshot.ability_used) is not bool
    ):
        raise ValueError("Invalid game recovery counters")
    if snapshot.clock.running_side != (None if snapshot.outcome.finished else snapshot.active):
        raise ValueError("Invalid running clock")
    pieces = {p.id: p for p in snapshot.pieces}
    if len(pieces) != len(snapshot.pieces):
        raise ValueError("Duplicate recovery piece")
    snapshot.mechanics.get(ITEMS).validate_position(snapshot.pieces, snapshot.turn_number)
    registry.validate_context(
        registry.context(pieces, snapshot.turn_number, snapshot.mechanics, snapshot.active)
    )
    if any(
        sum(
            p.body is Body.KING and p.side is side and p.status is PieceStatus.BOARD
            for p in pieces.values()
        )
        != 1
        for side in Side
    ):
        raise ValueError("Recovery requires both kings")
    for order, expected in (
        (state.board_order, {p.id for p in pieces.values() if p.position is not None}),
        (state.hidden_order, {p.id for p in pieces.values() if p.position is None}),
    ):
        if len(order) != len(set(order)) or set(order) != expected:
            raise ValueError("Recovery piece order differs from state")
    board = {pieces[i].position: pieces[i] for i in state.board_order}
    for right in snapshot.castling_rights:
        if (
            not isinstance(right, tuple)
            or len(right) != 2
            or not isinstance(right[0], Side)
            or type(right[1]) is not bool
        ):
            raise ValueError("Invalid recovery castling right")
    ep = snapshot.en_passant_target
    if ep is not None:
        if not rules.inside(ep) or ep.row not in (2, 5):
            raise ValueError("Invalid recovery en passant")
        side = Side.WHITE if ep.row == 2 else Side.BLACK
        direction = 1 if side is Side.WHITE else -1
        pawn = board.get(Position(ep.row + direction, ep.column))
        if (
            ep in board
            or (
                Position(ep.row - direction, ep.column) in board
                and registry.requires_empty_en_passant_origin(moba=state.mode is GameMode.MOBA)
            )
            or pawn is None
            or pawn.body is not Body.PAWN
            or pawn.side is not side
        ):
            raise ValueError("Recovery en passant pawn is missing")
    if tuple(e.id for e in snapshot.events) != tuple(range(1, len(snapshot.events) + 1)) or any(
        not 1 <= e.turn_number <= snapshot.turn_number for e in snapshot.events
    ):
        raise ValueError("Invalid recovery event sequence")
    if (
        snapshot.white_halves != snapshot.mechanics.get(GOLD).white_halves
        or snapshot.black_halves != snapshot.mechanics.get(GOLD).black_halves
    ):
        raise ValueError("Recovery economy differs")
    for key, count in state.repetitions:
        _validate_repetition(key, count)
    if len(dict(state.repetitions)) != len(state.repetitions) or not state.repetitions:
        raise ValueError("Invalid recovery repetition identities")
    game = object.__new__(Game)
    game.mode = state.mode
    game._registry, game._engine = registry, ActionEngine(registry)
    game._board = {
        p.position: p for p in (pieces[i] for i in state.board_order) if p.position is not None
    }
    game._hidden = {i: pieces[i] for i in state.hidden_order}
    game._ability_used, game._move_used = snapshot.ability_used, snapshot.move_used
    game._events, game._mechanics = snapshot.events, snapshot.mechanics
    game._active, game._turn, game._version = (
        snapshot.active,
        snapshot.turn_number,
        snapshot.version,
    )
    game._remaining = {Side.WHITE: snapshot.clock.white_ns, Side.BLACK: snapshot.clock.black_ns}
    game._outcome, game._rights, game._ep = snapshot.outcome, snapshot.castling_rights, ep
    game._halfmove, game._repetitions = state.halfmove_clock, Counter(dict(state.repetitions))
    game._clock, game._last_update = clock, clock()
    return game


def export_draft(draft: "MatchDraft") -> MatchDraftState:
    return MatchDraftState(
        draft.catalog,
        draft._phase,
        draft._step,
        tuple(draft._bans),
        {s: tuple(v) for s, v in draft._rosters.items()},
        draft._reserve,
        draft._assignments,
        tuple(draft._actions),
        draft._completed,
        draft._last_read - draft._started,
        draft._rules_version,
    )


def restore_draft(state: MatchDraftState, clock: Callable[[], int]) -> "MatchDraft":
    from mobachess_core.draft.session import ACTION_NS, PREPARATION_NS, MatchDraft

    if (
        not isinstance(state, MatchDraftState)
        or not _positive_int(state.elapsed_ns)
        or not _positive_int(state.step)
        or state.step > len(MatchDraft.order(state.rules_version))
    ):
        raise ValueError("Invalid draft recovery counters")
    now = [0]
    draft = MatchDraft(
        clock=lambda: now[0], catalog=state.catalog, rules_version=state.rules_version
    )
    for action in state.actions:
        if not _positive_int(action.elapsed_ns) or action.index != draft._step:
            raise ValueError("Invalid draft action sequence")
        now[0] += action.elapsed_ns
        if action.automatic:
            draft.tick()
        else:
            result = (
                draft.ban(action.side, action.hero)
                if action.kind is Kind.BAN
                else draft.pick(action.side, action.hero)
            )
            if not result.accepted:
                raise ValueError("Invalid draft historical choice")
        if not draft._actions or draft._actions[-1] != action:
            raise ValueError("Draft historical action differs")
    if (
        tuple(draft._actions) != state.actions
        or tuple(draft._bans) != state.bans
        or {s: tuple(v) for s, v in draft._rosters.items()} != dict(state.rosters)
        or draft._reserve != dict(state.reserve_ns)
        or draft._step != state.step
    ):
        raise ValueError("Draft recovery differs from action history")
    if state.phase is Phase.SELECTION:
        if (
            draft._phase is not Phase.SELECTION
            or state.assignments
            or state.completed is not None
            or state.elapsed_ns >= ACTION_NS + draft._reserve[draft._order[draft._step].side]
        ):
            raise ValueError("Invalid selection recovery phase")
    else:
        if draft._phase is not Phase.PREPARATION:
            raise ValueError("Preparation requires a complete selection")
        for square, hero in state.assignments.items():
            side = next((s for s in Side if hero in draft._rosters[s]), None)
            if side is None or not draft.place(side, hero, square).accepted:
                raise ValueError("Invalid restored draft placement")
        if len(draft._assignments) != len(state.assignments):
            raise ValueError("Duplicate restored draft hero")
        if state.phase is Phase.PREPARATION:
            if state.completed is not None or state.elapsed_ns >= PREPARATION_NS:
                raise ValueError("Overdue draft preparation")
        elif state.phase is Phase.COMPLETE:
            if state.elapsed_ns < min(PREPARATION_NS, LEGACY_DRAFT_PREPARATION_NS):
                raise ValueError("Premature draft completion")
            now[0] += state.elapsed_ns
            draft.tick()
            if draft._phase is Phase.PREPARATION:
                # V1 checkpoints do not carry the preparation budget. A valid
                # historical 15-second completion must stay completed after
                # the online default changes, with the same verified lineup.
                draft._finish_preparation()
            if draft._completed != state.completed or draft._assignments != dict(state.assignments):
                raise ValueError("Draft completed state differs")
        else:
            raise ValueError("Invalid draft recovery phase")
    anchor = clock()
    draft._clock, draft._last_read, draft._started = clock, anchor, anchor - state.elapsed_ns
    return draft
