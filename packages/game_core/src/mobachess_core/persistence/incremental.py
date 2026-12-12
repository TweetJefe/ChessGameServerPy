"""Incremental version-1 encoding for privately owned, read-only JSON trees.

Only deeply immutable domain values are memoized. The latest result owns a DAG of
entries; weak indexes release obsolete snapshots and tuple versions automatically.
Like the domain itself, this cache assumes frozen values are not changed through
object.__setattr__. Mutable containers, including mapping proxies, are re-read.
"""

import hashlib
import json
from dataclasses import dataclass, fields
from enum import Enum
from types import MappingProxyType
from typing import Any
from weakref import WeakValueDictionary

from mobachess_core.draft.state import LEGACY_DRAFT_RULES, DraftSnapshot
from mobachess_core.economy.rules import EconomyRules
from mobachess_core.hero.ares.rules import AresRules
from mobachess_core.hero.bolotnik.rules import BolotnikRules
from mobachess_core.hero.bountycrow.rules import BountyCrowRules
from mobachess_core.hero.clownganger.mechanic import ClownState
from mobachess_core.hero.clownganger.rules import ClowngangerRules
from mobachess_core.hero.ebisu.rules import EbisuRules
from mobachess_core.hero.faun.rules import FaunRules
from mobachess_core.hero.kikimora.rules import KikimoraRules
from mobachess_core.hero.shiva.rules import ShivaRules
from mobachess_core.hero.zeus.lightning import LightningState
from mobachess_core.hero.zeus.rules import ZeusRules
from mobachess_core.items.state import ItemState
from mobachess_core.mechanic.storage import MechanicKey, MechanicStates
from mobachess_core.persistence import codec
from mobachess_core.persistence.recovery import MatchDraftState


def _json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


@dataclass(slots=True, weakref_slot=True)
class _Entry:
    source: Any
    tree: Any
    children: tuple["_Entry", ...]
    immutable: bool
    nodes: int
    height: int
    checked: set[Any]
    canonical: bytes | None = None


