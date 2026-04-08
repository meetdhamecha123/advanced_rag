"""
Async concurrency utilities.
gather_with_concurrency — prevents thundering herd problems in parallel retrieval.
"""

import asyncio
from typing import Any, Coroutine, TypeVar

T = TypeVar("T")


async def gather_with_concurrency(
    *coroutines: Coroutine[Any, Any, T],
    max_concurrency: int = 10,
    return_exceptions: bool = False,
) -> list[T]:
    """
    Run coroutines concurrently with a max concurrency cap.
    Prevents resource exhaustion when running many parallel tasks.
    """
    semaphore = asyncio.Semaphore(max_concurrency)

    async def sem_wrap(coro: Coroutine) -> Any:
        async with semaphore:
            return await coro

    return await asyncio.gather(
        *[sem_wrap(c) for c in coroutines],
        return_exceptions=return_exceptions,
    )


async def run_with_timeout(coro: Coroutine[Any, Any, T], timeout: float) -> T:
    """Run a coroutine with a strict timeout."""
    try:
        return await asyncio.wait_for(coro, timeout=timeout)
    except asyncio.TimeoutError:
        raise TimeoutError(f"Operation timed out after {timeout}s")
