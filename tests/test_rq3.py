"""RQ3 offline metrics: seeds, association layers, comparison, codes, summary."""

import csv
import io
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from mgx.study import rq3

ROOT = Path(__file__).resolve().parents[1]
SEG_A = "2024-01-01 上海"
SEG_B = "2024-01-10 上海"


def _ev(seq, type_, **kw):
    return {"seq": seq, "ts": f"T{seq}", "type": type_, **kw}


def _via(edge, seed, weight):
    return {"edge": edge, "from_photo_id": seed, "weight": weight}


def _photo(pid, expanded=False, via=None, in_pool=None, include_pool=False):
    row = {"photo_id": pid, "expanded": expanded, "via": via or []}
    if include_pool:
        row["in_pool"] = in_pool
    return row


def _plan(fields=None, time_range=None, people=None):
    base = {"event": "", "environment": "", "objects": [], "fuzzy_time": "", "location": "", "text": ""}
    if fields:
        base.update(fields)
    return {
        "main_query": "在干什么",
        "paraphrases": [],
        "fields": base,
        "time_range": time_range,
        "people": people or [],
    }


def _panel(photos, cited, answer, error=None):
    return {"photos": photos, "cited_photo_ids": cited, "answer": answer, "error": error}


def _write_jsonl(data_root, session_id, events):
    directory = data_root / "study_sessions"
    directory.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events)
    (directory / f"{session_id}.jsonl").write_text(text, encoding="utf-8")


def _write_graph(path, photos):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE nodes (id INTEGER PRIMARY KEY, photo_id INTEGER, type TEXT, payload_json TEXT)")
    for index, (pid, ts) in enumerate(photos, start=1):
        payload = {"time": {"absolute": ts}, "location": {"admin": {"city": "上海"}}}
        conn.execute(
            "INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', ?)",
            (index, pid, json.dumps(payload, ensure_ascii=False)),
        )
    conn.commit()
    conn.close()


