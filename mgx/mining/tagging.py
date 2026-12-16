"""Per-photo time/location/event tags written as `alias` units; they replace human aliases in mining."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from mgx.concurrency import thread_map
from mgx.graph.context_units import text_hash

TAG_KINDS = ("time", "location", "event")
MAX_TAGS = 3
_SPLIT_RE = re.compile(r"[,，、;；]")

TAG_PROMPT = """<task>根据一张照片的文字描述，给出地点标签和事件标签。</task>

<input>
环境：{environment}
模糊地点：{fuzzy_location}
事件：{event}
照片中的文字：{all_text}
</input>

<rules>
- location：1-3 个地点标签，描述拍摄场所，如「火锅店」「海边」「外滩」
- event：1-3 个事件标签，描述正在发生的事，如「朋友聚餐」「毕业典礼」
- 标签是中文短名词短语，可以用地名、店名、景点、活动名等专名
- 不要包含人名
- 照片中的文字只用来辨认场所和活动（如招牌、横幅）；与画面活动无关的文字不要生成标签
- 无法判断时返回空列表
</rules>

<output_format>
只返回一个 JSON 对象，不要输出其他内容：
{{"location": ["..."], "event": ["..."]}}
</output_format>
"""

Invoke = Callable[[str], Optional[Any]]


def split_phrases(text) -> list[str]:
    return list(dict.fromkeys(p.strip() for p in _SPLIT_RE.split(str(text or "")) if p.strip()))


def _tag_list(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    return list(dict.fromkeys(s.strip() for s in raw if isinstance(s, str) and s.strip()))[:MAX_TAGS]


def default_invoke(prompt: str) -> Optional[Any]:
    from mgx.llm import QwenEngine, invoke_json_with_backoff
    from mgx.llm import topic_text_model

    return invoke_json_with_backoff(QwenEngine(model_name=topic_text_model(), max_retries=0), prompt)


def _model_tags(payload: dict, cache_file: Path, invoke: Invoke) -> dict | None:
    fields = {
        "environment": str(payload.get("environment") or "").strip(),
        "fuzzy_location": str(payload.get("ai_location") or "").strip(),
        "event": str(payload.get("ai_event") or "").strip(),
        "all_text": str(payload.get("all_text") or "").strip(),
    }
    if cache_file.exists():
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        if cached.get("inputs") == fields:
            return {"location": cached["location"], "event": cached["event"]}
    if not any(fields.values()):
        return {"location": [], "event": []}
    data = invoke(TAG_PROMPT.format(**fields))
    if not (isinstance(data, dict) and {"location", "event"} <= data.keys()):
        return None
    tags = {"location": _tag_list(data.get("location")), "event": _tag_list(data.get("event"))}
    tmp = cache_file.with_name(cache_file.name + ".tmp")
    tmp.write_text(json.dumps({"inputs": fields, **tags}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, cache_file)
    return tags


def generate_tags(graph_conn, *, cache_dir: Path, invoke: Invoke = default_invoke) -> dict[str, int]:
    """Rewrite all `alias` units from node payloads; returns tag counts per kind and failed photo count."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    rows = graph_conn.execute(
        "SELECT id, photo_id, payload_json FROM nodes WHERE type='memory' ORDER BY photo_id"
    ).fetchall()
    jobs = [(json.loads(row["payload_json"]), cache_dir / f"{row['photo_id']}.json") for row in rows]
    model_tags = thread_map(lambda job: _model_tags(*job, invoke), jobs)

    graph_conn.execute("DELETE FROM context_text_units WHERE unit_type='alias'")
    now = datetime.now(timezone.utc).isoformat()
    stats = {kind: 0 for kind in TAG_KINDS}
    failed = 0
    for row, (payload, _), tags in zip(rows, jobs, model_tags):
        if tags is None:
            failed += 1
            tags = {"location": [], "event": []}
        tags["time"] = split_phrases(payload.get("ai_time"))
        for kind in TAG_KINDS:
            for text in tags[kind]:
                graph_conn.execute(
                    "INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at)"
                    " VALUES (?, ?, 'alias', ?, ?, ?, '{}', ?)",
                    (row["id"], row["photo_id"], kind, text, text_hash(text), now),
                )
                stats[kind] += 1
    graph_conn.commit()
    return {**stats, "failed": failed}
