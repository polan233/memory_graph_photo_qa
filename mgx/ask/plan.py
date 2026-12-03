"""Query decomposition and retrieval augmentation shared by both ask methods (one LLM call)."""

from __future__ import annotations

import os
import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional

from mgx.llm import QwenEngine, invoke_json_with_backoff

FIELD_KEYS = ("event", "environment", "fuzzy_time", "location", "text")
MAX_PARAPHRASES = 3
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CAPTURE_YMD = re.compile(r"(\d{4})[-/:](\d{1,2})[-/:](\d{1,2})")
_EXPLICIT_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_ALBUM_RANGE_CACHE: dict[tuple[str, int, int], dict[str, str] | None] = {}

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
- time_range：问题给出明确或可换算的日期范围时填 {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}，否则为 null。今天是 {today}。相册照片的拍摄日期范围是 {album_range}。问题没写年份的月份、日期或节日，取相册时间范围内最近的那一次；「今年」「去年」「上个月」等相对说法以今天为准；问题写明了年份就照写。相册范围未知时，没写年份的说法仍按今天换算。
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


def _capture_date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    matched = _CAPTURE_YMD.search(value.strip())
    if not matched:
        return None
    year, month, day = (int(part) for part in matched.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _read_album_capture_range(path: Path) -> dict[str, str] | None:
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    rows = conn.execute("SELECT exif_time FROM photos").fetchall()
    conn.close()
    found = [day for (raw,) in rows if (day := _capture_date(raw))]
    if not found:
        return None
    return {"start": min(found).isoformat(), "end": max(found).isoformat()}


def album_capture_range(run_db: Path) -> dict[str, str] | None:
    """Earliest and latest capture dates in this run, cached until run.db changes."""
    path = run_db.expanduser()
    if not path.is_file():
        return None
    stat = path.stat()
    key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    if key not in _ALBUM_RANGE_CACHE:
        _ALBUM_RANGE_CACHE[key] = _read_album_capture_range(path)
    return _ALBUM_RANGE_CACHE[key]


def _add_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def _overlaps(start: date, end: date, album_start: date, album_end: date) -> bool:
    return start <= album_end and end >= album_start


def align_time_range(
    question: str, time_range: dict[str, str] | None, album_range: dict[str, str] | None
) -> tuple[dict[str, str] | None, bool]:
    """Shift an undated range by whole years to the latest overlap with the album."""
    if time_range is None or not album_range or _EXPLICIT_YEAR.search(question):
        return time_range, False
    start, end = date.fromisoformat(time_range["start"]), date.fromisoformat(time_range["end"])
    album_start, album_end = date.fromisoformat(album_range["start"]), date.fromisoformat(album_range["end"])
    if _overlaps(start, end, album_start, album_end):
        return time_range, False
    best: tuple[date, date] | None = None
    for delta in range(album_start.year - end.year - 1, album_end.year - start.year + 2):
        if delta == 0:
            continue
        shifted_start, shifted_end = _add_years(start, delta), _add_years(end, delta)
        if shifted_start > shifted_end or not _overlaps(shifted_start, shifted_end, album_start, album_end):
            continue
        if best is None or (shifted_start, shifted_end) > best:
            best = (shifted_start, shifted_end)
    if best is None:
        return time_range, False
    return {"start": best[0].isoformat(), "end": best[1].isoformat()}, True


def _format_plan_prompt(question: str, album_range: dict[str, str] | None) -> str:
    album_text = "未知" if not album_range else f"{album_range['start']} 至 {album_range['end']}"
    return (
        PLAN_PROMPT.replace("{today}", date.today().isoformat())
        .replace("{album_range}", album_text)
        .replace("{question}", question.strip())
    )


def make_plan_call(
    question: str,
    *,
    album_range: dict[str, str] | None = None,
    invoke: Optional[Callable[[str], Any]] = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    prompt = _format_plan_prompt(question, album_range)
    model = ask_plan_model()
    call = invoke or (lambda p: invoke_json_with_backoff(QwenEngine(model_name=model, enable_thinking=False), p))
    raw = call(prompt)
    plan = parse_plan(raw, question)
    plan["time_range"], plan["time_range_shifted"] = align_time_range(question, plan["time_range"], album_range)
    return plan, {"model": model, "prompt": prompt, "raw": raw}


def make_plan(
    question: str,
    *,
    album_range: dict[str, str] | None = None,
    invoke: Optional[Callable[[str], Any]] = None,
) -> dict[str, Any]:
    return make_plan_call(question, album_range=album_range, invoke=invoke)[0]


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