def _write_baseline(path, rows, meta=None, empty_meta=False, bad_step=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE photo_info (
            photo_id INTEGER PRIMARY KEY,
            exif_time TEXT,
            address_full TEXT,
            objects TEXT,
            environment TEXT,
            activity TEXT,
            caption TEXT,
            text_blocks TEXT,
            all_text TEXT,
            fuzzy_time TEXT,
            fuzzy_location TEXT
        )
        """
    )
    for pid, ts in rows:
        conn.execute(
            "INSERT INTO photo_info (photo_id, exif_time, address_full, objects, text_blocks) VALUES (?, ?, '', '[]', '[]')",
            (pid, ts),
        )
    if meta is not None or empty_meta or bad_step:
        conn.execute("CREATE TABLE baseline_meta (id INTEGER PRIMARY KEY, window_size INTEGER, step INTEGER)")
        if bad_step:
            conn.execute("INSERT INTO baseline_meta (id, window_size, step) VALUES (1, 7, 0)")
        elif meta is not None:
            conn.execute("INSERT INTO baseline_meta (id, window_size, step) VALUES (1, ?, ?)", meta)
    conn.commit()
    conn.close()


def _tables(path):
    conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
    finally:
        conn.close()
    return [row[0] for row in rows]


def _day(index):
    return f"2024-03-{index:02d}T00:00:00"


def _read_csv(path):
    text = path.read_text(encoding="utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def _pack(data_root, session_id, participant, run_id, phase, turns, environment=None, include_environment=True):
    created = _ev(
        1, "session_created", session_id=session_id, participant_id=participant,
        run_id=run_id, seed=1, note="", phase=phase,
    )
    if include_environment:
        created["environment"] = {} if environment is None else environment
    events = [created]
    seq = 2
    for turn in turns:
        events.append(_ev(seq, "question_submitted", turn=turn["turn"], question=turn["question"]))
        seq += 1
        if "shown" in turn:
            events.append(_ev(seq, "answer_shown", **turn["shown"]))
            seq += 1
        kind = turn.get("kind")
        if kind == "submitted":
            events.append(_ev(seq, "turn_submitted", turn=turn["turn"], rate_ms=10, ratings=turn["ratings"]))
            seq += 1
        elif kind == "skipped":
            events.append(_ev(seq, "turn_skipped", turn=turn["turn"], reason="nope", note=""))
            seq += 1
        elif kind == "failed":
            events.append(_ev(seq, "ask_failed", turn=turn["turn"], error="x"))
            seq += 1
    _write_jsonl(data_root, session_id, events)


def test_seed_photo_ids_skip_expanded_and_honor_count():
    photos = [
        {"photo_id": 1, "expanded": False},
        {"photo_id": 9, "expanded": True},
        {"photo_id": 2},
        {"photo_id": 3, "expanded": False},
        {"photo_id": 4, "expanded": False},
        {"photo_id": 5, "expanded": False},
        {"photo_id": 6, "expanded": False},
        {"photo_id": 7, "expanded": False},
    ]
    assert rq3.seed_photo_ids(photos, 5) == [1, 2, 3, 4, 5]
    assert rq3.seed_photo_ids(photos, 2) == [1, 2]
    assert rq3.seed_photo_ids(photos[:3], 5) == [1, 2]
    assert rq3.seed_photo_ids(photos, 0) == []
    assert rq3.resolve_seed_count(None) == 5
    assert rq3.resolve_seed_count({}) == 5
    assert rq3.resolve_seed_count({"retrieval": {}}) == 5
    assert rq3.resolve_seed_count({"retrieval": {"seed_count": 2}}) == 2
    assert rq3.resolve_seed_count({"retrieval": {"seed_count": 0}}) == 0
    assert rq3.resolve_seed_count({"retrieval": {"seed_count": True}}) == 5
    assert rq3.resolve_seed_count({"retrieval": {"seed_count": -3}}) == 5


def test_cross_experience_same_different_and_missing_exif():
    assert rq3.cross_experience("A", ["A"]) is False
    assert rq3.cross_experience("A", ["B"]) is True
    assert rq3.cross_experience(None, ["A"]) is None
    assert rq3.cross_experience("B", [None]) is None
    assert rq3.cross_experience("A", ["A", None]) is False
    assert rq3.cross_experience("A", ["B", None]) is None
    assert rq3.cross_experience("B", []) is None
    ids, outside = rq3.source_seed_ids(
        [
            _via("person_edge", 5, 1),
            _via("person_edge", 5, 0.9),
            _via("address_edge", 2, 0.8),
            _via("object_edge", 7, 0.7),
        ],
        5,
        {2, 5},
    )
    assert ids == [2] and outside == 3


def test_cross_window_uses_sorted_baseline_and_meta(tmp_path):
    ordered = [(pid, _day(pid)) for pid in range(1, 11)]
    default_db = tmp_path / "default.db"
    _write_baseline(default_db, ordered)
    timeline = rq3.load_timeline(default_db)
    assert timeline.source == "default"
    assert rq3.cross_window(1, [2], timeline) is False
    assert rq3.cross_window(1, [7], timeline) is False
    assert rq3.cross_window(1, [8], timeline) is True
    assert rq3.cross_window(7, [8], timeline) is False
    assert rq3.cross_window(1, [2, 8], timeline) is False
    assert rq3.cross_window(1, [8, 9], timeline) is True
    assert rq3.cross_window(99, [1], timeline) is None
    assert rq3.cross_window(1, [99], timeline) is None
    assert rq3.cross_window(1, [2, 99], timeline) is None
    assert rq3.cross_window(1, [], timeline) is None
    assert _tables(default_db) == ["photo_info"]

    meta_db = tmp_path / "meta.db"
    _write_baseline(meta_db, ordered[:4], meta=(3, 1))
    meta = rq3.load_timeline(meta_db)
    assert meta.source == "meta"
    assert rq3.cross_window(1, [4], meta) is True
    plain = tmp_path / "plain.db"
    _write_baseline(plain, ordered[:4])
    assert rq3.load_timeline(plain).source == "default"
    assert rq3.cross_window(1, [4], rq3.load_timeline(plain)) is False

    empty_meta = tmp_path / "empty-meta.db"
    _write_baseline(empty_meta, ordered[:4], empty_meta=True)
    assert rq3.load_timeline(empty_meta).source == "default"
    bad = tmp_path / "bad-meta.db"
    _write_baseline(bad, ordered[:4], bad_step=True)
    assert rq3.load_timeline(bad).source == "default"

    missing = tmp_path / "missing.db"
    assert rq3.load_timeline(missing).available is False
    assert rq3.cross_window(1, [2], rq3.load_timeline(missing)) is None
    assert not missing.exists()
    bare = tmp_path / "bare.db"
    sqlite3.connect(bare).close()
    assert rq3.load_timeline(bare).available is False


def test_cross_window_follows_exif_order_not_photo_id(tmp_path):
    path = tmp_path / "shuffled.db"
    _write_baseline(
        path,
        [(1, "2024-01-01T00:00:00"), (2, "2024-04-10T00:00:00"), (3, "2024-01-02T00:00:00")],
        meta=(2, 2),
    )
    timeline = rq3.load_timeline(path)
    assert timeline.source == "meta"
    assert rq3.cross_window(1, [3], timeline) is False
    assert rq3.cross_window(1, [2], timeline) is True


def test_cue_and_opened_categories():
    higher_later = rq3.cue_fields([_via("object_edge", 1, 0.8), _via("person_edge", 2, 0.95)])
    assert higher_later["main_cue"] == "人物"
    assert higher_later["max_weight"] == 0.95
    tie = rq3.cue_fields([_via("object_edge", 1, 0.8), _via("person_edge", 2, 0.8)])
    assert tie["main_cue"] == "物件"
    assert tie["multi_cue"] == 1
    assert tie["cue_categories"] == "人物|物件"
    same = rq3.cue_fields([_via("ai_event_edge", 1, 0.9), _via("environment_edge", 1, 0.85)])
    assert same["cue_categories"] == "照片描述" and same["multi_cue"] == 0
    unknown = rq3.cue_fields([_via("weird_edge", 1, 0.99), _via("person_edge", 1, 0.5)])
    assert unknown["main_cue"] == "" and unknown["max_weight"] == 0.99
    assert unknown["cue_categories"] == "人物" and unknown["multi_cue"] == 0

    assert rq3.opened_cues(None) == ""
    assert rq3.opened_cues({}) == ""
    assert rq3.opened_cues(_plan()) == "照片描述"
    wide = _plan(
        fields={"location": "京都", "objects": ["相机"], "fuzzy_time": "春天", "text": "门票", "environment": "海边"},
        time_range={"start": "2024-01-01", "end": "2024-01-02"},
        people=["妈妈"],
    )
    no_text = _plan(
        fields={"location": "京都", "objects": ["相机"], "fuzzy_time": "春天", "environment": "海边"},
        time_range={"start": "2024-01-01", "end": "2024-01-02"},
        people=["妈妈"],
    )
    assert rq3.opened_cues(wide) == "时间|地点|人物|照片描述|物件"
    assert rq3.opened_cues(no_text) == rq3.opened_cues(wide)
    assert rq3.opened_cues(wide).split("|").count("照片描述") == 1
    assert "人物" not in rq3.opened_cues(_plan(fields={"location": "京都"}))


def test_jaccard_empty_and_partial():
    assert rq3.jaccard(set(), set()) is None
    assert rq3.jaccard({1, 2, 3}, {2, 3, 4}) == 0.5
    assert rq3.jaccard(set(), {1}) == 0.0


def test_codes_prefer_blank_coder_else_first_row(tmp_path):
    path = tmp_path / "codes.csv"
    path.write_text(
        "\ufeffsession_id,turn,type,coder\n"
        "s,1,direct,ann\n"
        "s,1, aggregation ,\n"
        "s,1,knowledge,\n"
        "s,2,direct,ann\n"
        "s,2,aggregation,bob\n"
        "s,3,direct,ann\n"
        "s,3,other,   \n",
        encoding="utf-8",
    )
    codes = rq3.load_codes(path)
    assert codes[("s", 1)] == "aggregation"
    assert codes[("s", 2)] == "direct"
    assert codes[("s", 3)] == "other"
    bare = tmp_path / "bare.csv"
    bare.write_text("session_id,turn,type\ns,4,direct\ns,4,aggregation\n", encoding="utf-8")
    assert rq3.load_codes(bare)[("s", 4)] == "direct"
    bad = tmp_path / "bad.csv"
    bad.write_text("session_id,turn,type\ns,1,direct\ns,2,lookup\n", encoding="utf-8")
    with pytest.raises(ValueError, match="第 3 行"):
        rq3.load_codes(bad)


def _summary_case(tmp_path):
    data_root = tmp_path / "data"
    run = data_root / "runs" / "run1"
    _write_graph(run / "graph.db", [
        (1, "2024-01-01T10:00:00"),
        (2, "2024-01-01T11:00:00"),
        (8, "2024-01-01T12:00:00"),
        (10, "2024-01-01T13:00:00"),
        (3, "2024-01-10T10:00:00"),
        (9, "2024-01-10T11:00:00"),
        (4, ""),
    ])
    _write_baseline(run / "baseline.db", [(pid, _day(pid)) for pid in range(1, 11)])
    sid = "P01-20261203-100000"
    wide = _plan(
        fields={"location": "京都", "objects": ["相机"], "fuzzy_time": "春天", "text": "门票"},
        time_range={"start": "2024-01-01", "end": "2024-01-31"},
        people=["妈妈"],
    )
    turn1_photos = [
        _photo(1),
        _photo(9, True, [_via("address_edge", 1, 0.95), _via("person_edge", 1, 0.90)], False, True),
        _photo(2),
        _photo(3),
        _photo(5),
        _photo(6),
        _photo(7),
        _photo(8, True, [_via("person_edge", 2, 0.91)], True, True),
        _photo(4, True, [_via("person_edge", 1, 0.88)]),
        _photo(10, True, [_via("object_edge", 1, 0.99), _via("time_day_edge", 4, 0.99)], False, True),
    ]
    turn2_photos = [
        _photo(1),
        _photo(3, True, [_via("person_edge", 1, 0.8)], False, True),
    ]
    _pack(
        data_root, sid, "P01", "run1", "free",
        [
            {
                "turn": 1,
                "question": "上次旅行, 京都",
                "kind": "submitted",
                "ratings": {
                    "left": {"upa": 2, "upc": 3},
                    "right": {"upa": 5, "upc": 4},
                    "preference": "right",
                    "comment": "",
                },
                "shown": {
                    "turn": 1,
                    "query_id": "q1",
                    "slots": {"left": "baseline", "right": "graph"},
                    "plan": wide,
                    "methods": {
                        "graph": _panel(turn1_photos, [9, 1, 10], "甲" * 150),
                        "baseline": _panel(
                            [_photo(1), _photo(2), _photo(8), _photo(4)],
                            [1, 2, 8, 4],
                            "滑窗回答",
                        ),
                    },
                },
            },
            {
                "turn": 2,
                "question": "跳过的题",
                "kind": "skipped",
                "shown": {
                    "turn": 2,
                    "query_id": "q2",
                    "slots": {"left": "graph", "right": "baseline"},
                    "plan": _plan(),
                    "methods": {
                        "graph": _panel(turn2_photos, [], ""),
                        "baseline": _panel([_photo(3)], [], "失败", "boom"),
                    },
                },
            },
            {"turn": 3, "question": "失败", "kind": "failed"},
        ],
        environment={"retrieval": {"seed_count": 5}},
    )
    _pack(
        data_root, "P01-20261203-090000", "P01", "run1", "practice",
        [{
            "turn": 1,
            "question": "练习",
            "kind": "submitted",
            "ratings": {"left": {"upa": 1, "upc": 1}, "right": {"upa": 1, "upc": 1}, "preference": "tie", "comment": ""},
            "shown": {
                "turn": 1,
                "query_id": "qp",
                "slots": {"left": "graph", "right": "baseline"},
                "plan": _plan(),
                "methods": {
                    "graph": _panel([_photo(9, True, [_via("person_edge", 1, 0.9)], False, True)], [9], "练"),
                    "baseline": _panel([], [], "练"),
                },
            },
        }],
    )
    codes = tmp_path / "codes.csv"
    codes.write_text(
        "\ufeffsession_id,turn,type,coder\n"
        f"{sid},1,direct,ann\n"
        f"{sid},1,aggregation,\n"
        f"{sid},1,knowledge,\n"
        f"{sid},2,other,bob\n",
        encoding="utf-8",
    )
    return data_root, codes, sid


def test_summary_case_metrics_codes_and_csv(tmp_path):
    data_root, codes, sid = _summary_case(tmp_path)
    questions, associations, practice_skipped = rq3.analyze(data_root, codes_path=codes)
    assert practice_skipped == 1
    assert [row["turn"] for row in questions] == [1, 2]
    assert all(row["session_id"] == sid for row in questions)
    first, second = questions
    assert first["seeds"] == [1, 2, 3, 5, 6]
    assert 7 not in first["seeds"] and 9 not in first["seeds"]
    assert first["question_type"] == "aggregation"
    assert first["status"] == "submitted"
    assert (first["graph_upa"], first["graph_upc"], first["baseline_upa"], first["baseline_upc"]) == (5, 4, 2, 3)
    assert first["graph_cited_segments"] == 2 and first["graph_cited_no_exif"] == 0
    assert first["baseline_cited_segments"] == 1 and first["baseline_cited_no_exif"] == 1
    assert first["cited_jaccard"] == 0.1667
    assert first["only_graph_cited"] == 2 and first["only_baseline_cited"] == 3
    assert first["has_unique_assoc_cited"] == 1
    assert first["assoc_count"] == 4 and first["pure_assoc_count"] == 2
    assert first["adopted_count"] == 2 and first["unique_count"] == 2 and first["unique_adopted_count"] == 2
    assert first["cross_experience_unique_adopted"] == 1
    assert first["cross_window_unique_adopted"] == 2
    assert first["opened_cues"] == "时间|地点|人物|照片描述|物件"
    assert first["graph_answer_chars"] == 150 and first["baseline_answer_chars"] == 4
    assert first["graph_failed"] == 0 and first["baseline_failed"] == 0
    assert first["window_source"] == "default"
    assert [row["photo_id"] for row in associations if row["turn"] == 1] == [9, 8, 4, 10]
    by_id = {row["photo_id"]: row for row in associations if row["turn"] == 1}
    assert by_id[9]["in_pool"] == 0 and by_id[9]["adopted"] == 1 and by_id[9]["unique"] == 1
    assert by_id[9]["main_cue"] == "地点" and by_id[9]["cue_categories"] == "地点|人物" and by_id[9]["multi_cue"] == 1
    assert by_id[9]["cross_experience"] == 1 and by_id[9]["cross_window"] == 1
    assert by_id[9]["segment"] == SEG_B and by_id[9]["seed_ids"] == "1"
    assert by_id[8]["in_pool"] == 1 and by_id[8]["adopted"] == 0 and by_id[8]["unique"] == 0
    assert by_id[8]["cross_experience"] == 0 and by_id[8]["segment"] == SEG_A
    assert by_id[4]["in_pool"] is None and by_id[4]["segment"] is None and by_id[4]["cross_experience"] is None
    assert by_id[4]["unique"] == 0
    assert by_id[10]["seed_ids"] == "1" and by_id[10]["outside_seeds"] == 1 and by_id[10]["main_cue"] == "物件"
    assert by_id[10]["cross_experience"] == 0 and by_id[10]["adopted"] == 1 and by_id[10]["unique"] == 1
    assert by_id[10]["segment"] == SEG_A
    assert second["status"] == "skipped"
    assert second["question_type"] == "other"
    assert second["graph_upa"] is None and second["baseline_upc"] is None
    assert second["cited_jaccard"] is None and second["only_graph_cited"] is None
    assert second["baseline_cited_segments"] is None and second["baseline_cited_no_exif"] is None
    assert second["unique_count"] is None and second["unique_adopted_count"] is None
    assert second["has_unique_assoc_cited"] is None
    assert second["graph_cited_segments"] == 0
    assert second["graph_failed"] == 0 and second["baseline_failed"] == 1
    assert second["seeds"] == [1]
    skipped_assoc = next(row for row in associations if row["turn"] == 2)
    assert skipped_assoc["photo_id"] == 3 and skipped_assoc["in_pool"] == 0
    assert skipped_assoc["cross_experience"] == 1 and skipped_assoc["cross_window"] == 0
    assert skipped_assoc["unique"] is None and skipped_assoc["adopted"] == 0

    stats = rq3.summarize(questions, associations, practice_skipped=practice_skipped)
    assert stats["question_count"] == 2 and stats["skipped_count"] == 1
    assert stats["assoc_questions"] == 2 and stats["assoc_count"] == 5
    assert stats["pure_count"] == 3 and stats["pool_missing"] == 1 and stats["filler_count"] == 1
    assert stats["pure_adopted"] == 2 and stats["filler_adopted"] == 0
    assert stats["unique_adopted_mean"] == 2
    assert stats["unique_unknown_questions"] == 1
    assert stats["unique_adopted_questions"] == 1 and stats["unique_adopted_total"] == 2
    assert stats["via_outside_seed"] == 1 and stats["participant_count"] == 1
    assert stats["cross_experience_unique_adopted"] == 1 and stats["cross_window_unique_adopted"] == 2
    assert stats["main_cue"] == {"时间": 0, "地点": 1, "人物": 3, "照片描述": 0, "物件": 1}
    assert stats["multi_count"] == 2 and stats["multi_same"] == 1 and stats["multi_cross"] == 1
    assert stats["same_count"] == 2 and stats["cross_count"] == 2
    assert stats["opened"]["照片描述"] == 2 and stats["opened"]["时间"] == 1
    text = rq3.format_summary(stats)
    assert "题数：2（跳过 1）" in text
    assert "排除练习 session：1" in text
    assert "联想发生率：2/2 = 1.000（无法判定 0）" in text
    assert "纯联想占比：3/4 = 0.750（无法判定 1）" in text
    assert "联想采用率：纯联想 2/3 = 0.667（无法判定 0）；补位 0/1 = 0.000（无法判定 0）" in text
    assert "联想独有引用：每题平均 2.000（无法判定 1）；至少 1 张 1/1 = 1.000（无法判定 1）" in text
    assert "跨经历占比：1/2 = 0.500（无法判定 0）；跨窗占比：2/2 = 1.000（无法判定 0）" in text
    assert "主线索占比：时间 0/5 = 0.000，地点 1/5 = 0.200，人物 3/5 = 0.600，照片描述 0/5 = 0.000，物件 1/5 = 0.200（无主线索 0）" in text
    assert "多线索汇聚占比：2/5 = 0.400；同一经历 1/2 = 0.500，跨经历 1/2 = 0.500（经历无法判定 1）" in text
    assert "线索开放题占比：时间 1/2 = 0.500，地点 1/2 = 0.500，人物 1/2 = 0.500，照片描述 2/2 = 1.000，物件 1/2 = 0.500" in text
    assert "via 指向非种子：1" in text
    assert "参与者数：1" in text
    assert "纯联想占比：0.750（0.750–0.750，1 人）" in text
    assert "联想独有引用每题平均：2.000（2.000–2.000，1 人）" in text

    out = tmp_path / "out"
    qpath, apath = rq3.write_reports(questions, associations, out)
    assert qpath.read_bytes().startswith("\ufeff".encode())
    qrows = _read_csv(qpath)
    arows = _read_csv(apath)
    assert list(qrows[0]) == rq3.QUESTION_COLUMNS
    assert "seeds" not in qrows[0]
    assert qrows[0]["question"] == "上次旅行, 京都"
    assert qrows[0]["cited_jaccard"] == "0.1667"
    assert qrows[1]["status"] == "skipped" and qrows[1]["graph_upa"] == "" and qrows[1]["cited_jaccard"] == ""
    assert qrows[1]["unique_count"] == "" and qrows[1]["baseline_cited_segments"] == ""
    assert arows[-1]["unique"] == ""
    assert [row["photo_id"] for row in arows] == ["9", "8", "4", "10", "3"]
    assert arows[2]["in_pool"] == "" and arows[2]["segment"] == "" and arows[2]["cross_experience"] == ""
    assert _tables(data_root / "runs" / "run1" / "graph.db") == ["nodes"]
    assert _tables(data_root / "runs" / "run1" / "baseline.db") == ["photo_info"]

    with_practice, _, skipped = rq3.analyze(data_root, include_practice=True, codes_path=codes)
    assert skipped == 0
    assert any(row["phase"] == "practice" for row in with_practice)
    only_other, _, _ = rq3.analyze(data_root, participants=["P99"])
    assert only_other == []


def test_seed_count_comes_from_the_session_and_defaults_to_five(tmp_path):
    data_root = tmp_path / "data"
    photos = [_photo(pid) for pid in range(1, 5)]
    photos.append(_photo(9, True, [_via("person_edge", 3, 0.9)]))
    _pack(
        data_root, "P02-20261203-120000", "P02", "run-missing", "free",
        [{
            "turn": 1,
            "question": "两张种子",
            "kind": "submitted",
            "ratings": {"left": {"upa": 3, "upc": 3}, "right": {"upa": 3, "upc": 3}, "preference": "tie", "comment": ""},
            "shown": {
                "turn": 1,
                "query_id": "q",
                "slots": {"left": "graph", "right": "baseline"},
                "plan": _plan(),
                "methods": {"graph": _panel(photos, [], "a"), "baseline": _panel([], [], "b")},
            },
        }],
        environment={"retrieval": {"seed_count": 2}},
    )
    questions, associations, _ = rq3.analyze(data_root)
    assert questions[0]["seeds"] == [1, 2]
    assert associations[0]["seed_ids"] == "" and associations[0]["outside_seeds"] == 1
    assert associations[0]["cross_window"] is None
    assert questions[0]["window_source"] == "default"

    bare = tmp_path / "bare"
    six = [_photo(pid) for pid in range(1, 7)]
    _pack(
        bare, "P03-20261203-130000", "P03", "run-missing", "prompt",
        [{
            "turn": 1,
            "question": "默认五张",
            "kind": "answered",
            "shown": {
                "turn": 1,
                "query_id": "q",
                "slots": {"left": "graph", "right": "baseline"},
                "plan": _plan(),
                "methods": {"graph": _panel(six, [], "a"), "baseline": _panel([], [], "b")},
            },
        }],
        include_environment=False,
    )
    rows, _, _ = rq3.analyze(bare)
    assert rows[0]["status"] == "answered"
    assert rows[0]["graph_upa"] is None and rows[0]["baseline_upa"] is None
    assert rows[0]["seeds"] == [1, 2, 3, 4, 5]


def test_graph_failure_blanks_graph_side_comparison(tmp_path):
    data_root = tmp_path / "data"
    _pack(
        data_root, "P04-20261203-140000", "P04", "run-missing", "free",
        [{
            "turn": 1,
            "question": "图谱失败",
            "kind": "submitted",
            "ratings": {"left": {"upa": 2, "upc": 2}, "right": {"upa": 4, "upc": 4}, "preference": "right", "comment": ""},
            "shown": {
                "turn": 1,
                "query_id": "q",
                "slots": {"left": "baseline", "right": "graph"},
                "plan": _plan(),
                "methods": {
                    "graph": _panel(
                        [_photo(1), _photo(9, True, [_via("person_edge", 1, 0.9)], False, True)],
                        [9], "坏了", "fail",
                    ),
                    "baseline": _panel([_photo(1)], [1], "还在"),
                },
            },
        }],
    )
    questions, associations, _ = rq3.analyze(data_root)
    row = questions[0]
    assert row["graph_failed"] == 1 and row["baseline_failed"] == 0
    assert row["graph_cited_segments"] is None and row["graph_cited_no_exif"] is None
    assert row["cited_jaccard"] is None and row["only_graph_cited"] is None
    assert row["baseline_cited_segments"] == 0
    assert row["unique_count"] == 1 and row["unique_adopted_count"] is None
    assert associations[0]["unique"] == 1 and associations[0]["adopted"] is None


def test_empty_directory_summary(tmp_path):
    questions, associations, skipped = rq3.analyze(tmp_path)
    assert questions == [] and associations == [] and skipped == 0
    text = rq3.format_summary(rq3.summarize(questions, associations, practice_skipped=0))
    assert "题数：0（跳过 0）" in text
    assert "联想发生率：—" in text


def test_script_writes_csv(tmp_path):
    data_root, codes, sid = _summary_case(tmp_path)
    out = tmp_path / "exports"
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/analyze_rq3.py"),
            "--data-root", str(data_root),
            "--out-dir", str(out),
            "--participant", "P01",
            "--codes", str(codes),
        ],
        check=True,
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "MGX_SKIP_EMBEDDING": "1"},
    )
    assert proc.returncode == 0
    assert "题数：2（跳过 1）" in proc.stdout
    assert sid in (out / "rq3_questions.csv").read_text(encoding="utf-8-sig")
    assert "P01-20261203-090000" not in (out / "rq3_questions.csv").read_text(encoding="utf-8-sig")


def test_graph_segments_do_not_alter_schema(tmp_path):
    path = tmp_path / "graph.db"
    _write_graph(path, [(1, "2024-01-01T00:00:00"), (2, "")])
    index = rq3.load_segments(path)
    assert index[1] == "2024-01-01 上海"
    assert 2 not in index
    assert _tables(path) == ["nodes"]
    missing = tmp_path / "no-graph.db"
    assert rq3.load_segments(missing) == {}
    assert not missing.exists()
