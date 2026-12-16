"""Constraint-aware, complete candidate selection shared by both ask methods."""

from __future__ import annotations

from collections.abc import Iterable

_DOMAIN_ORDER = ("time_range", "location", "people", "text", "event", "objects", "environment", "fuzzy_time", "main")
_REQUIRED_DOMAINS = ("time_range", "location")
_DOMAIN_PRIORITY = 2


def domain_scores(domain_hits: dict[str, dict[int, float]], photo_id: int) -> dict[str, float]:
    """Scores of one photo in each domain that hit it, rounded to 4 decimals."""
    return {
        domain: round(scores[photo_id], 4)
        for domain, scores in domain_hits.items()
        if photo_id in scores
    }


def constraint_photo_ids(
    domain_hits: dict[str, dict[int, float]], required_domains: Iterable[str] = _REQUIRED_DOMAINS
) -> set[int] | None:
    """Intersection of active explicit constraints; None means no active constraints."""
    active = [domain for domain in required_domains if domain in domain_hits]
    if not active:
        return None
    allowed = set(domain_hits[active[0]])
    for domain in active[1:]:
        allowed &= set(domain_hits[domain])
    return allowed


def candidate_pool(domain_hits: dict[str, dict[int, float]]) -> set[int]:
    constrained = constraint_photo_ids(domain_hits)
    if constrained is not None:
        return constrained
    return {pid for hits in domain_hits.values() for pid in hits}


def _ranked(domain_hits: dict[str, dict[int, float]], pool: set[int]) -> list[int]:
    ordered: list[int] = []
    seen: set[int] = set()

    def add(pid: int) -> None:
        if pid in pool and pid not in seen:
            seen.add(pid)
            ordered.append(pid)

    domains = [*_DOMAIN_ORDER, *sorted(set(domain_hits) - set(_DOMAIN_ORDER))]
    for domain in domains:
        hits = domain_hits.get(domain, {})
        for pid in sorted(hits, key=lambda item: (-hits[item], item))[:_DOMAIN_PRIORITY]:
            add(pid)

    def key(pid: int) -> tuple:
        hit_count = sum(pid in hits for hits in domain_hits.values())
        main_score = domain_hits.get("main", {}).get(pid, 0.0)
        other_score = max(
            (scores[pid] for domain, scores in domain_hits.items() if domain != "main" and pid in scores),
            default=0.0,
        )
        return (-hit_count, -main_score, -other_score, pid)

    for pid in sorted(pool - seen, key=key):
        add(pid)
    return ordered


def select_photos(domain_hits: dict[str, dict[int, float]], *, limit: int | None = None) -> list[dict]:
    """Return every candidate; the legacy limit argument only affects answer batching elsewhere."""
    pool = candidate_pool(domain_hits)
    return [
        {
            "photo_id": pid,
            "matched_domains": domain_scores(domain_hits, pid),
            "expanded": False,
            "via": [],
        }
        for pid in _ranked(domain_hits, pool)
    ]
