"""Versioned JSON values with an explicit, closed domain-type allowlist."""

import json
import types
from collections.abc import Mapping
from dataclasses import fields
from enum import Enum
from types import MappingProxyType
from typing import Any, Union, get_args, get_origin, get_type_hints

from mobachess_core.creation.state import (
    CREATION,
    CreationState,
    Evolution,
    PieceBirth,
    RevivalPlan,
)
from mobachess_core.draft.catalog import DraftCatalog, HeroDescriptor
from mobachess_core.draft.state import (
    LEGACY_DRAFT_RULES,
    Action,
    CompletedDraft,
    DraftSnapshot,
    Kind,
    Phase,
    Step,
)
from mobachess_core.economy.gold import GOLD, BountyMark, GoldChange, GoldState
from mobachess_core.economy.income import TURN_INCOME, TurnIncomeRules
from mobachess_core.economy.rules import ECONOMY_RULES, EconomyRules
from mobachess_core.hero.ares.rules import AresRules
from mobachess_core.hero.bolotnik.rules import BolotnikRules
from mobachess_core.hero.bolotnik.terrain import TERRAIN, MudCell, TerrainState
from mobachess_core.hero.bolotnik.volley import BOLOTNIK_VOLLEY, BolotnikState
from mobachess_core.hero.bountycrow.rules import BountyCrowRules
from mobachess_core.hero.clownganger.mechanic import CLOWN, ClownState, Illusion
from mobachess_core.hero.clownganger.rules import ClowngangerRules
from mobachess_core.hero.ebisu.luck import EBISU_LUCK, EbisuLuckState
from mobachess_core.hero.ebisu.rules import EbisuRules
from mobachess_core.hero.faun.mechanic import FAUN, Cloud, FaunState, Invisibility
from mobachess_core.hero.faun.rules import FaunRules
from mobachess_core.hero.ginseng.rules import GinsengRules
from mobachess_core.hero.kikimora.rules import KikimoraRules
from mobachess_core.hero.leshy.mechanic import LESHY, LeshyState, Tree, Vine
from mobachess_core.hero.moleminer.mines import MINES, Blast, MineCell, MineState, Trigger
from mobachess_core.hero.phoenix.mechanic import PHOENIX, Incubation, PhoenixState
from mobachess_core.hero.phoenix.rules import PhoenixRules
from mobachess_core.hero.shiva.mechanic import SHIVA, Lotus, ShivaState
from mobachess_core.hero.shiva.rules import ShivaRules
from mobachess_core.hero.sunwukong.mechanic import WUKONG, Form, Origin, WukongState
from mobachess_core.hero.supernova.mechanic import SUPERNOVA, Placement, SupernovaState
from mobachess_core.hero.zeus.lightning import (
    LIGHTNING,
    LightningCharge,
    LightningPulse,
    LightningState,
    PermanentLightningCharge,
)
from mobachess_core.hero.zeus.rules import ZeusRules
from mobachess_core.history.positions import POSITION_HISTORY, PositionFrame, PositionHistory
from mobachess_core.items.state import ITEMS, BoardItem, EquippedItem, ItemState
from mobachess_core.items.turn_limits import ITEM_TURN_LIMITS, ItemTurnLimits
from mobachess_core.mechanic.spells import SPELLS, BorrowedAbility, SpellState
from mobachess_core.mechanic.storage import MechanicKey, MechanicStates
from mobachess_core.mechanic.summoning import SUMMONS, Choice, SummonRecord, SummonState
from mobachess_core.persistence.recovery import RULE_FACTORIES, GameState, MatchDraftState
from mobachess_core.sandbox.policy import SANDBOX, SandboxPolicy
from mobachess_core.state.models import (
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
from mobachess_core.turn.state import TURN_FLOW, PendingSkip, TurnFlowState

FORMAT = "mobachess-python-state"
VERSION = 1
MAX_DEPTH = 128
MAX_NODES = 5_000_000
MAX_ITEMS = 1_000_000
MAX_STRING = 4_000_000

# These identifiers are the version-1 wire contract, not Python import paths.
# Keep them stable when moving or renaming implementation modules/classes.
_TYPES: dict[str, type[Any]] = {
    "sandbox.SandboxPolicy": SandboxPolicy,
    "recovery.GameState": GameState,
    "recovery.MatchDraftState": MatchDraftState,
    "state.Position": Position,
    "state.Piece": Piece,
    "state.ClockSnapshot": ClockSnapshot,
    "state.Outcome": Outcome,
    "state.GameEvent": GameEvent,
    "state.GameSnapshot": GameSnapshot,
    "draft.catalog.HeroDescriptor": HeroDescriptor,
    "draft.catalog.DraftCatalog": DraftCatalog,
    "draft.state.Step": Step,
    "draft.state.Action": Action,
    "draft.state.CompletedDraft": CompletedDraft,
    "draft.state.DraftSnapshot": DraftSnapshot,
    "items.EquippedItem": EquippedItem,
    "items.BoardItem": BoardItem,
    "items.ItemState": ItemState,
    "economy.BountyMark": BountyMark,
    "economy.GoldChange": GoldChange,
    "economy.GoldState": GoldState,
    "economy.EconomyRules": EconomyRules,
    "hero.ebisu.EbisuLuckState": EbisuLuckState,
    "items.ItemTurnLimits": ItemTurnLimits,
    "economy.TurnIncomeRules": TurnIncomeRules,
    "summoning.SummonRecord": SummonRecord,
    "summoning.SummonState": SummonState,
    "summoning.Choice": Choice,
    "hero.bolotnik.volley.BolotnikState": BolotnikState,
    "hero.bolotnik.terrain.MudCell": MudCell,
    "hero.bolotnik.terrain.TerrainState": TerrainState,
    "hero.moleminer.mines.MineCell": MineCell,
    "hero.moleminer.mines.Trigger": Trigger,
    "hero.moleminer.mines.Blast": Blast,
    "hero.moleminer.mines.MineState": MineState,
    "hero.faun.mechanic.Cloud": Cloud,
    "hero.faun.mechanic.Invisibility": Invisibility,
    "hero.faun.mechanic.FaunState": FaunState,
    "hero.zeus.lightning.LightningCharge": LightningCharge,
    "hero.zeus.lightning.LightningPulse": LightningPulse,
    "hero.zeus.lightning.LightningState": LightningState,
    "hero.zeus.lightning.PermanentLightningCharge": PermanentLightningCharge,
    "hero.phoenix.mechanic.Incubation": Incubation,
    "hero.phoenix.mechanic.PhoenixState": PhoenixState,
    "hero.supernova.mechanic.SupernovaState": SupernovaState,
    "hero.supernova.mechanic.Placement": Placement,
    "hero.sunwukong.mechanic.Form": Form,
    "hero.sunwukong.mechanic.Origin": Origin,
    "hero.sunwukong.mechanic.WukongState": WukongState,
    "hero.clownganger.mechanic.Illusion": Illusion,
    "hero.clownganger.mechanic.ClownState": ClownState,
    "hero.leshy.mechanic.Vine": Vine,
    "hero.leshy.mechanic.Tree": Tree,
    "hero.leshy.mechanic.LeshyState": LeshyState,
    "hero.shiva.mechanic.Lotus": Lotus,
    "hero.shiva.mechanic.ShivaState": ShivaState,
    "creation.Evolution": Evolution,
    "creation.RevivalPlan": RevivalPlan,
    "creation.PieceBirth": PieceBirth,
    "creation.CreationState": CreationState,
    "spells.BorrowedAbility": BorrowedAbility,
    "spells.SpellState": SpellState,
    "history.PositionFrame": PositionFrame,
    "history.PositionHistory": PositionHistory,
    "turns.PendingSkip": PendingSkip,
    "turns.TurnFlowState": TurnFlowState,
    "hero.ebisu.rules.EbisuRules": type(getattr(RULE_FACTORIES["PUDGE"]().behavior, "rules")),
    "hero.lumeshard.rules.LumeshardRules": type(
        getattr(RULE_FACTORIES["LUMESHARD"]().behavior, "rules")
    ),
    "hero.bountycrow.rules.BountyCrowRules": type(
        getattr(RULE_FACTORIES["BOUNTY_CROW"]().behavior, "rules")
    ),
    "hero.ares.rules.AresRules": type(getattr(RULE_FACTORIES["ARES"]().behavior, "rules")),
    "hero.zeus.rules.ZeusRules": type(getattr(RULE_FACTORIES["ZEUS"]().behavior, "rules")),
    "hero.chronomlin.rules.ChronomlinRules": type(
        getattr(RULE_FACTORIES["CHRONOMLIN"]().behavior, "rules")
    ),
    "hero.kikimora.rules.KikimoraRules": type(
        getattr(RULE_FACTORIES["KIKIMORA"]().behavior, "rules")
    ),
    "hero.faun.rules.FaunRules": type(getattr(RULE_FACTORIES["FAUN"]().behavior, "rules")),
    "hero.bolotnik.rules.BolotnikRules": type(
        getattr(RULE_FACTORIES["BOLOTNIK"]().behavior, "rules")
    ),
    "hero.moleminer.rules.MoleminerRules": type(
        getattr(RULE_FACTORIES["MOLEMINER"]().behavior, "rules")
    ),
    "hero.izba.rules.IzbaRules": type(getattr(RULE_FACTORIES["IZBA"]().behavior, "rules")),
    "hero.leshy.rules.LeshyRules": type(getattr(RULE_FACTORIES["LESHY"]().behavior, "rules")),
    "hero.phoenix.rules.PhoenixRules": type(getattr(RULE_FACTORIES["PHOENIX"]().behavior, "rules")),
    "hero.supernova.rules.SupernovaRules": type(
        getattr(RULE_FACTORIES["SUPERNOVA"]().behavior, "rules")
    ),
    "hero.ginseng.rules.GinsengRules": type(getattr(RULE_FACTORIES["GINSENG"]().behavior, "rules")),
    "hero.strix.rules.StrixRules": type(getattr(RULE_FACTORIES["STRIX"]().behavior, "rules")),
    "hero.shiva.rules.ShivaRules": type(getattr(RULE_FACTORIES["SHIVA"]().behavior, "rules")),
    "hero.sunwukong.rules.SunWukongRules": type(
        getattr(RULE_FACTORIES["SUN_WUKONG"]().behavior, "rules")
    ),
    "hero.clownganger.rules.ClowngangerRules": type(
        getattr(RULE_FACTORIES["CLOWNGANGER"]().behavior, "rules")
    ),
}
_ENUM_TYPES: dict[str, type[Enum]] = {
    "state.Side": Side,
    "state.Body": Body,
    "state.PieceStatus": PieceStatus,
    "state.GameMode": GameMode,
    "draft.state.Phase": Phase,
    "draft.state.Kind": Kind,
}
_CLASSES = tuple(_TYPES.values())
_ENUMS = tuple(_ENUM_TYPES.values())
_TYPE_IDS = {cls: identifier for identifier, cls in (*_TYPES.items(), *_ENUM_TYPES.items())}


def _type_id(cls: type[Any]) -> str:
    try:
        return _TYPE_IDS[cls]
    except KeyError as error:
        raise ValueError("Unsupported recovery type") from error


_HINTS = {cls: get_type_hints(cls) for cls in _CLASSES}
_KEYS: dict[str, MechanicKey[Any]] = {
    key.name: key
    for key in (
        SANDBOX,
        GOLD,
        ECONOMY_RULES,
        EBISU_LUCK,
        TURN_INCOME,
        ITEMS,
        ITEM_TURN_LIMITS,
        SUMMONS,
        TERRAIN,
        BOLOTNIK_VOLLEY,
        MINES,
        LIGHTNING,
        FAUN,
        LESHY,
        PHOENIX,
        SUPERNOVA,
        WUKONG,
        CLOWN,
        SHIVA,
        CREATION,
        SPELLS,
        POSITION_HISTORY,
        TURN_FLOW,
    )
}


def _matches(value: object, hint: Any) -> bool:
    if hint in (Any, object):
        return True
    origin, args = get_origin(hint), get_args(hint)
    if origin in (Union, types.UnionType):
        return any(_matches(value, part) for part in args)
    if origin is tuple:
        if not isinstance(value, tuple):
            return False
        if len(args) == 2 and args[1] is Ellipsis:
            return all(_matches(v, args[0]) for v in value)
        return len(value) == len(args) and all(
            _matches(v, t) for v, t in zip(value, args, strict=True)
        )
    if origin is frozenset:
        return isinstance(value, frozenset) and all(_matches(v, args[0]) for v in value)
    if origin in (dict, Mapping):
        return isinstance(value, Mapping) and all(
            _matches(k, args[0]) and _matches(v, args[1]) for k, v in value.items()
        )
    if hint in (int, bool, str, type(None)):
        return type(value) is hint
    return isinstance(hint, type) and type(value) is hint


class _Budget:
    def __init__(self) -> None:
        self.nodes = 0

    def visit(self, depth: int) -> None:
        self.nodes += 1
        if depth > MAX_DEPTH or self.nodes > MAX_NODES:
            raise ValueError("Recovery value exceeds complexity limits")

    @staticmethod
    def size(value: Any) -> None:
        if len(value) > MAX_ITEMS:
            raise ValueError("Recovery collection is too large")


class _Encoder(_Budget):
    def value(self, value: Any, depth: int = 0) -> Any:
        self.visit(depth)
        if isinstance(value, Enum):
            if type(value) not in _ENUMS:
                raise ValueError("Unsupported recovery enum")
            return {"$enum": _type_id(type(value)), "value": value.value}
        if value is None or type(value) is bool:
            return value
        if type(value) is int:
            if not -(1 << 63) <= value < (1 << 63):
                raise ValueError("Recovery integer is outside signed 64-bit bounds")
            return value
        if type(value) is str:
            if len(value) > MAX_STRING:
                raise ValueError("Recovery string is too long")
            return value
        if isinstance(value, MechanicKey):
            key = _KEYS.get(value.name)
            if value is not key:
                raise ValueError("Noncanonical recovery mechanic key")
            return {"$key": value.name}
        if isinstance(value, MechanicStates):
            return {
                "$mechanics": [
                    [self.value(key, depth + 1), self.value(state, depth + 1)]
                    for key, state in value.entries
                ]
            }
        if type(value) in _CLASSES:
            hints = _HINTS[type(value)]
            if any(not _matches(getattr(value, f.name), hints[f.name]) for f in fields(value)):
                raise ValueError("Wrong recovery dataclass field type")
            return {
                "$type": _type_id(type(value)),
                "fields": {
                    f.name: self.value(getattr(value, f.name), depth + 1)
                    for f in fields(value)
                    if not (
                        (
                            type(value) is ItemState
                            and f.name
                            in {
                                "white_warriors_bought",
                                "black_warriors_bought",
                                "resting_pawns",
                                "white_sights_bought",
                                "black_sights_bought",
                            }
                            and not getattr(value, f.name)
                        )
                        or (
                            type(value) in (MatchDraftState, DraftSnapshot)
                            and f.name == "rules_version"
                            and value.rules_version == LEGACY_DRAFT_RULES
                        )
                        or (
                            type(value) is LightningState
                            and f.name in {"permanent", "temporary"}
                            and not getattr(value, f.name)
                        )
                        or (
                            type(value) is EconomyRules
                            and f.name == "hero_shop_only"
                            and not value.hero_shop_only
                        )
                        or (
                            type(value) is FaunRules
                            and f.name == "diamond_cast"
                            and not value.diamond_cast
                        )
                        or (
                            type(value) is ZeusRules
                            and f.name == "permanent_charges"
                            and not value.permanent_charges
                        )
                        or (
                            type(value) is BolotnikRules
                            and f.name == "random_ambush"
                            and not value.random_ambush
                        )
                        or (
                            type(value) is BolotnikRules
                            and f.name == "ultimate_radius"
                            and value.ultimate_radius == 3
                        )
                        or (
                            type(value) is BountyCrowRules
                            and f.name == "steal_halves"
                            and value.steal_halves == 4
                        )
                        or (type(value) is ShivaRules and f.name == "dispel" and not value.dispel)
                        or (
                            type(value) is AresRules
                            and f.name == "stun_on_ground_collision"
                            and not value.stun_on_ground_collision
                        )
                        or (
                            type(value) is KikimoraRules
                            and f.name == "adjacent_yarn"
                            and not value.adjacent_yarn
                        )
                        or (
                            type(value) is ClownState
                            and f.name == "box_moves"
                            and not value.box_moves
                        )
                        or (
                            type(value) is ClowngangerRules
                            and f.name in {"mobile_boxes", "independent_box_moves"}
                            and not getattr(value, f.name)
                        )
                        or (
                            type(value) is EbisuRules
                            and f.name == "luck_ultimate"
                            and not value.luck_ultimate
                        )
                        or (
                            type(value) is GinsengRules
                            and f.name == "starts_on_cooldown"
                            and not value.starts_on_cooldown
                        )
                        or (
                            type(value) is PhoenixRules
                            and f.name == "return_cooldown"
                            and value.return_cooldown == 0
                        )
                    )
                },
            }
        if type(value) in (tuple, list, frozenset):
            self.size(value)
            items = [self.value(v, depth + 1) for v in value]
            if type(value) is list:
                return items
            if type(value) is frozenset:
                items.sort(key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=True))
            return {"$tuple" if type(value) is tuple else "$frozenset": items}
        if type(value) in (dict, MappingProxyType):
            self.size(value)
            return {
                "$map": [
                    [self.value(k, depth + 1), self.value(v, depth + 1)] for k, v in value.items()
                ]
            }
        raise ValueError("Unsupported recovery value type")


