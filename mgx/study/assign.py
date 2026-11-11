"""Per-question left/right assignment, balanced in pairs and reproducible from the session seed."""

import random

_OTHER = {"graph": "baseline", "baseline": "graph"}


def assign_slots(seed: int, k: int) -> dict[str, str]:
    rng = random.Random(f"{seed}:{k // 2}")
    first = "graph" if rng.random() < 0.5 else "baseline"
    left = first if k % 2 == 0 else _OTHER[first]
    return {"left": left, "right": _OTHER[left]}
