import json
from pathlib import Path
from typing import Any
from uuid import UUID

from mobachess_core.draft.state import Action, Kind, Phase
from mobachess_core.state.models import Side

from ..infrastructure.files import atomic_write_json
from .domain import DraftTranscript


def document(transcript: DraftTranscript) -> dict[str, Any]:
    return {
        "match_id": transcript.match_id,
        "schema_version": transcript.schema_version,
        "catalog_version": transcript.catalog_version,
        "rules_version": transcript.rules_version,
        "catalog_ids": list(transcript.catalog_ids),
        "phase": transcript.phase.value,
        "actions": [
            {
                "index": action.index,
                "side": action.side.value,
                "kind": action.kind.value,
                "hero": action.hero,
                "automatic": action.automatic,
                "elapsed_ns": action.elapsed_ns,
            }
            for action in transcript.actions
        ],
    }


_ARCHIVE_FIELDS = {
    "match_id",
    "schema_version",
    "catalog_version",
    "rules_version",
    "catalog_ids",
    "phase",
    "actions",
}
_ACTION_FIELDS = {"index", "side", "kind", "hero", "automatic", "elapsed_ns"}


def _transcript(value: object, match_id: str) -> DraftTranscript:
    """Проверяет внешний JSON до обращения по ключам и создания типизированной истории."""
    if not isinstance(value, dict) or set(value) != _ARCHIVE_FIELDS:
        raise ValueError("Invalid draft archive fields")
    if (
        type(value["match_id"]) is not str
        or value["match_id"] != match_id
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
    ):
        raise ValueError("Unsupported draft archive")
    for key in ("catalog_version", "rules_version", "phase"):
        if type(value[key]) is not str or not value[key]:
            raise ValueError(f"Invalid draft archive {key}")
    catalog = value["catalog_ids"]
    if not isinstance(catalog, list) or any(type(hero) is not str or not hero for hero in catalog):
        raise ValueError("Invalid draft archive catalog")
    if not isinstance(value["actions"], list):
        raise ValueError("Invalid draft archive actions")
    actions = []
    for item in value["actions"]:
        if not isinstance(item, dict) or set(item) != _ACTION_FIELDS:
            raise ValueError("Invalid draft archive action fields")
        for key in ("index", "elapsed_ns"):
            if type(item[key]) is not int or item[key] < 0:
                raise ValueError(f"Invalid draft action {key}")
        for key in ("side", "kind", "hero"):
            if type(item[key]) is not str or not item[key]:
                raise ValueError(f"Invalid draft action {key}")
        if type(item["automatic"]) is not bool:
            raise ValueError("Invalid draft action automatic flag")
        actions.append(
            Action(
                item["index"],
                Side(item["side"]),
                Kind(item["kind"]),
                item["hero"],
                item["automatic"],
                item["elapsed_ns"],
            )
        )
    return DraftTranscript(
        match_id=match_id,
        actions=tuple(actions),
        phase=Phase(value["phase"]),
        catalog_ids=tuple(catalog),
        catalog_version=value["catalog_version"],
        rules_version=value["rules_version"],
        schema_version=value["schema_version"],
    )


def _read(path: Path, match_id: str) -> DraftTranscript:
    return _transcript(json.loads(path.read_text(encoding="utf-8")), match_id)


class LocalDraftTranscriptStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def save(self, transcript: DraftTranscript) -> None:
        path = self.directory / f"{transcript.match_id}.json"
        value = document(transcript)
        _transcript(value, transcript.match_id)
        if path.exists():
            previous = document(_read(path, transcript.match_id))
            old_actions = previous["actions"]
            if value["actions"][: len(old_actions)] != old_actions or any(
                value[key] != previous[key]
                for key in (
                    "catalog_ids",
                    "catalog_version",
                    "rules_version",
                    "schema_version",
                    "match_id",
                )
            ):
                raise ValueError("Conflicting or truncated draft history")
            phases = list(Phase)
            if phases.index(transcript.phase) < phases.index(Phase(previous["phase"])):
                raise ValueError("Draft phase cannot move backwards")
            if previous == value:
                return
        atomic_write_json(path, value)

    def load(self, match_id: str) -> DraftTranscript | None:
        UUID(match_id)
        path = self.directory / f"{match_id}.json"
        if not path.exists():
            return None
        return _read(path, match_id)
