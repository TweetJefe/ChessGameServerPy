from typing import Protocol

from .domain import FinalMatchResult


class ResultReporter(Protocol):
    """Return only for authenticated matching STORED or ALREADY_STORED acknowledgement."""

    async def report(self, result: FinalMatchResult) -> None: ...


class DurableResultStore(Protocol):
    def save(self, result: FinalMatchResult) -> None: ...
