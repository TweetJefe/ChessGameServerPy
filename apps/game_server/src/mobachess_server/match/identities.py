"""Opaque opponent identities keep an illusion's origin out of the wire view."""

from collections.abc import Callable
from dataclasses import dataclass, field
from secrets import randbelow
from typing import Any

from mobachess_core.hero.clownganger.mechanic import CLOWN
from mobachess_core.state.models import REMOVED, GameSnapshot, Side


def public_token() -> int:
    # Normal rooms allocate domain IDs consecutively; tokens also fit the client's signed Int.
    return 1_000_000_000 + randbelow(900_000_000)


ID_FIELDS = frozenset(
    {
        "id",
        "piece_id",
        "source_id",
        "target_id",
        "actor_id",
        "caster_id",
        "victim_id",
        "stored_piece_id",
        "corpse_id",
        "caster",
        "corpse",
        "source",
        "target",
    }
)


@dataclass
class RecipientIdentities:
    issue_token: Callable[[], int] = public_token
    observed: set[int] = field(default_factory=set)
    aliases: dict[Side, dict[int, int]] = field(default_factory=lambda: {s: {} for s in Side})
    allocated: set[int] = field(default_factory=set)
    since: dict[Side, dict[int, int]] = field(default_factory=lambda: {s: {} for s in Side})
    event_views: dict[
        Side, dict[int, tuple[int | None, int | None, tuple[tuple[str, str], ...]]]
    ] = field(default_factory=lambda: {s: {} for s in Side})

    def observe(self, state: GameSnapshot) -> None:
        illusions = state.mechanics.get(CLOWN).illusions
        pieces = {p.id: p for p in state.pieces}
        changed = {i.source_id for i in illusions if i.id not in self.observed}
        for source in sorted(changed):
            owner = pieces[source].side
            group = {source} | {i.id for i in illusions if i.source_id == source}
            group = {identity for identity in group if pieces[identity].status not in REMOVED}
            viewer = owner.opponent
            for identity in sorted(group):
                token = self.issue_token()
                while (
                    token in self.allocated
                    or token in pieces
                    or token <= 100_000
                    or token > 2_147_483_647
                ):
                    token = self.issue_token()
                self.allocated.add(token)
                self.aliases[viewer][identity] = token
                self.since[viewer][identity] = min(
                    i.born_turn
                    for i in illusions
                    if i.source_id == source and (identity == source or i.id == identity)
                )
        self.observed.update(i.id for i in illusions)

    def alias(self, viewer: Side, identity: int | None) -> int | None:
        return self.aliases[viewer].get(identity, identity) if identity is not None else None

    def private_actor(self, viewer: Side, identity: int) -> bool:
        return identity in self.aliases[viewer] or identity in self.aliases[viewer].values()

    def project(self, payload: dict[str, Any], viewer: Side) -> None:
        """Only mutate a newly built recipient payload; Game and history stay canonical."""
        aliases = self.aliases[viewer]
        if not aliases:
            return

        def scalar(value: Any) -> Any:
            if isinstance(value, int) and not isinstance(value, bool):
                return aliases.get(value, value)
            if isinstance(value, str) and value.isdigit():
                return str(aliases.get(int(value), int(value)))
            return value

        def walk(value: Any, key: str = "") -> Any:
            if isinstance(value, dict):
                return {k: scalar(v) if k in ID_FIELDS else walk(v, k) for k, v in value.items()}
            if isinstance(value, list):
                return [scalar(v) if key in {"moved", "lives"} else walk(v) for v in value]
            return value

        payload["pieces"] = sorted(walk(payload["pieces"]), key=lambda p: p["id"])
        for name in ("economy", "lightning", "terrain", "life", "final", "items"):
            if name in payload:
                payload[name] = walk(payload[name])
        if "items" in payload:
            payload["items"]["inventories"].sort(key=lambda entry: entry["piece_id"])
        cache = self.event_views[viewer]
        for event in payload["events"]:
            if event["id"] in cache:
                actor, target, attributes_snapshot = cache[event["id"]]
                event["actor_id"], event["target_id"] = actor, target
                event["effect_attributes"] = dict(attributes_snapshot)
                continue

            def event_scalar(value: Any) -> Any:
                numeric = int(value) if isinstance(value, str) and value.isdigit() else value
                if isinstance(numeric, int) and not isinstance(numeric, bool):
                    if event["turn_number"] < self.since[viewer].get(numeric, 0):
                        return value
                return scalar(value)

            event["actor_id"] = event_scalar(event["actor_id"])
            event["target_id"] = event_scalar(event["target_id"])
            attributes = event["effect_attributes"]
            for key, value in tuple(attributes.items()):
                if key in ID_FIELDS or key == "victim":
                    attributes[key] = event_scalar(value)
                elif key == "lives":
                    attributes[key] = ",".join(str(event_scalar(v)) for v in value.split(",") if v)
                elif key in ("placements", "trees", "lotus"):
                    indexes = (0,) if key == "placements" else (0, 1)
                    rows = []
                    for row in value.split(";"):
                        if not row:
                            continue
                        columns = row.split(",")
                        for index in indexes:
                            if index < len(columns):
                                columns[index] = str(event_scalar(columns[index]))
                        rows.append(",".join(columns))
                    attributes[key] = ";".join(rows)
            cache[event["id"]] = (event["actor_id"], event["target_id"], tuple(attributes.items()))
        retained = {event["id"] for event in payload["events"]}
        self.event_views[viewer] = {
            identity: value for identity, value in cache.items() if identity in retained
        }
