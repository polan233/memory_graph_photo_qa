"""Cross-domain photo selection shared by both ask methods."""

from __future__ import annotations

from mgx.retrieve.nl import cross_select_photos


def select_photos(domain_hits: dict[str, dict[int, float]], *, limit: int) -> list[dict]:
    """`main` photos plus photos hit by at least two other domains, ranked by hit count then main score."""
    return [
        {
            "photo_id": pid,
            "matched_domains": {d: round(h[pid], 4) for d, h in domain_hits.items() if pid in h},
            "expanded": False,
            "via": [],
        }
        for pid in cross_select_photos(domain_hits, nl_key="main", limit=limit)
    ]
