"""One lifecycle-owned asynchronous consumer of the durable local outbox."""

import asyncio
import logging
import math
import random
import time
from collections.abc import Awaitable, Callable

from ..infrastructure.async_tasks import complete_before_cancel
from .domain import DeliveryBlocked, DeliveryRetryable, FinalMatchResult
from .local_store import LocalResultStore
from .ports import ResultReporter

_logger = logging.getLogger(__name__)


@complete_before_cancel
async def _io[T, **P](operation: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    # Finite disk operations must finish before the lifecycle releases directory ownership.
    return await asyncio.to_thread(operation, *args, **kwargs)


class DeliveryWorker:
    def __init__(
        self,
        store: LocalResultStore,
        reporter: ResultReporter,
        on_status: Callable[[FinalMatchResult, str], Awaitable[None]] | None = None,
        retry_initial: float = 1,
        retry_max: float = 60,
        poll_seconds: float = 0.25,
    ) -> None:
        if (
            not all(math.isfinite(value) for value in (retry_initial, retry_max, poll_seconds))
            or not 0 < retry_initial <= retry_max
            or poll_seconds <= 0
        ):
            raise ValueError("Invalid delivery timing")
        self.store = store
        self.reporter = reporter
        self.on_status = on_status
        self.retry_initial = retry_initial
        self.retry_max = retry_max
        self.poll_seconds = poll_seconds
        self.healthy = True
        self._recovered = False
        self._run_lock = asyncio.Lock()

    async def run(self) -> None:
        try:
            while True:
                await self.run_once()
                await asyncio.sleep(self.poll_seconds)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.healthy = False
            _logger.error("Result delivery worker stopped; readiness is false")
            raise

    async def run_once(self) -> None:
        async with self._run_lock:
            try:
                if not self._recovered:
                    await _io(self.store.recover)
                    self._recovered = True
                results = await _io(self.store.pending, time.time())
                for result in results:
                    await self._deliver(result)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.healthy = False
                raise

    async def _deliver(self, result: FinalMatchResult) -> None:
        await _io(self.store.begin, result.match_id)
        state = "CONFIRMED"
        try:
            await self.reporter.report(result)
        except DeliveryBlocked as error:
            await _io(self.store.block, result.match_id, error.code)
            state = "BLOCKED"
        except DeliveryRetryable as error:
            attempts = await _io(self.store.attempts, result.match_id)
            if error.code == "INTERNAL" and attempts >= 3:
                await _io(self.store.block, result.match_id, error.code)
                state = "BLOCKED"
            else:
                base = min(self.retry_max, self.retry_initial * 2 ** min(attempts - 1, 30))
                delay = min(self.retry_max, random.uniform(base * 0.8, base * 1.2))
                await _io(self.store.retry, result.match_id, error.code, delay)
                state = "PENDING"
        else:
            # A crash before this commit intentionally causes an idempotent backend retry.
            await _io(self.store.confirm, result.match_id)
        if self.on_status is not None:
            await self.on_status(result, state)
