"""Complete finite state transitions before honoring cancellation."""

import asyncio
from collections.abc import Callable, Coroutine
from functools import wraps
from typing import Any


def complete_before_cancel[T, **P](
    operation: Callable[P, Coroutine[Any, Any, T]],
) -> Callable[P, Coroutine[Any, Any, T]]:
    """Keep locks until storage, state adoption and publication have finished.

    Cancelling to_thread does not stop its worker. Shield the whole transition,
    including subsequent state adoption, rather than shielding only the write.
    Apply this only to finite operations, never to a background worker loop.
    """

    @wraps(operation)
    async def complete(*args: P.args, **kwargs: P.kwargs) -> T:
        task = asyncio.create_task(operation(*args, **kwargs))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            # Retrieve the outcome and preserve storage/transition failures.
            task.result()
            raise

    return complete