class StateEncoder:
    """Encode like codec.encode_value, sharing private unchanged subtrees.

    Callers must never mutate returned trees. Use a separate encoder per aggregate
    owner and serialize calls under that owner's lock. Each call retains only its
    latest input graph, plus any trees the caller itself still retains.
    """

    def __init__(self) -> None:
        self._values: WeakValueDictionary[int, _Entry] = WeakValueDictionary()
        self._trees: WeakValueDictionary[int, _Entry] = WeakValueDictionary()
        self._root: _Entry | None = None
        self._nodes = 0

    def encode(self, value: object) -> Any:
        self._nodes = 0
        root = self._value(value, 0)
        self._root = root
        return {"format": codec.FORMAT, "version": codec.VERSION, "value": root.tree}

    def canonical(self, value: object) -> bytes:
        return self._render(self.encode(value))

    def digest(self, value: object) -> str:
        return hashlib.sha256(self.canonical(value)).hexdigest()

    def _render(self, tree: Any) -> bytes:
        entry = self._trees.get(id(tree))
        if entry is not None and entry.canonical is not None:
            return entry.canonical
        if type(tree) is dict:
            result = (
                b"{"
                + b",".join(_json(key) + b":" + self._render(tree[key]) for key in sorted(tree))
                + b"}"
            )
        elif type(tree) is list:
            result = b"[" + b",".join(self._render(item) for item in tree) + b"]"
        else:
            result = _json(tree)
        if entry is not None:
            entry.canonical = result
        return result

    def _value(self, value: Any, depth: int) -> _Entry:
        cached = self._values.get(id(value))
        if cached is not None:
            self._visit(depth, cached.nodes, cached.height)
            return cached
        self._visit(depth)
        children: list[_Entry] = []

        def child(item: Any) -> Any:
            encoded = self._value(item, depth + 1)
            children.append(encoded)
            return encoded.tree

        tree: Any
        immutable = True
        if isinstance(value, Enum):
            if type(value) not in codec._ENUMS:
                raise ValueError("Unsupported recovery enum")
            tree = {"$enum": codec._type_id(type(value)), "value": value.value}
        elif value is None or type(value) is bool:
            tree = value
        elif type(value) is int:
            if not -(1 << 63) <= value < (1 << 63):
                raise ValueError("Recovery integer is outside signed 64-bit bounds")
            tree = value
        elif type(value) is str:
            if len(value) > codec.MAX_STRING:
                raise ValueError("Recovery string is too long")
            tree = value
        elif isinstance(value, MechanicKey):
            if value is not codec._KEYS.get(value.name):
                raise ValueError("Noncanonical recovery mechanic key")
            tree = {"$key": value.name}
        elif isinstance(value, MechanicStates):
            tree = {"$mechanics": [[child(key), child(state)] for key, state in value.entries]}
        elif type(value) in codec._CLASSES:
            hints = codec._HINTS[type(value)]
            raw = {}
            for field in fields(value):
                item = getattr(value, field.name)
                known = self._values.get(id(item))
                hint = hints[field.name]
                if known is None or hint not in known.checked:
                    if not codec._matches(item, hint):
                        raise ValueError("Wrong recovery dataclass field type")
                    if known is not None:
                        known.checked.add(hint)
                if not (
                    (
                        type(value) is LightningState
                        and field.name in {"permanent", "temporary"}
                        and not item
                    )
                    or (
                        type(value) is AresRules
                        and field.name == "stun_on_ground_collision"
                        and not item
                    )
                    or (type(value) is KikimoraRules and field.name == "adjacent_yarn" and not item)
                    or (type(value) is ClownState and field.name == "box_moves" and not item)
                    or (type(value) is EconomyRules and field.name == "hero_shop_only" and not item)
                    or (type(value) is FaunRules and field.name == "diamond_cast" and not item)
                    or (
                        type(value) in (MatchDraftState, DraftSnapshot)
                        and field.name == "rules_version"
                        and item == LEGACY_DRAFT_RULES
                    )
                    or (type(value) is ZeusRules and field.name == "permanent_charges" and not item)
                    or (type(value) is BolotnikRules and field.name == "random_ambush" and not item)
                    or (
                        type(value) is BolotnikRules
                        and field.name == "ultimate_radius"
                        and item == 3
                    )
                    or (type(value) is EbisuRules and field.name == "luck_ultimate" and not item)
                    or (
                        type(value) is BountyCrowRules
                        and field.name == "steal_halves"
                        and item == 4
                    )
                    or (type(value) is ShivaRules and field.name == "dispel" and not item)
                    or (
                        type(value) is ClowngangerRules
                        and field.name in {"mobile_boxes", "independent_box_moves"}
                        and not item
                    )
                    or (
                        type(value) is ItemState
                        and field.name
                        in {
                            "white_warriors_bought",
                            "black_warriors_bought",
                            "resting_pawns",
                            "white_sights_bought",
                            "black_sights_bought",
                        }
                        and not item
                    )
                ):
                    raw[field.name] = child(item)
                    encoded = children[-1]
                    if encoded.immutable:
                        encoded.checked.add(hint)
            tree = {"$type": codec._type_id(type(value)), "fields": raw}
            immutable = type(value).__dataclass_params__.frozen
        elif type(value) in (tuple, list, frozenset):
            codec._Budget.size(value)
            items = [child(item) for item in value]
            if type(value) is list:
                tree = items
                immutable = False
            else:
                if type(value) is frozenset:
                    items.sort(key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=True))
                tree = {"$tuple" if type(value) is tuple else "$frozenset": items}
        elif type(value) in (dict, MappingProxyType):
            codec._Budget.size(value)
            tree = {"$map": [[child(key), child(item)] for key, item in value.items()]}
            immutable = False
        else:
            raise ValueError("Unsupported recovery value type")
        entry = _Entry(
            value,
            tree,
            tuple(children),
            immutable and all(c.immutable for c in children),
            1 + sum(c.nodes for c in children),
            1 + max((c.height for c in children), default=-1),
            set(),
        )
        if entry.immutable and type(tree) is dict:
            self._values[id(value)] = entry
            self._trees[id(tree)] = entry
        return entry

    def _visit(self, depth: int, nodes: int = 1, height: int = 0) -> None:
        self._nodes += nodes
        if depth + height > codec.MAX_DEPTH or self._nodes > codec.MAX_NODES:
            raise ValueError("Recovery value exceeds complexity limits")
