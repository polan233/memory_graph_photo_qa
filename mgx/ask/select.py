"""Cross-domain photo selection shared by both ask methods."""

from __future__ import annotations

from mgx.retrieve.nl import cross_select_photos


def domain_scores(domain_hits: dict[str, dict[int, float]], photo_id: int) -> dict[str, float]:
    """Scores of one photo in each domain that hit it, rounded to 4 decimals."""
    return {
        domain: round(scores[photo_id], 4)
        for domain, scores in domain_hits.items()
        if photo_id in scores
    }


def select_photos(domain_hits: dict[str, dict[int, float]], *, limit: int) -> list[dict]:
    """`main` photos plus photos hit by at least two other domains, ranked by hit count then main score."""
    return [
        {
            "photo_id": pid,
            "matched_domains": domain_scores(domain_hits, pid),
            "expanded": False,
            "via": [],
        }
        for pid in cross_select_photos(domain_hits, nl_key="main", limit=limit)
    ]
