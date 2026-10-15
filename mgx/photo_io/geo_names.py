"""Localize offline `reverse_geocode` admin names to Simplified Chinese, one cached text-model call per tuple."""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from mgx.config import CACHE_ROOT_PATH, DATA_ROOT
from mgx.photo_io.admin_schema import NAME_EN_KEYS as NAME_LEVELS

logger = logging.getLogger(__name__)

# Bump when GEO_PROMPT or the offline level mapping in `geocode.offline_regeo` changes; old cache keys then miss.
GEO_NAMES_VERSION = 2

GEO_PROMPT = """<task>把一个境外地址的各级行政区名翻译成常用的简体中文名。</task>

<input>
country：{country}
province：{province}
city：{city}
district：{district}
township：{township}
</input>

<rules>
- 使用标准中文译名，如 Japan → 日本，Kyoto → 京都府，Kyōto Shi → 京都市
- 每个名字留在原来的字段上，不要调整层级
- 空字段保持为空，不要补全
</rules>

<output_format>
只返回一个 JSON 对象，不要解释：
{{"country": "...", "province": "...", "city": "...", "district": "...", "township": "..."}}
</output_format>
"""

Invoke = Callable[[str], Optional[Any]]

# Ingest geocodes from worker threads. The lock guards only cache file reads and merge-writes, never the
# model call, so concurrent misses on one tuple may each call the model.
_LOCK = threading.Lock()


def cache_path() -> Path:
    return (CACHE_ROOT_PATH or DATA_ROOT) / "cache" / "geo_names_zh.json"


def default_invoke(prompt: str) -> Optional[Any]:
    from mgx.llm import QwenEngine, invoke_json_with_backoff, topic_text_model

    return invoke_json_with_backoff(QwenEngine(model_name=topic_text_model(), max_retries=0), prompt)


def _read_cache(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        cache = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("unreadable geo names cache %s, starting empty: %s", path, exc)
        return {}
    return cache if isinstance(cache, dict) else {}


def _valid_reply(data: Any, names: tuple[str, ...]) -> bool:
    """Every level is a string, non-empty exactly where the input level is."""
    return isinstance(data, dict) and all(
        isinstance(data.get(k), str) and bool(data[k].strip()) == bool(name) for k, name in zip(NAME_LEVELS, names)
    )


def _translate(names: tuple[str, ...], invoke: Invoke) -> dict | None:
    path = cache_path()
    key = "|".join((f"v{GEO_NAMES_VERSION}", *names))
    with _LOCK:
        cached = _read_cache(path).get(key)
    if cached is not None:
        return cached
    if not os.getenv("DASHSCOPE_API_KEY"):
        return None
    data = invoke(GEO_PROMPT.format(**dict(zip(NAME_LEVELS, names))))
    if not _valid_reply(data, names):
        return None
    zh = {k: data[k].strip() for k in NAME_LEVELS}
    # One romanized name on two levels (ward-shifted Tokyo/Tokyo) must translate identically across tuples.
    for i in range(1, len(NAME_LEVELS)):
        if names[i] and names[i] == names[i - 1]:
            zh[NAME_LEVELS[i]] = zh[NAME_LEVELS[i - 1]]
    with _LOCK:
        cache = _read_cache(path) | {key: zh}
        path.parent.mkdir(parents=True, exist_ok=True)
        # CLI ingest and the Flask pipeline may write the same file from different processes.
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    return zh


def _formatted(zh: dict) -> str:
    parts: list[str] = []
    for name in (zh[k] for k in NAME_LEVELS):
        if name and (not parts or parts[-1] != name):
            parts.append(name)
    return "".join(parts)


def localize_admin(admin: dict, *, invoke: Invoke = default_invoke) -> dict:
    """Chinese country..township with the romanized originals in `name_en`; unchanged when not offline or untranslated."""
    if admin.get("source") != "reverse_geocode":
        return admin
    names = tuple(str(admin.get(k) or "") for k in NAME_LEVELS)
    zh = _translate(names, invoke) if any(names) else None
    if zh is None:
        return admin
    return {
        **admin,
        **zh,
        "formatted_address": _formatted(zh),
        "name_en": dict(zip(NAME_LEVELS, names)),
    }
