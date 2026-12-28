"""Batches, bounded concurrency and split-and-retry. Ported from the old app/agent.py."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence

from content0.llm.client import LLMAuthError, LLMError, LLMNotConfigured

# Asking again cannot help with these: they stop the run instead of degrading item by item.
FATAL_LLM_ERRORS: tuple[type[LLMError], ...] = (LLMNotConfigured, LLMAuthError)


def batches[T](items: Sequence[T], size: int) -> list[list[T]]:
    size = max(1, size)
    return [list(items[index:index + size]) for index in range(0, len(items), size)]


async def gather_limited[R](tasks: Sequence[Callable[[], Awaitable[R]]], limit: int) -> list[R]:
    """Run the tasks with at most ``limit`` at once (``CONTENT0_LLM_PARALLEL``), keeping their order.
    Every task runs to its end; the first exception (in task order) is then raised."""
    semaphore = asyncio.Semaphore(max(1, limit))

    async def run(task: Callable[[], Awaitable[R]]) -> R:
        async with semaphore:
            return await task()

    results = await asyncio.gather(*(run(task) for task in tasks), return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    return list(results)  # type: ignore[arg-type]


async def with_split_retry[T](fn: Callable[[list[T]], Awaitable[None]], batch: list[T],
                           on_fail: Callable[[T, Exception], None], *, limit: int = 1) -> None:
    """Run the batch; on ``LLMError`` retry each item alone; items that still fail go to ``on_fail``.
    Exceptions that are not ``LLMError`` propagate, and so do a missing configuration and a rejected key."""
    if not batch:
        return
    try:
        await fn(batch)
        return
    except FATAL_LLM_ERRORS:
        raise
    except LLMError as exc:
        if len(batch) == 1:
            on_fail(batch[0], exc)
            return

    async def alone(item: T) -> None:
        try:
            await fn([item])
        except FATAL_LLM_ERRORS:
            raise
        except LLMError as exc:
            on_fail(item, exc)

    await gather_limited([lambda item=item: alone(item) for item in batch], limit)  # type: ignore[misc]


async def run_batched[T](fn: Callable[[list[T]], Awaitable[None]], items: Sequence[T], size: int,
                      on_fail: Callable[[T, Exception], None], *, limit: int = 1) -> None:
    """``batches`` + ``gather_limited`` + ``with_split_retry``: every item ends up handled by ``fn`` or
    handed to ``on_fail``."""
    groups = batches(items, size)
    await gather_limited([lambda group=group: with_split_retry(fn, group, on_fail, limit=limit)  # type: ignore[misc]
                          for group in groups], limit)
