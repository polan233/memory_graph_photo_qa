"""RQ3 指标。

对应 research/FRAMING.md「联想」与 research/DRAFTS.md「2026-12-03 — RQ3 细化」。
对比指标和图谱统计都从 session 日志离线计算。本模块同时只读 graph.db 与
baseline.db；AGENTS 里「两种检索互不读对方的库」只约束问答，不约束这份分析。

- 种子：图谱 photos 里 expanded 为假的前 seed_count 张，缺省 5。不写入 CSV。
- 联想记忆：expanded 为真。来源种子是 via 的 from_photo_id，去掉照片自己。
- 线索：time_day_edge / ai_time_edge → 时间；address_edge → 地点；person_edge → 人物；
  ai_event_edge / environment_edge → 照片描述；object_edge → 物件。
  主线索是 via 里权重最高的边，并列时取先出现的一条。
- 开放线索：domain_queries 的键，加上非空的 time_range、people，经 _DOMAIN_EDGES 归类。
- 跨经历：有来源种子与它同段则是同一经历；否则缺时段则为空；全部都不同段才是跨经历。
- 跨窗：与每个来源种子都不在 baseline 时间序的同一个 iter_windows 窗口里。
- 纯联想：in_pool 为假。被采用：在图谱 cited_photo_ids。独有：不在滑窗栏 photos。
- 联想独有引用：被采用且独有。
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from pathlib import Path

from mgx.ask.graph_retrieve import _DOMAIN_EDGES
from mgx.ask.plan import FIELD_KEYS, domain_queries
from mgx.baseline.memories import info_to_memory, sort_memories
from mgx.baseline.windows import iter_windows
from mgx.mining.segments import auto_segments
from mgx.photo_io.manifest import run_dir
from mgx.study import store

CATEGORY_ORDER = ("时间", "地点", "人物", "照片描述", "物件")
EDGE_CATEGORY = {
    "time_day_edge": "时间",
    "ai_time_edge": "时间",
    "address_edge": "地点",
    "person_edge": "人物",
    "ai_event_edge": "照片描述",
    "environment_edge": "照片描述",
    "object_edge": "物件",
}
DEFAULT_SEED_COUNT = 5
DEFAULT_WINDOW = (7, 2)

QUESTION_COLUMNS = [
    "session_id",
    "participant_id",
    "run_id",
    "phase",
    "turn",
    "query_id",
    "question",
    "status",
    "question_type",
    "graph_upa",
    "graph_upc",
    "baseline_upa",
    "baseline_upc",
    "graph_cited_segments",
    "baseline_cited_segments",
    "graph_cited_no_exif",
    "baseline_cited_no_exif",
    "cited_jaccard",
    "only_graph_cited",
    "only_baseline_cited",
    "has_unique_assoc_cited",
    "assoc_count",
    "pure_assoc_count",
    "adopted_count",
    "unique_count",
    "unique_adopted_count",
    "cross_experience_unique_adopted",
    "cross_window_unique_adopted",
    "opened_cues",
    "graph_answer_chars",
    "baseline_answer_chars",
    "graph_failed",
    "baseline_failed",
    "window_source",
]
ASSOCIATION_COLUMNS = [
    "session_id",
    "turn",
    "photo_id",
    "seed_ids",
    "main_cue",
    "cue_categories",
    "multi_cue",
    "max_weight",
    "in_pool",
    "adopted",
    "unique",
    "cross_experience",
    "cross_window",
    "segment",
]

_INFO_SQL = """
SELECT photo_id, exif_time, address_full, objects, environment, activity, caption,
       text_blocks, all_text, fuzzy_time, fuzzy_location
