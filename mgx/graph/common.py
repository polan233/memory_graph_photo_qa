"""Similarity helpers and text embeddings for graph edge building."""

from __future__ import annotations

import hashlib
import math
import os
import re
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from mgx.photo_io.embedding import skip_embedding

TEXT_EMBED_MODEL = os.getenv("MEMORY_EMBED_MODEL", "text-embedding-v4")
TEXT_EMBED_DIMENSIONS = int(os.getenv("MEMORY_EMBED_DIMENSIONS", "1024"))
TEXT_EMBED_BATCH = 10
FAKE_EMBED_DIM = 64


def clamp(value: float) -> float:
    return max(-1.0, min(1.0, float(value)))


def cosine_similarity(lhs: Sequence[float], rhs: Sequence[float]) -> float:
    if not len(lhs) or not len(rhs) or len(lhs) != len(rhs):
        return 0.0
    left = np.asarray(lhs, dtype=np.float32)
    right = np.asarray(rhs, dtype=np.float32)
    denom = float(np.linalg.norm(left) * np.linalg.norm(right))
    if denom <= 0:
        return 0.0
    return clamp(float(np.dot(left, right)) / denom)


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _fake_embedding(text: str) -> List[float]:
    """Deterministic pseudo-random vector: equal text -> cosine 1, different -> ~0."""
    seed = int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:4], "big")
    return np.random.RandomState(seed).normal(size=FAKE_EMBED_DIM).tolist()


def embed_texts(texts: Sequence[str]) -> List[List[float]]:
    """DashScope text embeddings; `MGX_SKIP_EMBEDDING=1` yields deterministic fake vectors."""
    if skip_embedding():
        return [_fake_embedding(t) for t in texts]
    from openai import OpenAI

    client = OpenAI(
        api_key=os.environ["DASHSCOPE_API_KEY"],
        base_url=os.getenv(
            "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
        ),
    )
    out: List[List[float]] = []
    for start in range(0, len(texts), TEXT_EMBED_BATCH):
        resp = client.embeddings.create(
            model=TEXT_EMBED_MODEL,
            input=list(texts[start : start + TEXT_EMBED_BATCH]),
            dimensions=TEXT_EMBED_DIMENSIONS,
            encoding_format="float",
        )
        out.extend(list(item.embedding) for item in resp.data)
    return out


def ensure_text_embeddings(values: Sequence[str], cache: Dict[str, List[float]]) -> None:
    pending = list(
        dict.fromkeys(n for n in map(normalize_text, values) if n and n not in cache)
    )
    if not pending:
        return
    for text, vec in zip(pending, embed_texts(pending)):
        cache[text] = [float(v) for v in vec]


def text_similarity(lhs: str, rhs: str, cache: Dict[str, List[float]]) -> float:
    l_text, r_text = normalize_text(lhs), normalize_text(rhs)
    if not l_text or not r_text:
        return 0.0
    ensure_text_embeddings([l_text, r_text], cache)
    return cosine_similarity(cache.get(l_text, []), cache.get(r_text, []))


def best_text_match(
    lhs_values: Sequence[str],
    rhs_values: Sequence[str],
    cache: Dict[str, List[float]],
) -> Tuple[float, Optional[Tuple[str, str]]]:
    """Highest pairwise similarity over non-empty values, with the matching pair."""
    best, pair = 0.0, None
    for lhs in lhs_values:
        if not normalize_text(lhs):
            continue
        for rhs in rhs_values:
            if not normalize_text(rhs):
                continue
            score = text_similarity(lhs, rhs, cache)
            if pair is None or score > best:
                best, pair = score, (lhs, rhs)
    return best, pair


def max_text_similarity(
    lhs_values: Sequence[str],
    rhs_values: Sequence[str],
    cache: Dict[str, List[float]],
) -> float:
    return best_text_match(lhs_values, rhs_values, cache)[0]


def parse_ymd(time_value: Optional[str]) -> Tuple[Optional[int], Optional[int], Optional[int]]:
    text = str(time_value or "").strip()
    if not text:
        return None, None, None
    matched = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text)
    if not matched:
        return None, None, None
    year, month, day = (int(g) for g in matched.groups())
    if not (1 <= month <= 12) or not (1 <= day <= 31):
        return None, None, None
    return year, month, day


def month_circle(month: int) -> Tuple[float, float]:
    angle = 2.0 * math.pi * float(month) / 12.0
    return math.cos(angle), math.sin(angle)


def season_similarity(lhs_month: int, rhs_month: int) -> float:
    return cosine_similarity(month_circle(lhs_month), month_circle(rhs_month))


def year_similarity(lhs_year: int, rhs_year: int) -> float:
    span = max(1.0, float(os.getenv("EXPLORER_YEAR_SPAN_YEARS", "20")))
    return max(0.0, 1.0 - abs(int(lhs_year) - int(rhs_year)) / span)


def day_vector(month: int, day: int) -> Tuple[float, float, float]:
    angle_month = 2.0 * math.pi * float(month) / 12.0
    angle_day = 2.0 * math.pi * float(day) / 31.0
    return math.cos(angle_month), math.sin(angle_month), math.sin(angle_day)


def compose_ai_event(caption: object, activity: object) -> str:
    parts = [str(caption or "").strip(), str(activity or "").strip()]
    return " · ".join(p for p in parts if p)
