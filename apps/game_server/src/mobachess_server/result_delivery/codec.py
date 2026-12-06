"""Strict decoder shared by result persistence and room checkpoints."""

from dataclasses import fields
from typing import Any, cast

from .domain import (
    FinalMatchResult,
    ResultDraft,
    ResultDraftAction,
    ResultLineup,
    ResultPlacement,
)


def _mapping(
    value: object, required: set[str], optional: set[str] | frozenset[str] = frozenset()
) -> dict[str, Any]:
    if (
        type(value) is not dict
        or not required <= value.keys()
        or value.keys() - required - optional
    ):
        raise ValueError("Invalid result fields")
    return value


def _string(value: object, nullable: bool = False) -> None:
    if nullable and value is None:
        return
    if type(value) is not str or not value:
        raise ValueError("Invalid result string")


def _integer(value: object) -> None:
    if type(value) is not int or value < 0:
        raise ValueError("Invalid result integer")


def _sequence(value: object) -> list[Any] | tuple[Any, ...]:
    if type(value) not in (list, tuple):
        raise ValueError("Invalid result sequence")
    return cast(list[Any] | tuple[Any, ...], value)


def _draft(value: object) -> ResultDraft:
    data = _mapping(value, {"status"}, {"unavailable_reason", "actions", "lineups"})
    _string(data["status"])
    _string(data.get("unavailable_reason"), nullable=True)
    actions = []
    for value in _sequence(data.get("actions", ())):
        action = _mapping(value, {f.name for f in fields(ResultDraftAction)})
        _integer(action["index"])
        _integer(action["elapsed_ns"])
        for key in ("side", "kind", "hero_id"):
            _string(action[key])
        if action["side"] not in ("WHITE", "BLACK") or type(action["automatic"]) is not bool:
            raise ValueError("Invalid result action")
        actions.append(ResultDraftAction(**action))
    lineups = []
    for value in _sequence(data.get("lineups", ())):
        lineup = _mapping(value, {"side", "heroes"})
        if lineup["side"] not in ("WHITE", "BLACK"):
            raise ValueError("Invalid result lineup side")
        heroes = []
        for value in _sequence(lineup["heroes"]):
            hero = _mapping(value, {"hero_id", "x", "y"})
            _string(hero["hero_id"])
            _integer(hero["x"])
            _integer(hero["y"])
            heroes.append(ResultPlacement(**hero))
        lineups.append(ResultLineup(lineup["side"], tuple(heroes)))
    return ResultDraft(
        data["status"], data.get("unavailable_reason"), tuple(actions), tuple(lineups)
    )


def result_from_dict(value: object) -> FinalMatchResult:
    required = {"match_id", "white_player", "black_player", "winner", "reason", "finished_at"}
    data = dict(_mapping(value, required, {f.name for f in fields(FinalMatchResult)} - required))
    for key in required - {"winner"}:
        _string(data[key])
    if data["winner"] not in (None, "WHITE", "BLACK"):
        raise ValueError("Invalid result winner")
    for key in ("rules_scope", "mode"):
        if key in data:
            _string(data[key])
    if data.get("mode", "MOBA") not in ("MOBA", "CLASSIC"):
        raise ValueError("Invalid result mode")
    if type(data.get("schema_version", 1)) is not int or data.get("schema_version", 1) != 1:
        raise ValueError("Invalid result schema version")
    for key in (
        "draft_transcript",
        "started_at",
        "rules_version",
        "catalog_version",
        "balance_version",
    ):
        _string(data.get(key), nullable=True)
    for key in ("clock_initial_ms", "clock_increment_ms"):
        if data.get(key) is not None:
            _integer(data[key])
        elif key in data and key == "clock_increment_ms":
            raise ValueError("Invalid result clock")
    if data.get("draft") is not None:
        data["draft"] = _draft(data["draft"])
    return FinalMatchResult(**data)
