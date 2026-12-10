"""Pure recipient-specific draft observations; no clock sampling or transitions."""

from mobachess_core.draft.catalog import QUOTAS
from mobachess_core.draft.session import MatchDraft
from mobachess_core.draft.state import Phase
from mobachess_core.state.models import Position, Side

from .service import DraftService


def _square(position: Position) -> dict[str, int]:
    return {"row": position.row, "column": position.column}


def draft_view(service: DraftService, viewer_side: Side) -> dict[str, object]:
    snapshot = service.snapshot()
    expected = snapshot.expected
    own_turn = (
        snapshot.phase is Phase.SELECTION and expected is not None and expected.side is viewer_side
    )
    owner = {hero: side for side, heroes in snapshot.rosters.items() for hero in heroes}
    return {
        "phase": snapshot.phase.value,
        "step": snapshot.step,
        "viewer_side": viewer_side.value,
        "expected": None
        if expected is None
        else {"side": expected.side.value, "kind": expected.kind.value},
        "catalog": [
            {
                "id": descriptor.id,
                "display_name": descriptor.display_name,
                "role": descriptor.role.value,
            }
            for descriptor in snapshot.catalog.definitions
        ],
        "quotas": {body.value: count for body, count in QUOTAS.items()},
        "order": [
            {"side": step.side.value, "kind": step.kind.value}
            for step in MatchDraft.order(snapshot.rules_version)
        ],
        "bans": list(snapshot.bans),
        "rosters": {side.value: list(snapshot.rosters[side]) for side in Side},
        "available_heroes": list(service.available_heroes()) if own_turn else [],
        "assignments": [
            {"hero_id": hero, "side": owner[hero].value, "square": _square(square)}
            for square, hero in sorted(snapshot.assignments.items())
            if snapshot.phase is Phase.COMPLETE or owner[hero] is viewer_side
        ],
        "placement_targets": {
            hero: [_square(square) for square in service.placement_targets(viewer_side, hero)]
            for hero in snapshot.rosters[viewer_side]
        }
        if snapshot.phase is Phase.PREPARATION
        else {},
        "clocks": {
            "action_ms": snapshot.action_ns // 1_000_000,
            "reserve_ms": {side.value: snapshot.reserve_ns[side] // 1_000_000 for side in Side},
            "preparation_ms": snapshot.preparation_ns // 1_000_000,
        },
        "actions": [
            {
                "index": action.index,
                "side": action.side.value,
                "kind": action.kind.value,
                "hero_id": action.hero,
                "automatic": action.automatic,
                "elapsed_ms": action.elapsed_ns // 1_000_000,
            }
            for action in snapshot.actions
        ],
    }
