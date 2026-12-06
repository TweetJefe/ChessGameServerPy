"""Recipient-specific information and a room-local permitted event history."""

from bisect import bisect_right
from dataclasses import dataclass, field, replace

from mobachess_core.hero.clownganger.mechanic import CLOWN
from mobachess_core.hero.context import HeroActionContext
from mobachess_core.hero.defaults import default_registry
from mobachess_core.hero.faun.mechanic import FAUN
from mobachess_core.hero.moleminer.mines import MINES
from mobachess_core.state.models import Body, GameEvent, GameSnapshot, Position, Side


def reveals(context: HeroActionContext, viewer: Side, square: Position, kind: str) -> bool:
    assert context.registry is not None
    return context.registry.reveals(context, viewer, square, kind)


def hidden_ids(state: GameSnapshot, viewer: Side) -> frozenset[int]:
    invisible = dict(state.mechanics.get(FAUN).invisible)
    context = visibility_context(state)
    return frozenset(
        p.id
        for p in state.pieces
        if p.side is not viewer
        and p.id in invisible
        and (p.position is None or not reveals(context, viewer, p.position, "INVISIBILITY"))
    )


def visibility_context(state: GameSnapshot) -> HeroActionContext:
    return default_registry().context(
        {p.id: p for p in state.pieces}, state.turn_number, state.mechanics, state.active
    )


def disguised_ids(state: GameSnapshot, viewer: Side) -> frozenset[int]:
    sides = {p.id: p.side for p in state.pieces}
    return frozenset(
        identity
        for origin in state.mechanics.get(CLOWN).illusions
        if sides[origin.source_id] is not viewer
        for identity in (origin.id, origin.source_id)
    )


def event_allowed(event: GameEvent, state: GameSnapshot, viewer: Side) -> bool:
    if event.effect_type == "positionHistory.frame":
        return False
    sides = {p.id: p.side for p in state.pieces}
    for origin in state.mechanics.get(CLOWN).illusions:
        if sides[origin.source_id] is not viewer and event.turn_number >= origin.born_turn:
            if event.actor_id in (origin.id, origin.source_id) or event.target_id == origin.id:
                return False
    if event.ability_id == "PLANT_MINE" and sides.get(event.actor_id or 0) is not viewer:
        return False
    concealed = hidden_ids(state, viewer)
    return event.actor_id not in concealed and event.target_id not in concealed


def project_event(event: GameEvent, state: GameSnapshot, viewer: Side) -> GameEvent | None:
    """Project compound effects as well as their outer actor/target fields."""
    if not event_allowed(event, state, viewer):
        return None
    concealed = hidden_ids(state, viewer)
    attributes = dict(event.effect_attributes)
    for reference in ("caster", "corpse", "victim", "source", "target"):
        value = attributes.get(reference, "")
        if value.isdigit() and int(value) in concealed:
            attributes[reference] = ""
    for key in ("random", "seed", "randomState", "initialSeed", "random_state", "initial_seed"):
        attributes.pop(key, None)
    key, id_column, width = (
        ("trees", 1, 6) if event.effect_type == "leshy.wooded" else ("placements", 0, 5)
    )
    if key in attributes:
        permitted = []
        try:
            for row in attributes[key].split(";"):
                if not row:
                    continue
                columns = row.split(",")
                if len(columns) != width:
                    return None
                if int(columns[id_column]) not in concealed:
                    permitted.append(row)
        except ValueError:
            return None
        if not permitted:
            return None
        attributes[key] = ";".join(permitted)
    return replace(event, effect_attributes=tuple(attributes.items()))


@dataclass
class RecipientEventHistory:
    """Never republish private movement when invisibility later expires.

    This history belongs to one live room. Resume uses the same history; it is
    separate from the complete authoritative game journal used for results.
    """

    high_water: int = 0
    white: tuple[GameEvent, ...] = field(default=())
    black: tuple[GameEvent, ...] = field(default=())

    def observe(self, state: GameSnapshot) -> None:
        if not state.events or state.events[-1].id <= self.high_water:
            return
        # Core event IDs are increasing; recovery validates this invariant.
        start = bisect_right(state.events, self.high_water, key=lambda event: event.id)
        fresh = state.events[start:]
        self.white = (
            *self.white,
            *(p for e in fresh if (p := project_event(e, state, Side.WHITE)) is not None),
        )[-128:]
        self.black = (
            *self.black,
            *(p for e in fresh if (p := project_event(e, state, Side.BLACK)) is not None),
        )[-128:]
        self.high_water = max(e.id for e in fresh)

    def for_side(self, side: Side) -> tuple[GameEvent, ...]:
        return self.white if side is Side.WHITE else self.black


def public_rejection(
    code: str,
    state: GameSnapshot,
    viewer: Side,
    actor_id: int | None = None,
    destination: Position | None = None,
) -> str:
    """Keep private target and trap kinds out of command receipts.

    Authoritative legality is unchanged. An attempted action can still fail;
    the receipt does not name a concealed object as the reason.
    """
    if code == "TARGET_INVISIBLE":
        return "INVALID_ABILITY_TARGET"
    if code == "KING_IMMUNE" and destination is not None:
        pieces = {p.id: p for p in state.pieces}
        actor = pieces.get(actor_id or 0)
        if actor is not None and actor.body is Body.KING and actor.position is not None:
            path = [destination]
            if abs(destination.column - actor.position.column) == 2:
                step = 1 if destination.column > actor.position.column else -1
                path.append(Position(actor.position.row, actor.position.column + step))
            mines = dict(state.mechanics.get(MINES).cells)
            if any(
                square in mines and pieces[mines[square].owner_id].side is not viewer
                for square in path
            ):
                return "COMMAND_REJECTED"
    return code
