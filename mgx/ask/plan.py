"""Query decomposition and retrieval augmentation shared by both ask methods (one LLM call)."""

from __future__ import annotations

import os
import re
from datetime import date
from typing import Any, Callable, Optional

from mgx.llm import QwenEngine, invoke_json_with_backoff

FIELD_KEYS = ("event", "environment", "fuzzy_time", "location", "text")
MAX_PARAPHRASES = 3
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PLAN_PROMPT = """你是个人照片检索的查询拆解器。用户用自然语言询问自己拍过的照片。请把问题拆成检索用的结构化查询，只输出一个 JSON 对象，格式如下：
{"main_query": "...", "paraphrases": ["...", "..."], "fields": {"event": "", "environment": "", "objects": [], "fuzzy_time": "", "location": "", "text": ""}, "time_range": null, "people": []}

字段说明：
- main_query：把问题改写成一条完整、具体、适合匹配照片描述的检索句。
- paraphrases：2-3 条与 main_query 意思相同但用词不同的检索句。
- fields.event：照片里的活动或事件，如「喝咖啡」「爬山」。
- fields.environment：场景或环境，如「海边」「室内餐厅」。
- fields.objects：照片里可能出现的物体名词列表。
- fields.fuzzy_time：模糊时段，如「夏天」「晚上」「春节」。
- fields.location：地名，如「上海」「京都」。
- fields.text：照片里可能出现的文字，如招牌、票据、屏幕上的字。
- time_range：问题给出明确或可换算的日期范围时填 {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}，否则为 null。今天是 {today}。
- people：问题里提到的人名列表。

问题没有提到的字段留空字符串或空列表，不要猜测。

问题：{question}
"""


def ask_plan_model() -> str:
    return os.getenv("MGX_ASK_PLAN_MODEL", "qwen3.6-flash")


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _texts(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(t for t in map(_text, value) if t))


def _time_range(raw: Any) -> dict[str, str] | None:
    if not isinstance(raw, dict):
        return None
    start, end = _text(raw.get("start")), _text(raw.get("end"))
    if not (_DATE_RE.match(start) and _DATE_RE.match(end)) or start > end:
        return None
    return {"start": start, "end": end}


def parse_plan(raw: Any, question: str) -> dict[str, Any]:
    """Normalized plan; a non-dict reply falls back to the question as the only query."""
    data = raw if isinstance(raw, dict) else {}
    main = _text(data.get("main_query")) or question.strip()
    fields_raw = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    fields: dict[str, Any] = {key: _text(fields_raw.get(key)) for key in FIELD_KEYS}
    fields["objects"] = _texts(fields_raw.get("objects"))
    return {
        "main_query": main,
        "paraphrases": [p for p in _texts(data.get("paraphrases")) if p != main][:MAX_PARAPHRASES],
        "fields": fields,
        "time_range": _time_range(data.get("time_range")),
        "people": _texts(data.get("people")),
        "plan_fallback": not isinstance(raw, dict),
    }


def make_plan_call(question: str, *, invoke: Optional[Callable[[str], Any]] = None) -> tuple[dict[str, Any], dict[str, Any]]:
    prompt = PLAN_PROMPT.replace("{today}", date.today().isoformat()).replace("{question}", question.strip())
    model = ask_plan_model()
    call = invoke or (lambda p: invoke_json_with_backoff(QwenEngine(model_name=model, enable_thinking=False), p))
    raw = call(prompt)
    return parse_plan(raw, question), {"model": model, "prompt": prompt, "raw": raw}


def make_plan(question: str, *, invoke: Optional[Callable[[str], Any]] = None) -> dict[str, Any]:
    return make_plan_call(question, invoke=invoke)[0]


def domain_queries(plan: dict[str, Any]) -> dict[str, list[str]]:
    queries = {"main": [plan["main_query"], *plan["paraphrases"]]}
    for key in FIELD_KEYS:
        if plan["fields"][key]:
            queries[key] = [plan["fields"][key]]
    if plan["fields"]["objects"]:
        queries["objects"] = list(plan["fields"]["objects"])
    return queries


def query_texts(plan: dict[str, Any]) -> list[str]:
    return list(dict.fromkeys(t for texts in domain_queries(plan).values() for t in texts))
