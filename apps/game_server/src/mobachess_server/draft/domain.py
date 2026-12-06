from dataclasses import dataclass
from uuid import UUID

from mobachess_core.draft.state import Action, DraftSnapshot, Phase


@dataclass(frozen=True)
class DraftTranscript:
    """Архив исходных actions ядра. Не восстанавливается из конечного состава Game."""

    match_id: str
    actions: tuple[Action, ...]
    phase: Phase
    catalog_ids: tuple[str, ...]
    catalog_version: str = "java-86d2dba"
    rules_version: str = "match-draft-v1"
    schema_version: int = 1

    def __post_init__(self) -> None:
        UUID(self.match_id)
        object.__setattr__(self, "actions", tuple(self.actions))
        object.__setattr__(self, "catalog_ids", tuple(self.catalog_ids))
        if tuple(action.index for action in self.actions) != tuple(range(len(self.actions))):
            raise ValueError("Draft actions must retain their contiguous original order")

    @classmethod
    def capture(cls, match_id: str, snapshot: DraftSnapshot) -> "DraftTranscript":
        return cls(match_id, snapshot.actions, snapshot.phase, snapshot.catalog.heroes)
