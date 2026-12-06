from typing import Protocol

from .domain import DraftTranscript


class DraftTranscriptStore(Protocol):
    def save(self, transcript: DraftTranscript) -> None: ...
