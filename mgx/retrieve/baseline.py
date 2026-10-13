"""BaselineRetriever protocol stub — implementation deferred to a later experiment."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class BaselineRetriever(Protocol):
    def retrieve(self, query: str, *, limit: int = 16) -> list[dict]: ...


class NotImplementedBaseline:
    """Placeholder that satisfies BaselineRetriever but raises on use."""

    def retrieve(self, query: str, *, limit: int = 16) -> list[dict]:
        raise NotImplementedError("BaselineRetriever implementation deferred")