FROM photo_info
ORDER BY photo_id
"""


class Timeline:
    def __init__(self, pairs: set[tuple[int, int]] | None, source: str):
        self.pairs = pairs
        self.source = source

    @property
    def available(self) -> bool:
        return self.pairs is not None


def ro_connect(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def resolve_seed_count(environment: dict | None) -> int:
    retrieval = (environment or {}).get("retrieval") or {}
    value = retrieval.get("seed_count", DEFAULT_SEED_COUNT)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return DEFAULT_SEED_COUNT
    return value


def seed_photo_ids(photos, seed_count: int) -> list[int]:
    if seed_count <= 0:
        return []
    ids = []
    for photo in photos or []:
        if not isinstance(photo, dict) or photo.get("expanded"):
            continue
        ids.append(int(photo["photo_id"]))
        if len(ids) >= seed_count:
            break
    return ids


def _via_items(via) -> list[dict]:
    if not isinstance(via, list):
        return []
    return [item for item in via if isinstance(item, dict) and "weight" in item]


def source_seed_ids(via, photo_id: int) -> list[int]:
    seen = []
    for item in _via_items(via):
        raw = item.get("from_photo_id")
        if raw is None:
            continue
        pid = int(raw)
        if pid == photo_id or pid in seen:
            continue
        seen.append(pid)
    return seen


def cue_fields(via) -> dict:
    main = ""
    best = None
    cats = set()
    for item in _via_items(via):
        weight = float(item["weight"])
        cat = EDGE_CATEGORY.get(item.get("edge") or "")
        if cat:
            cats.add(cat)
        if best is None or weight > best:
            best = weight
            main = cat or ""
    ordered = [cat for cat in CATEGORY_ORDER if cat in cats]
    return {
        "main_cue": main,
        "cue_categories": "|".join(ordered),
        "multi_cue": int(len(ordered) >= 2),
        "max_weight": None if best is None else round(best, 4),
    }


def _plan_ready(plan) -> bool:
    if not isinstance(plan, dict):
        return False
    fields = plan.get("fields")
    if not isinstance(fields, dict) or not isinstance(plan.get("paraphrases"), list):
        return False
    if "main_query" not in plan:
        return False
    return all(key in fields for key in (*FIELD_KEYS, "objects"))


def opened_cues(plan) -> str:
    if not _plan_ready(plan):
        return ""
    domains = set(domain_queries(plan))
    if plan.get("time_range"):
        domains.add("time_range")
    if plan.get("people"):
        domains.add("people")
    cats = set()
    for domain in domains:
        cat = EDGE_CATEGORY.get(_DOMAIN_EDGES.get(domain) or "")
        if cat:
            cats.add(cat)
    return "|".join(cat for cat in CATEGORY_ORDER if cat in cats)


def cross_experience(photo_segment: str | None, seed_segments: list[str | None]) -> bool | None:
    if not seed_segments:
        return None
    unknown = False
    for segment in seed_segments:
        if photo_segment is not None and segment is not None and segment == photo_segment:
            return False
        if photo_segment is None or segment is None:
            unknown = True
    return None if unknown else True


def cross_window(photo_id: int, seed_ids: list[int], timeline: Timeline) -> bool | None:
    if not seed_ids or not timeline.available:
        return None
    pairs = timeline.pairs or set()
    for seed in seed_ids:
        if (min(photo_id, seed), max(photo_id, seed)) in pairs:
            return False
    return True


def jaccard(left: set, right: set) -> float | None:
    if not left and not right:
        return None
    return round(len(left & right) / len(left | right), 4)


def _json_list(value):
    if not value:
        return []
    if isinstance(value, list):
        return value
    parsed = json.loads(value)
    return parsed if isinstance(parsed, list) else []


def _window_params(conn: sqlite3.Connection) -> tuple[int, int, str]:
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='baseline_meta'"
    ).fetchone()
    if not found:
        return (*DEFAULT_WINDOW, "default")
    row = conn.execute("SELECT window_size, step FROM baseline_meta LIMIT 1").fetchone()
    if row is None:
        return (*DEFAULT_WINDOW, "default")
    size, step = row["window_size"], row["step"]
    if isinstance(size, bool) or isinstance(step, bool):
        return (*DEFAULT_WINDOW, "default")
    if not isinstance(size, int) or not isinstance(step, int) or size <= 0 or step <= 0:
        return (*DEFAULT_WINDOW, "default")
    return size, step, "meta"


def _memory(row) -> dict:
    info = {
        "fuzzy_time": row["fuzzy_time"],
        "fuzzy_location": row["fuzzy_location"],
        "caption": row["caption"],
        "objects": _json_list(row["objects"]),
        "environment": row["environment"],
        "activity": row["activity"],
        "all_text": row["all_text"],
        "text_blocks": _json_list(row["text_blocks"]),
    }
    return info_to_memory(
        info,
        photo_id=int(row["photo_id"]),
        exif_time=row["exif_time"],
        address_full=row["address_full"],
    )


def load_segments(path: Path) -> dict[int, str]:
    if not path.is_file():
        return {}
    conn = ro_connect(path)
    try:
        data = auto_segments(conn)
    finally:
        conn.close()
    index = {}
    for seg in data["segments"]:
        for pid in seg["photo_ids"]:
            index[int(pid)] = seg["name"]
    return index


def load_timeline(path: Path) -> Timeline:
    if not path.is_file():
        return Timeline(None, "default")
    conn = ro_connect(path)
    try:
        has_info = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='photo_info'"
        ).fetchone()
        if not has_info:
            return Timeline(None, "default")
        size, step, source = _window_params(conn)
        rows = [dict(row) for row in conn.execute(_INFO_SQL)]
    finally:
        conn.close()
    ordered = sort_memories([_memory(row) for row in rows])
    pairs: set[tuple[int, int]] = set()
    for _, window in iter_windows(ordered, size, step):
        ids = [int(item["memory_id"]) for item in window]
        for i, left in enumerate(ids):
            for right in ids[i + 1:]:
                pairs.add((min(left, right), max(left, right)))
    return Timeline(pairs, source)


def _id_set(values) -> set[int]:
    return {int(value) for value in values or []}


def _panel_photo_ids(panel) -> set[int]:
    photos = panel.get("photos") if isinstance(panel, dict) else None
    if not isinstance(photos, list):
        return set()
    return {int(photo["photo_id"]) for photo in photos if isinstance(photo, dict) and "photo_id" in photo}


def _cited(panel) -> set[int]:
    if not isinstance(panel, dict):
        return set()
    return _id_set(panel.get("cited_photo_ids"))


def _cited_stats(ids: set[int], segments: dict[int, str]) -> tuple[int, int]:
    names = set()
    missing = 0
    for pid in ids:
        name = segments.get(pid)
        if name is None:
            missing += 1
        else:
            names.add(name)
    return len(names), missing


def _pool_flag(photo: dict) -> bool | None:
    if "in_pool" not in photo or not isinstance(photo["in_pool"], bool):
        return None
    return photo["in_pool"]


def _flag(value: bool | None) -> int | None:
    if value is None:
        return None
    return int(value)


def _chars(answer) -> int:
    return len(answer) if isinstance(answer, str) else 0


def _failed(panel) -> int:
    if not isinstance(panel, dict):
        return 1
    return int(panel.get("error") is not None)


def _method_scores(slots, ratings) -> dict:
    found = {"graph": {}, "baseline": {}}
    if not ratings:
        return found
    for slot in ("left", "right"):
        method = (slots or {}).get(slot)
        if method in found:
            found[method] = ratings.get(slot) or {}
    return found


def _score(scores: dict, key: str):
    if key not in scores or scores[key] is None:
        return None
    return scores[key]


def _association(photo, *, session_id, turn, cited, baseline_ids, segments, timeline) -> dict:
    pid = int(photo["photo_id"])
    via = photo.get("via")
    seed_ids = source_seed_ids(via, pid)
    cues = cue_fields(via)
    segment = segments.get(pid)
    seed_segments = [segments.get(seed) for seed in seed_ids]
    in_pool = _pool_flag(photo)
    return {
        "session_id": session_id,
        "turn": turn,
        "photo_id": pid,
        "seed_ids": "|".join(str(seed) for seed in seed_ids),
        "main_cue": cues["main_cue"],
        "cue_categories": cues["cue_categories"],
        "multi_cue": cues["multi_cue"],
        "max_weight": cues["max_weight"],
        "in_pool": _flag(in_pool),
        "adopted": int(pid in cited),
        "unique": int(pid not in baseline_ids),
        "cross_experience": _flag(cross_experience(segment, seed_segments)),
        "cross_window": _flag(cross_window(pid, seed_ids, timeline)),
        "segment": segment,
    }


def build_question(state, turn, *, environment, segments, timeline, question_type) -> tuple[dict, list[dict]]:
    shown = turn["answer_shown"]
    methods = shown.get("methods") or {}
    graph_panel = methods.get("graph")
    baseline_panel = methods.get("baseline")
    graph = graph_panel or {}
    baseline = baseline_panel or {}
    photos = graph.get("photos") if isinstance(graph.get("photos"), list) else []
    cited_graph = _cited(graph)
    cited_baseline = _cited(baseline)
    baseline_ids = _panel_photo_ids(baseline)
    graph_segments, graph_missing = _cited_stats(cited_graph, segments)
    baseline_segments, baseline_missing = _cited_stats(cited_baseline, segments)
    associations = [
        _association(
            photo,
            session_id=state["session_id"],
            turn=turn["turn"],
            cited=cited_graph,
            baseline_ids=baseline_ids,
            segments=segments,
            timeline=timeline,
        )
        for photo in photos
        if isinstance(photo, dict) and photo.get("expanded")
    ]
    unique_adopted = [row for row in associations if row["adopted"] and row["unique"]]
    scores = {"graph": {}, "baseline": {}}
    if turn["status"] == "submitted" and turn.get("ratings"):
        scores = _method_scores(shown.get("slots"), turn["ratings"])
    row = {
        "session_id": state["session_id"],
        "participant_id": state["participant_id"],
        "run_id": state["run_id"],
        "phase": state.get("phase"),
        "turn": turn["turn"],
        "query_id": shown.get("query_id") or "",
        "question": turn["question"],
        "status": turn["status"],
        "question_type": question_type or "",
        "graph_upa": _score(scores["graph"], "upa"),
        "graph_upc": _score(scores["graph"], "upc"),
        "baseline_upa": _score(scores["baseline"], "upa"),
        "baseline_upc": _score(scores["baseline"], "upc"),
        "graph_cited_segments": graph_segments,
        "baseline_cited_segments": baseline_segments,
        "graph_cited_no_exif": graph_missing,
        "baseline_cited_no_exif": baseline_missing,
        "cited_jaccard": jaccard(cited_graph, cited_baseline),
        "only_graph_cited": len(cited_graph - cited_baseline),
        "only_baseline_cited": len(cited_baseline - cited_graph),
        "has_unique_assoc_cited": int(bool(unique_adopted)),
        "assoc_count": len(associations),
        "pure_assoc_count": sum(row["in_pool"] == 0 for row in associations),
        "adopted_count": sum(row["adopted"] for row in associations),
        "unique_count": sum(row["unique"] for row in associations),
        "unique_adopted_count": len(unique_adopted),
        "cross_experience_unique_adopted": sum(row["cross_experience"] == 1 for row in unique_adopted),
        "cross_window_unique_adopted": sum(row["cross_window"] == 1 for row in unique_adopted),
        "opened_cues": opened_cues(shown.get("plan")),
        "graph_answer_chars": _chars(graph.get("answer")),
        "baseline_answer_chars": _chars(baseline.get("answer")),
        "graph_failed": _failed(graph_panel),
        "baseline_failed": _failed(baseline_panel),
        "window_source": timeline.source,
        "seeds": seed_photo_ids(photos, resolve_seed_count(environment)),
    }
    return row, associations


def load_codes(path: Path | None) -> dict[tuple[str, int], str]:
    if path is None:
        return {}
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))
    grouped: dict[tuple[str, int], list[dict]] = {}
    for row in rows:
        key = ((row.get("session_id") or "").strip(), int(row["turn"]))
        grouped.setdefault(key, []).append(row)
    chosen = {}
    for key, group in grouped.items():
        blank = [row for row in group if not (row.get("coder") or "").strip()]
        pick = blank[0] if blank else group[0]
        chosen[key] = (pick.get("type") or "").strip()
    return chosen


def _environment(events: list[dict]) -> dict:
    for event in events:
        if event.get("type") == "session_created":
            return event.get("environment") or {}
    return {}


def _sessions(data_root: Path, participants, include_practice: bool) -> tuple[list[tuple[dict, dict]], int]:
    wanted = set(participants or [])
    practice_skipped = 0
    selected = []
    for session_id in store.list_session_ids(data_root):
        events = store.read_events(session_id, data_root=data_root)
        state = store.fold(events)
        if wanted and state.get("participant_id") not in wanted:
            continue
        if state.get("phase") == "practice" and not include_practice:
            practice_skipped += 1
            continue
        selected.append((state, _environment(events)))
    return selected, practice_skipped


class _RunCache:
    def __init__(self, data_root: Path):
        self.data_root = data_root
        self.segments: dict[str, dict[int, str]] = {}
        self.timelines: dict[str, Timeline] = {}

    def segment_index(self, run_id: str) -> dict[int, str]:
        if run_id not in self.segments:
            self.segments[run_id] = load_segments(run_dir(run_id, data_root=self.data_root) / "graph.db")
        return self.segments[run_id]

    def timeline(self, run_id: str) -> Timeline:
        if run_id not in self.timelines:
            self.timelines[run_id] = load_timeline(run_dir(run_id, data_root=self.data_root) / "baseline.db")
        return self.timelines[run_id]


def analyze(data_root: Path, *, participants=(), include_practice: bool = False, codes_path: Path | None = None):
    codes = load_codes(codes_path)
    sessions, practice_skipped = _sessions(data_root, participants, include_practice)
    cache = _RunCache(data_root)
    questions = []
    associations = []
    for state, environment in sessions:
        segments = cache.segment_index(state["run_id"])
        timeline = cache.timeline(state["run_id"])
        for turn in state["turns"]:
            if turn.get("answer_shown") is None:
                continue
            question_type = codes.get((state["session_id"], int(turn["turn"])), "")
            row, rows = build_question(
                state,
                turn,
                environment=environment,
                segments=segments,
                timeline=timeline,
                question_type=question_type,
            )
            questions.append(row)
            associations.extend(rows)
    questions.sort(key=lambda row: (row["session_id"], row["turn"]))
    associations.sort(key=lambda row: (row["session_id"], row["turn"]))
    return questions, associations, practice_skipped


def summarize(questions: list[dict], associations: list[dict], *, practice_skipped: int = 0) -> dict:
    question_count = len(questions)
    unique_counts = [row["unique_adopted_count"] for row in questions]
    adopted_unique = [row for row in associations if row["adopted"] == 1 and row["unique"] == 1]
    same = [row for row in associations if row["cross_experience"] == 0]
    crossed = [row for row in associations if row["cross_experience"] == 1]
    opened = {
        cat: sum(cat in (row["opened_cues"] or "").split("|") for row in questions) for cat in CATEGORY_ORDER
    }
    return {
        "question_count": question_count,
        "skipped_count": sum(row["status"] == "skipped" for row in questions),
        "practice_skipped": practice_skipped,
        "assoc_questions": sum(row["assoc_count"] >= 1 for row in questions),
        "assoc_count": len(associations),
        "pure_count": sum(row["in_pool"] == 0 for row in associations),
        "pool_missing": sum(row["in_pool"] is None for row in associations),
        "filler_count": sum(row["in_pool"] == 1 for row in associations),
        "pure_adopted": sum(row["in_pool"] == 0 and row["adopted"] == 1 for row in associations),
        "filler_adopted": sum(row["in_pool"] == 1 and row["adopted"] == 1 for row in associations),
        "unique_adopted_mean": (sum(unique_counts) / question_count) if question_count else None,
        "unique_adopted_questions": sum(count >= 1 for count in unique_counts),
        "unique_adopted_total": len(adopted_unique),
        "cross_experience_unique_adopted": sum(row["cross_experience"] == 1 for row in adopted_unique),
        "cross_window_unique_adopted": sum(row["cross_window"] == 1 for row in adopted_unique),
        "cross_experience_unknown": sum(row["cross_experience"] is None for row in adopted_unique),
        "cross_window_unknown": sum(row["cross_window"] is None for row in adopted_unique),
        "main_cue": {cat: sum(row["main_cue"] == cat for row in associations) for cat in CATEGORY_ORDER},
        "main_cue_empty": sum(not row["main_cue"] for row in associations),
        "multi_count": sum(row["multi_cue"] == 1 for row in associations),
        "same_count": len(same),
        "cross_count": len(crossed),
        "multi_same": sum(row["multi_cue"] == 1 for row in same),
        "multi_cross": sum(row["multi_cue"] == 1 for row in crossed),
        "opened": opened,
    }


def _ratio(count, total) -> str:
    if not total:
        return "—"
    return f"{count}/{total} = {count / total:.3f}"


def format_summary(stats: dict) -> str:
    mean = "—" if stats["unique_adopted_mean"] is None else f"{stats['unique_adopted_mean']:.3f}"
    main = "，".join(
        f"{cat} {_ratio(stats['main_cue'][cat], stats['assoc_count'])}" for cat in CATEGORY_ORDER
    )
    opened = "，".join(f"{cat} {_ratio(stats['opened'][cat], stats['question_count'])}" for cat in CATEGORY_ORDER)
    lines = [
        f"题数：{stats['question_count']}（跳过 {stats['skipped_count']}）",
        f"排除练习 session：{stats['practice_skipped']}",
        f"联想发生率：{_ratio(stats['assoc_questions'], stats['question_count'])}",
        f"纯联想占比：{_ratio(stats['pure_count'], stats['assoc_count'])}（in_pool 缺失 {stats['pool_missing']}）",
        (
            "联想采用率："
            f"纯联想 {_ratio(stats['pure_adopted'], stats['pure_count'])}；"
            f"补位 {_ratio(stats['filler_adopted'], stats['filler_count'])}"
        ),
        (
            f"联想独有引用：每题平均 {mean}；"
            f"至少 1 张 {_ratio(stats['unique_adopted_questions'], stats['question_count'])}"
        ),
        (
            f"跨经历占比：{_ratio(stats['cross_experience_unique_adopted'], stats['unique_adopted_total'])}"
            f"（无法判定 {stats['cross_experience_unknown']}）；"
            f"跨窗占比：{_ratio(stats['cross_window_unique_adopted'], stats['unique_adopted_total'])}"
            f"（无法判定 {stats['cross_window_unknown']}）"
        ),
        f"主线索占比：{main}（无主线索 {stats['main_cue_empty']}）",
        (
            f"多线索汇聚占比：{_ratio(stats['multi_count'], stats['assoc_count'])}；"
            f"同一经历 {_ratio(stats['multi_same'], stats['same_count'])}，"
            f"跨经历 {_ratio(stats['multi_cross'], stats['cross_count'])}"
        ),
        f"线索开放题占比：{opened}",
    ]
    return "\n".join(lines) + "\n"


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({col: _cell(row.get(col)) for col in columns})
    path.write_bytes(buf.getvalue().encode("utf-8"))


def write_reports(questions: list[dict], associations: list[dict], out_dir: Path) -> tuple[Path, Path]:
    questions_path = out_dir / "rq3_questions.csv"
    associations_path = out_dir / "rq3_associations.csv"
    write_csv(questions_path, QUESTION_COLUMNS, questions)
    write_csv(associations_path, ASSOCIATION_COLUMNS, associations)
    return questions_path, associations_path
