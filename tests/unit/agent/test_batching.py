"""Batches, bounded concurrency and split-and-retry (ported from the old app)."""

from __future__ import annotations

import asyncio

import pytest

from content0.agent.batching import batches, gather_limited, run_batched, with_split_retry
from content0.llm.client import LLMAuthError, LLMInvalidOutput, LLMNotConfigured, LLMTruncated


def test_batches_keep_order_and_never_exceed_the_size() -> None:
    assert batches([1, 2, 3, 4, 5, 6, 7], 3) == [[1, 2, 3], [4, 5, 6], [7]]
    assert batches([], 4) == []
    assert batches([1, 2], 0) == [[1], [2]]                     # a size below one is one


def test_gather_limited_keeps_the_order_and_respects_the_limit() -> None:
    running = peak = 0

    async def task(value: int) -> int:
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01 * (5 - value))                 # later tasks finish first
        running -= 1
        return value * 10

    results = asyncio.run(gather_limited([lambda value=value: task(value) for value in range(5)], 2))

    assert results == [0, 10, 20, 30, 40] and peak == 2


def test_a_failed_batch_is_retried_item_by_item_and_only_the_bad_item_goes_to_on_fail() -> None:
    calls: list[list[str]] = []
    done: list[str] = []
    failed: list[tuple[str, str]] = []

    async def fn(items: list[str]) -> None:
        calls.append(list(items))
        if len(items) > 1:
            raise LLMTruncated("cut off")
        if items == ["b"]:
            raise LLMInvalidOutput("still bad")
        done.extend(items)

    asyncio.run(with_split_retry(fn, ["a", "b", "c"], lambda item, error: failed.append((item, error.code))))

    assert calls == [["a", "b", "c"], ["a"], ["b"], ["c"]]
    assert done == ["a", "c"] and failed == [("b", "llm_invalid_output")]


def test_a_single_item_that_fails_is_not_asked_twice() -> None:
    calls = 0
    failed: list[str] = []

    async def fn(items: list[str]) -> None:
        nonlocal calls
        calls += 1
        raise LLMTruncated("cut off")

    asyncio.run(with_split_retry(fn, ["only"], lambda item, error: failed.append(item)))

    assert calls == 1 and failed == ["only"]


@pytest.mark.parametrize("error", [ValueError("a bug"), LLMNotConfigured(), LLMAuthError()])
def test_errors_that_asking_again_cannot_fix_propagate(error: Exception) -> None:
    async def fn(items: list[str]) -> None:
        raise error

    with pytest.raises(type(error)):
        asyncio.run(run_batched(fn, ["a", "b"], 2, lambda item, exc: pytest.fail("must not degrade")))


def test_run_batched_handles_every_item_exactly_once() -> None:
    seen: list[int] = []

    async def fn(items: list[int]) -> None:
        seen.extend(items)

    asyncio.run(run_batched(fn, list(range(10)), 4, lambda item, exc: None, limit=3))

    assert sorted(seen) == list(range(10))
