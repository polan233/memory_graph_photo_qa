"""Thread pool for network-bound model calls; `MGX_CONCURRENCY` caps workers per pool (default 8)."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterable, TypeVar

T = TypeVar("T")
R = TypeVar("R")


def backoff_delay(
    attempt: int, *, base_delay: float, max_delay: float, waited: float, max_wait: float
) -> float | None:
    """Next sleep, or None once the total wait budget is spent. `attempt` is 0 for the first retry."""
    if waited >= max_wait:
        return None
    return min(base_delay * 2**attempt, max_delay, max_wait - waited)


def max_workers(env: str = "MGX_CONCURRENCY", default: int = 8) -> int:
    return max(1, int(os.getenv(env, str(default))))


def thread_map(fn: Callable[[T], R], items: Iterable[T], workers: int | None = None) -> list[R]:
    """`[fn(x) for x in items]` with calls overlapped in threads; results keep input order."""
    items = list(items)
    workers = min(workers or max_workers(), len(items))
    if workers <= 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fn, items))
