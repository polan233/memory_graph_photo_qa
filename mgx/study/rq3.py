"""RQ3 指标。

对应 research/FRAMING.md「联想」与 research/DRAFTS.md「2026-12-03 — RQ3 细化」。
对比指标和图谱统计都从 session 日志离线计算。本模块同时只读 graph.db 与
baseline.db；AGENTS 里「两种检索互不读对方的库」只约束问答，不约束这份分析。

- 种子：图谱 photos 里 expanded 为假的前 seed_count 张，缺省 5。不写入 CSV。
- 联想记忆：expanded 为真。来源种子是 via 的 from_photo_id 与种子集合的交集。
- 线索：time_day_edge / ai_time_edge → 时间；address_edge → 地点；person_edge → 人物；
  ai_event_edge / environment_edge → 照片描述；object_edge → 物件。
  主线索是 via 里权重最高的边，并列时取先出现的一条。
- 开放线索：domain_queries 的键，加上非空的 time_range、people，经 _DOMAIN_EDGES 归类。
- 跨经历：有来源种子与它同段则是同一经历；否则缺时段则为空；全部都不同段才是跨经历。
- 跨窗：与每个来源种子都不在 baseline 时间序的同一个 iter_windows 窗口里。
  照片或来源种子不在 photo_info 里则为空。
- 纯联想：in_pool 为假。被采用：在图谱 cited_photo_ids。独有：不在滑窗栏 photos。
  滑窗失败时独有留空；任一侧失败时引用比较留空。占比的分母只含能判定的条目。
- 联想独有引用：被采用且独有。题型只允许 direct、aggregation、knowledge、other。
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
QUESTION_TYPES = frozenset({"direct", "aggregation", "knowledge", "other"})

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
    def __init__(self, pairs: set[tuple[int, int]] | None, source: str, ids: set[int] | None = None):
        self.pairs = pairs
        self.source = source
        self.ids = ids

    @property
    def available(self) -> bool:
        return self.ids is not None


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


def source_seed_ids(via, photo_id: int, seeds: set[int]) -> tuple[list[int], int]:
    """来源种子是 via 与种子集合的交集。返回 (id 列表, 指向非种子的 via 条数)。"""
    seen = []
    outside = 0
    for item in _via_items(via):
        raw = item.get("from_photo_id")
        if raw is None:
            continue
        pid = int(raw)
        if pid == photo_id or pid not in seeds:
            outside += 1
            continue
        if pid in seen:
            continue
        seen.append(pid)
    return seen, outside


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
    if not seed_ids or timeline.ids is None:
        return None
    if photo_id not in timeline.ids or any(seed not in timeline.ids for seed in seed_ids):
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
    known = {int(item["memory_id"]) for item in ordered}
    pairs: set[tuple[int, int]] = set()
    for _, window in iter_windows(ordered, size, step):
        ids = [int(item["memory_id"]) for item in window]
        for i, left in enumerate(ids):
            for right in ids[i + 1:]:
                pairs.add((min(left, right), max(left, right)))
    return Timeline(pairs, source, known)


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


def _association(photo, *, session_id, turn, cited, baseline_ids, segments, timeline, seeds) -> dict:
    pid = int(photo["photo_id"])
    via = photo.get("via")
    seed_ids, outside = source_seed_ids(via, pid, seeds)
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
        "outside_seeds": outside,
    }


def build_question(state, turn, *, environment, segments, timeline, question_type) -> tuple[dict, list[dict]]:
    shown = turn["answer_shown"]
    methods = shown.get("methods") or {}
    graph_panel = methods.get("graph")
    baseline_panel = methods.get("baseline")
    graph = graph_panel or {}
    baseline = baseline_panel or {}
    photos = graph.get("photos") if isinstance(graph.get("photos"), list) else []
    seeds = seed_photo_ids(photos, resolve_seed_count(environment))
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
            seeds=set(seeds),
        )
        for photo in photos
        if isinstance(photo, dict) and photo.get("expanded")
    ]
    graph_failed = _failed(graph_panel) == 1
    baseline_failed = _failed(baseline_panel) == 1
    unique_adopted = [row for row in associations if row["adopted"] == 1 and row["unique"] == 1]
    adopted_count = sum(row["adopted"] for row in associations)
    unique_count = sum(row["unique"] for row in associations)
    unique_adopted_count = len(unique_adopted)
    has_unique = int(bool(unique_adopted))
    cross_exp_n = sum(row["cross_experience"] == 1 for row in unique_adopted)
    cross_win_n = sum(row["cross_window"] == 1 for row in unique_adopted)
    jac = jaccard(cited_graph, cited_baseline)
    only_graph = len(cited_graph - cited_baseline)
    only_baseline = len(cited_baseline - cited_graph)
    if graph_failed:
        for assoc in associations:
            assoc["adopted"] = None
        graph_segments = graph_missing = None
        adopted_count = unique_adopted_count = has_unique = None
        cross_exp_n = cross_win_n = None
        jac = only_graph = only_baseline = None
    if baseline_failed:
        for assoc in associations:
            assoc["unique"] = None
        baseline_segments = baseline_missing = None
        unique_count = unique_adopted_count = has_unique = None
        cross_exp_n = cross_win_n = None
        jac = only_graph = only_baseline = None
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
        "cited_jaccard": jac,
        "only_graph_cited": only_graph,
        "only_baseline_cited": only_baseline,
        "has_unique_assoc_cited": has_unique,
        "assoc_count": len(associations),
        "pure_assoc_count": sum(row["in_pool"] == 0 for row in associations),
        "adopted_count": adopted_count,
        "unique_count": unique_count,
        "unique_adopted_count": unique_adopted_count,
        "cross_experience_unique_adopted": cross_exp_n,
        "cross_window_unique_adopted": cross_win_n,
        "opened_cues": opened_cues(shown.get("plan")),
        "graph_answer_chars": _chars(graph.get("answer")),
        "baseline_answer_chars": _chars(baseline.get("answer")),
        "graph_failed": int(graph_failed),
        "baseline_failed": int(baseline_failed),
        "window_source": timeline.source,
        "seeds": seeds,
    }
    return row, associations


class _MarkedLines:
    """DictReader 每读一行，line_no 停在该行。单行记录时就是这一行的行号。"""

    def __init__(self, text: str):
        self._lines = text.splitlines(keepends=True)
        self.index = 0
        self.line_no = 0

    def __iter__(self):
        return self

    def __next__(self):
        if self.index >= len(self._lines):
            raise StopIteration
        self.line_no = self.index + 1
        line = self._lines[self.index]
        self.index += 1
        return line


def _code_type(row: dict) -> str:
    return (row.get("type") or "").strip()


def load_codes(path: Path | None) -> dict[tuple[str, int], str]:
    if path is None:
        return {}
    marked = _MarkedLines(path.read_text(encoding="utf-8-sig"))
    reader = csv.DictReader(marked)
    grouped: dict[tuple[str, int], list[tuple[int, dict]]] = {}
    for row in reader:
        type_ = _code_type(row)
        if type_ and type_ not in QUESTION_TYPES:
            allowed = "、".join(("direct", "aggregation", "knowledge", "other"))
            raise ValueError(f"题型编码第 {marked.line_no} 行的 type 非法：{type_}（只允许 {allowed}）")
        key = ((row.get("session_id") or "").strip(), int(row["turn"]))
        grouped.setdefault(key, []).append((marked.line_no, row))
    chosen = {}
    for key, group in grouped.items():
        blank = [row for _, row in group if not (row.get("coder") or "").strip()]
        pick = blank[0] if blank else group[0][1]
        chosen[key] = _code_type(pick)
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


def _pool(questions: list[dict], associations: list[dict]) -> dict:
    pure = [row for row in associations if row["in_pool"] == 0]
    filler = [row for row in associations if row["in_pool"] == 1]
    pure_known = [row for row in pure if row["adopted"] is not None]
    filler_known = [row for row in filler if row["adopted"] is not None]
    unique_values = [row["unique_adopted_count"] for row in questions if row["unique_adopted_count"] is not None]
    adopted_unique = [row for row in associations if row["adopted"] == 1 and row["unique"] == 1]
    exp_known = [row for row in adopted_unique if row["cross_experience"] is not None]
    win_known = [row for row in adopted_unique if row["cross_window"] is not None]
    same = [row for row in associations if row["cross_experience"] == 0]
    crossed = [row for row in associations if row["cross_experience"] == 1]
    return {
        "question_count": len(questions),
        "assoc_questions": sum(row["assoc_count"] >= 1 for row in questions),
        "assoc_count": len(associations),
        "pure_count": len(pure),
        "pool_missing": sum(row["in_pool"] is None for row in associations),
        "filler_count": len(filler),
        "pure_adopted": sum(row["adopted"] == 1 for row in pure_known),
        "pure_adopt_known": len(pure_known),
        "pure_adopt_unknown": sum(row["adopted"] is None for row in pure),
        "filler_adopted": sum(row["adopted"] == 1 for row in filler_known),
        "filler_adopt_known": len(filler_known),
        "filler_adopt_unknown": sum(row["adopted"] is None for row in filler),
        "unique_values": unique_values,
        "unique_unknown_questions": sum(row["unique_adopted_count"] is None for row in questions),
        "unique_adopted_total": len(adopted_unique),
        "cross_experience_unique_adopted": sum(row["cross_experience"] == 1 for row in exp_known),
        "cross_experience_known": len(exp_known),
        "cross_experience_unknown": sum(row["cross_experience"] is None for row in adopted_unique),
        "cross_window_unique_adopted": sum(row["cross_window"] == 1 for row in win_known),
        "cross_window_known": len(win_known),
        "cross_window_unknown": sum(row["cross_window"] is None for row in adopted_unique),
        "main_cue": {cat: sum(row["main_cue"] == cat for row in associations) for cat in CATEGORY_ORDER},
        "main_cue_empty": sum(not row["main_cue"] for row in associations),
        "multi_count": sum(row["multi_cue"] == 1 for row in associations),
        "same_count": len(same),
        "cross_count": len(crossed),
        "experience_unknown": sum(row["cross_experience"] is None for row in associations),
        "multi_same": sum(row["multi_cue"] == 1 for row in same),
        "multi_cross": sum(row["multi_cue"] == 1 for row in crossed),
        "opened": {
            cat: sum(cat in (row["opened_cues"] or "").split("|") for row in questions) for cat in CATEGORY_ORDER
        },
        "via_outside_seed": sum(row.get("outside_seeds") or 0 for row in associations),
    }


def _rate(num, den) -> float | None:
    if not den:
        return None
    return num / den


def _person_rates(pool: dict) -> dict[str, float | None]:
    unique_values = pool["unique_values"]
    return {
        "assoc_rate": _rate(pool["assoc_questions"], pool["question_count"]),
        "pure_rate": _rate(pool["pure_count"], pool["pure_count"] + pool["filler_count"]),
        "pure_adopt_rate": _rate(pool["pure_adopted"], pool["pure_adopt_known"]),
        "filler_adopt_rate": _rate(pool["filler_adopted"], pool["filler_adopt_known"]),
        "unique_mean": (sum(unique_values) / len(unique_values)) if unique_values else None,
        "unique_question_rate": _rate(sum(value >= 1 for value in unique_values), len(unique_values)),
        "cross_experience_rate": _rate(pool["cross_experience_unique_adopted"], pool["cross_experience_known"]),
        "cross_window_rate": _rate(pool["cross_window_unique_adopted"], pool["cross_window_known"]),
        "multi_rate": _rate(pool["multi_count"], pool["assoc_count"]),
        "multi_same_rate": _rate(pool["multi_same"], pool["same_count"]),
        "multi_cross_rate": _rate(pool["multi_cross"], pool["cross_count"]),
        **{f"main:{cat}": _rate(pool["main_cue"][cat], pool["assoc_count"]) for cat in CATEGORY_ORDER},
        **{f"opened:{cat}": _rate(pool["opened"][cat], pool["question_count"]) for cat in CATEGORY_ORDER},
    }


def _across(values: list[float | None]) -> dict:
    known = [value for value in values if value is not None]
    if not known:
        return {"mean": None, "min": None, "max": None, "n": 0}
    return {"mean": sum(known) / len(known), "min": min(known), "max": max(known), "n": len(known)}


def _by_participant(questions: list[dict], associations: list[dict]) -> list[tuple[str, dict]]:
    buckets: dict = {}
    for row in questions:
        bucket = buckets.setdefault(row["participant_id"], {"questions": [], "keys": set()})
        bucket["questions"].append(row)
        bucket["keys"].add((row["session_id"], row["turn"]))
    people = []
    for participant_id, bucket in buckets.items():
        rows = [row for row in associations if (row["session_id"], row["turn"]) in bucket["keys"]]
        people.append((participant_id, _pool(bucket["questions"], rows)))
    return people


def summarize(questions: list[dict], associations: list[dict], *, practice_skipped: int = 0) -> dict:
    pool = _pool(questions, associations)
    people = _by_participant(questions, associations)
    rate_names = list(_person_rates(pool))
    person_rates = [_person_rates(one) for _, one in people]
    unique_values = pool["unique_values"]
    return {
        "question_count": pool["question_count"],
        "skipped_count": sum(row["status"] == "skipped" for row in questions),
        "practice_skipped": practice_skipped,
        "assoc_questions": pool["assoc_questions"],
        "assoc_count": pool["assoc_count"],
        "pure_count": pool["pure_count"],
        "pool_missing": pool["pool_missing"],
        "classifiable_pool": pool["pure_count"] + pool["filler_count"],
        "filler_count": pool["filler_count"],
        "pure_adopted": pool["pure_adopted"],
        "pure_adopt_known": pool["pure_adopt_known"],
        "pure_adopt_unknown": pool["pure_adopt_unknown"],
        "filler_adopted": pool["filler_adopted"],
        "filler_adopt_known": pool["filler_adopt_known"],
        "filler_adopt_unknown": pool["filler_adopt_unknown"],
        "unique_adopted_mean": (sum(unique_values) / len(unique_values)) if unique_values else None,
        "unique_known_questions": len(unique_values),
        "unique_unknown_questions": pool["unique_unknown_questions"],
        "unique_adopted_questions": sum(value >= 1 for value in unique_values),
        "unique_adopted_total": pool["unique_adopted_total"],
        "cross_experience_unique_adopted": pool["cross_experience_unique_adopted"],
        "cross_experience_known": pool["cross_experience_known"],
        "cross_experience_unknown": pool["cross_experience_unknown"],
        "cross_window_unique_adopted": pool["cross_window_unique_adopted"],
        "cross_window_known": pool["cross_window_known"],
        "cross_window_unknown": pool["cross_window_unknown"],
        "main_cue": pool["main_cue"],
        "main_cue_empty": pool["main_cue_empty"],
        "multi_count": pool["multi_count"],
        "same_count": pool["same_count"],
        "cross_count": pool["cross_count"],
        "experience_unknown": pool["experience_unknown"],
        "multi_same": pool["multi_same"],
        "multi_cross": pool["multi_cross"],
        "opened": pool["opened"],
        "via_outside_seed": pool["via_outside_seed"],
        "participant_count": len(people),
        "participants": {name: _across([rates[name] for rates in person_rates]) for name in rate_names},
    }


def _ratio(count, total) -> str:
    if not total:
        return "—"
    return f"{count}/{total} = {count / total:.3f}"


def _span(stat: dict) -> str:
    if not stat["n"]:
        return "—（—，0 人）"
    return f"{stat['mean']:.3f}（{stat['min']:.3f}–{stat['max']:.3f}，{stat['n']} 人）"


def format_summary(stats: dict) -> str:
    mean = "—" if stats["unique_adopted_mean"] is None else f"{stats['unique_adopted_mean']:.3f}"
    main = "，".join(
        f"{cat} {_ratio(stats['main_cue'][cat], stats['assoc_count'])}" for cat in CATEGORY_ORDER
    )
    opened = "，".join(f"{cat} {_ratio(stats['opened'][cat], stats['question_count'])}" for cat in CATEGORY_ORDER)
    people = stats["participants"]
    person_lines = [
        f"联想发生率：{_span(people['assoc_rate'])}",
        f"纯联想占比：{_span(people['pure_rate'])}",
        f"纯联想采用率：{_span(people['pure_adopt_rate'])}",
        f"补位采用率：{_span(people['filler_adopt_rate'])}",
        f"联想独有引用每题平均：{_span(people['unique_mean'])}",
        f"至少 1 张联想独有引用：{_span(people['unique_question_rate'])}",
        f"跨经历占比：{_span(people['cross_experience_rate'])}",
        f"跨窗占比：{_span(people['cross_window_rate'])}",
        f"多线索汇聚占比：{_span(people['multi_rate'])}",
        f"多线索同一经历：{_span(people['multi_same_rate'])}",
        f"多线索跨经历：{_span(people['multi_cross_rate'])}",
        "主线索占比：" + "，".join(f"{cat} {_span(people[f'main:{cat}'])}" for cat in CATEGORY_ORDER),
        "线索开放题占比：" + "，".join(f"{cat} {_span(people[f'opened:{cat}'])}" for cat in CATEGORY_ORDER),
    ]
    lines = [
        f"题数：{stats['question_count']}（跳过 {stats['skipped_count']}）",
        f"排除练习 session：{stats['practice_skipped']}",
        f"联想发生率：{_ratio(stats['assoc_questions'], stats['question_count'])}（无法判定 0）",
        f"纯联想占比：{_ratio(stats['pure_count'], stats['classifiable_pool'])}（无法判定 {stats['pool_missing']}）",
        (
            "联想采用率："
            f"纯联想 {_ratio(stats['pure_adopted'], stats['pure_adopt_known'])}（无法判定 {stats['pure_adopt_unknown']}）；"
            f"补位 {_ratio(stats['filler_adopted'], stats['filler_adopt_known'])}（无法判定 {stats['filler_adopt_unknown']}）"
        ),
        (
            f"联想独有引用：每题平均 {mean}（无法判定 {stats['unique_unknown_questions']}）；"
            f"至少 1 张 {_ratio(stats['unique_adopted_questions'], stats['unique_known_questions'])}"
            f"（无法判定 {stats['unique_unknown_questions']}）"
        ),
        (
            f"跨经历占比：{_ratio(stats['cross_experience_unique_adopted'], stats['cross_experience_known'])}"
            f"（无法判定 {stats['cross_experience_unknown']}）；"
            f"跨窗占比：{_ratio(stats['cross_window_unique_adopted'], stats['cross_window_known'])}"
            f"（无法判定 {stats['cross_window_unknown']}）"
        ),
        f"主线索占比：{main}（无主线索 {stats['main_cue_empty']}）",
        (
            f"多线索汇聚占比：{_ratio(stats['multi_count'], stats['assoc_count'])}；"
            f"同一经历 {_ratio(stats['multi_same'], stats['same_count'])}，"
            f"跨经历 {_ratio(stats['multi_cross'], stats['cross_count'])}"
            f"（经历无法判定 {stats['experience_unknown']}）"
        ),
        f"线索开放题占比：{opened}",
        f"via 指向非种子：{stats['via_outside_seed']}",
        f"参与者数：{stats['participant_count']}",
        "参与者间均值与范围：",
        *person_lines,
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
