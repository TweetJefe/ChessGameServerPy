"""Non-finite polling/backoff settings must fail before starting a worker."""

from pathlib import Path

import pytest
from mobachess_server.result_delivery.domain import FinalMatchResult
from mobachess_server.result_delivery.local_store import LocalResultStore
from mobachess_server.result_delivery.worker import DeliveryWorker


class Reporter:
    async def report(self, result: FinalMatchResult) -> None:
        pass


@pytest.mark.parametrize(
    "timing",
    (
        {"poll_seconds": float("nan")},
        {"poll_seconds": float("inf")},
        {"retry_max": float("inf")},
        {"retry_initial": float("inf"), "retry_max": float("inf")},
    ),
    ids=("nan_poll", "infinite_poll", "infinite_retry_max", "infinite_retry_initial"),
)
def test_worker_rejects_nonfinite_timing(tmp_path: Path, timing: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="Invalid delivery timing"):
        DeliveryWorker(LocalResultStore(tmp_path), Reporter(), **timing)