class _Decoder(_Budget):
    def value(self, data: Any, depth: int = 0) -> object:
        self.visit(depth)
        if data is None or type(data) is bool:
            return data
        if type(data) is int:
            if not -(1 << 63) <= data < (1 << 63):
                raise ValueError("Recovery integer is outside signed 64-bit bounds")
            return data
        if type(data) is str:
            if len(data) > MAX_STRING:
                raise ValueError("Recovery string is too long")
            return data
        if type(data) is list:
            self.size(data)
            return [self.value(v, depth + 1) for v in data]
        if type(data) is not dict:
            raise ValueError("Unsupported recovery JSON node")
        keys = set(data)
        if keys == {"$enum", "value"}:
            enum = _ENUM_TYPES.get(data["$enum"]) if type(data["$enum"]) is str else None
            if enum is None or type(data["value"]) is not str:
                raise ValueError("Unknown recovery enum")
            return enum(data["value"])
        if keys == {"$key"}:
            key = _KEYS.get(data["$key"]) if type(data["$key"]) is str else None
            if key is None:
                raise ValueError("Unknown recovery mechanic key")
            return key
        if keys == {"$mechanics"}:
            entries = self._pairs(data["$mechanics"], depth)
            if any(
                not isinstance(key, MechanicKey) or type(state) is not key.state_type
                for key, state in entries
            ):
                raise ValueError("Wrong recovery mechanic state type")
            return MechanicStates(tuple(entries))
        if keys == {"$tuple"} or keys == {"$frozenset"}:
            tag = "$tuple" if "$tuple" in data else "$frozenset"
            items = data[tag]
            if type(items) is not list:
                raise ValueError("Invalid recovery collection")
            self.size(items)
            values = tuple(self.value(item, depth + 1) for item in items)
            if tag == "$tuple":
                return values
            try:
                result = frozenset(values)
            except TypeError as error:
                raise ValueError("Unhashable recovery set value") from error
            if len(result) != len(values):
                raise ValueError("Duplicate recovery set value")
            return result
        if keys == {"$map"}:
            entries = self._pairs(data["$map"], depth)
            try:
                mapping = dict(entries)
            except TypeError as error:
                raise ValueError("Unhashable recovery mapping key") from error
            if len(mapping) != len(entries):
                raise ValueError("Duplicate recovery mapping key")
            return mapping
        if keys == {"$type", "fields"}:
            cls = _TYPES.get(data["$type"]) if type(data["$type"]) is str else None
            raw = data["fields"]
            expected = {f.name for f in fields(cls)} if cls is not None else set()
            legacy_items = (
                cls is ItemState
                and type(raw) is dict
                and expected
                - {
                    "white_warriors_bought",
                    "black_warriors_bought",
                    "resting_pawns",
                    "white_sights_bought",
                    "black_sights_bought",
                }
                <= set(raw)
                <= expected
            )
            legacy_draft = (
                cls in (MatchDraftState, DraftSnapshot)
                and type(raw) is dict
                and set(raw) == expected - {"rules_version"}
            )
            legacy_lightning = (
                cls is LightningState
                and type(raw) is dict
                and expected - {"permanent", "temporary"} <= set(raw) <= expected
            )
            legacy_economy = (
                cls is EconomyRules
                and type(raw) is dict
                and set(raw) == expected - {"hero_shop_only"}
            )
            legacy_faun = (
                cls is FaunRules and type(raw) is dict and set(raw) == expected - {"diamond_cast"}
            )
            legacy_zeus = (
                cls is ZeusRules
                and type(raw) is dict
                and set(raw) == expected - {"permanent_charges"}
            )
            legacy_bolotnik = (
                cls is BolotnikRules
                and type(raw) is dict
                and set(raw) < expected
                and expected - set(raw) <= {"random_ambush", "ultimate_radius"}
            )
            legacy_crow = (
                cls is BountyCrowRules
                and type(raw) is dict
                and set(raw) == expected - {"steal_halves"}
            )
            legacy_shiva = (
                cls is ShivaRules and type(raw) is dict and set(raw) == expected - {"dispel"}
            )
            legacy_clown = (
                cls is ClowngangerRules
                and type(raw) is dict
                and set(raw) < expected
                and expected - set(raw) <= {"mobile_boxes", "independent_box_moves"}
            )
            legacy_clown_state = (
                cls is ClownState and type(raw) is dict and set(raw) == expected - {"box_moves"}
            )
            legacy_ares = (
                cls is AresRules
                and type(raw) is dict
                and set(raw) == expected - {"stun_on_ground_collision"}
            )
            legacy_kikimora = (
                cls is KikimoraRules
                and type(raw) is dict
                and set(raw) == expected - {"adjacent_yarn"}
            )
            legacy_ebisu = (
                cls is EbisuRules and type(raw) is dict and set(raw) == expected - {"luck_ultimate"}
            )
            legacy_phoenix = (
                cls is PhoenixRules
                and type(raw) is dict
                and set(raw) == expected - {"return_cooldown"}
            )
            legacy_ginseng = (
                cls is GinsengRules
                and type(raw) is dict
                and set(raw) == expected - {"starts_on_cooldown"}
            )
            if (
                cls is None
                or type(raw) is not dict
                or (
                    set(raw) != expected
                    and not legacy_draft
                    and not legacy_lightning
                    and not legacy_economy
                    and not legacy_faun
                    and not legacy_zeus
                    and not legacy_bolotnik
                    and not legacy_crow
                    and not legacy_shiva
                    and not legacy_clown
                    and not legacy_clown_state
                    and not legacy_ares
                    and not legacy_kikimora
                    and not legacy_items
                    and not legacy_ebisu
                    and not legacy_phoenix
                    and not legacy_ginseng
                )
            ):
                raise ValueError("Unknown recovery type or fields")
            field_values = {name: self.value(value, depth + 1) for name, value in raw.items()}
            if legacy_draft:
                field_values["rules_version"] = LEGACY_DRAFT_RULES
            if legacy_economy:
                field_values["hero_shop_only"] = False
            if legacy_faun:
                field_values["diamond_cast"] = False
            if legacy_zeus:
                field_values["permanent_charges"] = False
            if legacy_bolotnik:
                field_values.setdefault("random_ambush", False)
                field_values.setdefault("ultimate_radius", 3)
            if legacy_crow:
                field_values["steal_halves"] = 4
            if legacy_shiva:
                field_values["dispel"] = False
            if legacy_clown:
                field_values.setdefault("mobile_boxes", False)
                field_values.setdefault("independent_box_moves", False)
            if legacy_clown_state:
                field_values["box_moves"] = ()
            if legacy_ares:
                field_values["stun_on_ground_collision"] = False
            if legacy_kikimora:
                field_values["adjacent_yarn"] = False
            if legacy_ginseng:
                field_values["starts_on_cooldown"] = False
            if legacy_phoenix:
                # Старые архивы сохраняют баланс до КД возврата, а не получают новый default.
                field_values["return_cooldown"] = 0
            hints = _HINTS[cls]
            if any(not _matches(value, hints[name]) for name, value in field_values.items()):
                raise ValueError("Wrong recovery field type")
            try:
                return cls(**field_values)
            except (TypeError, ValueError, KeyError) as error:
                raise ValueError("Invalid recovery domain value") from error
        raise ValueError("Unknown recovery node or fields")

    def _pairs(self, raw: Any, depth: int) -> list[tuple[Any, Any]]:
        if type(raw) is not list:
            raise ValueError("Invalid recovery pairs")
        self.size(raw)
        entries = []
        for pair in raw:
            if type(pair) is not list or len(pair) != 2:
                raise ValueError("Invalid recovery pair")
            entries.append((self.value(pair[0], depth + 1), self.value(pair[1], depth + 1)))
        return entries


def encode_value(value: object) -> Any:
    return {"format": FORMAT, "version": VERSION, "value": _Encoder().value(value)}


def decode_value(data: Any) -> object:
    if (
        type(data) is not dict
        or set(data) != {"format", "version", "value"}
        or data["format"] != FORMAT
        or type(data["version"]) is not int
        or data["version"] != VERSION
    ):
        raise ValueError("Unsupported Python recovery format")
    return _Decoder().value(data["value"])
