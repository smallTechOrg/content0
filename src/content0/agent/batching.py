"""Batches, bounded concurrency and split-and-retry. Ported from the old app/agent.py.
(Slice P1-E fills this in.)"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

_OWNER = "P1-E: agent/batching.py"


def batches[T](items: Sequence[T], size: int) -> list[list[T]]:
    raise NotImplementedError(_OWNER)


async def gather_limited[R](tasks: Sequence[Callable[[], Awaitable[R]]], limit: int) -> list[R]:
    """Run the tasks with at most ``limit`` at once (``CONTENT0_LLM_PARALLEL``), keeping their order."""
    raise NotImplementedError(_OWNER)


async def with_split_retry[T](fn: Callable[[list[T]], Awaitable[None]], batch: list[T],
                           on_fail: Callable[[T, Exception], None]) -> None:
    """Run the batch; on ``LLMError`` retry each item alone; items that still fail go to ``on_fail``.
    Exceptions that are not ``LLMError`` propagate."""
    raise NotImplementedError(_OWNER)
