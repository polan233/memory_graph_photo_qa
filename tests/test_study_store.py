import json
import sqlite3
from datetime import datetime

import pytest

from mgx.baseline.store import insert_baseline_meta, read_baseline_meta
from mgx.photo_io.manifest import run_dir
from mgx.study import store


@pytest.fixture
def root(ask_run):
    return ask_run


def test_create_session_writes_header(root):
    run_id, data_root = root
    sid = store.create_session(
        run_id, "P01", "pilot", phase="practice", data_root=data_root, now=datetime(2026, 11, 11, 9, 30, 0)
    )
    assert sid == "P01-20261111-093000"
    events = store.read_events(sid, data_root=data_root)
    head = events[0]
    assert head["seq"] == 1 and head["type"] == "session_created"
    assert head["run_id"] == run_id and head["participant_id"] == "P01" and head["note"] == "pilot"
    assert head["phase"] == "practice"
    assert store.fold(events)["phase"] == "practice"
    assert isinstance(head["seed"], int)
    assert head["rubric"]["upa"]["levels"]["5"]
    env = head["environment"]
    assert set(env) == {"git_commit", "git_dirty", "models", "retrieval", "run", "baseline_meta"}
    assert env["baseline_meta"] is None
    assert set(env["retrieval"]) >= {
        "photo_batch_size", "knowledge_limit", "expand_limit", "knowledge_min_score",
        "seed_count", "domain_limit", "address_edge_min_weight", "edge_min_weight",
    }
    assert set(env["models"]) == {"plan", "answer", "embedding", "vlm", "ocr"}
    assert env["run"]["photo_count"] > 0
    assert env["run"]["graph_knowledge"] and env["run"]["baseline_knowledge"]


def test_snapshot_records_retrieval_constants_and_baseline_meta(root, monkeypatch):
    monkeypatch.setenv("MGX_ASK_EDGE_MIN_WEIGHT", "0.42")
    run_id, data_root = root
    path = run_dir(run_id, data_root=data_root) / "baseline.db"
    conn = sqlite3.connect(path)
    insert_baseline_meta(
        conn, window_size=9, step=3, enable_merge=False, merge_size=5, merge_step=1,
        text_model="qwen-test", photo_count=4, built_at="2026-12-03T01:02:03.000+00:00",
    )
    conn.commit()
    conn.close()
    env = store.environment_snapshot(run_id, data_root)
    assert env["retrieval"]["seed_count"] == 5
    assert env["retrieval"]["domain_limit"] == {"graph": 30, "baseline": 30}
    assert env["retrieval"]["address_edge_min_weight"] == 0.85
    assert env["retrieval"]["edge_min_weight"] == 0.42
    assert env["baseline_meta"] == {
        "window_size": 9,
        "step": 3,
        "enable_merge": False,
        "merge_size": 5,
        "merge_step": 1,
        "text_model": "qwen-test",
        "built_at": "2026-12-03T01:02:03.000+00:00",
        "photo_count": 4,
    }
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE baseline_meta")
    conn.commit()
    conn.close()
    assert store.environment_snapshot(run_id, data_root)["baseline_meta"] is None
    names = sqlite3.connect(path).execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='baseline_meta'"
    ).fetchone()
    assert names is None
    assert read_baseline_meta(path.parent / "missing.db") is None


def test_create_session_rejects_bad_input(root, tmp_path):
    run_id, data_root = root
    with pytest.raises(ValueError):
        store.create_session(run_id, "bad id!", "", phase="free", data_root=data_root)
    with pytest.raises(ValueError):
        store.create_session("nope", "P02", "", phase="free", data_root=data_root)
    with pytest.raises(ValueError):
        store.create_session(run_id, "P05", "", phase="warmup", data_root=data_root)
    with pytest.raises(ValueError):
        store.create_session(run_id, "P05", "", phase=None, data_root=data_root)
    now = datetime(2026, 11, 11, 9, 0, 0)
    store.create_session(run_id, "P03", "", phase="prompt", data_root=data_root, now=now)
    with pytest.raises(FileExistsError):
        store.create_session(run_id, "P03", "", phase="prompt", data_root=data_root, now=now)


def test_session_path_rejects_traversal(root):
    _, data_root = root
    with pytest.raises(FileNotFoundError):
        store.session_path("../x", data_root)


def test_append_increments_seq_and_is_jsonl(root):
    run_id, data_root = root
    sid = store.create_session(run_id, "P04", "", phase="free", data_root=data_root)
    store.append_event(sid, "session_started", {}, data_root=data_root)
    e = store.append_event(sid, "question_submitted", {"turn": 1, "question": "咖啡"}, data_root=data_root)
    assert e["seq"] == 3 and e["ts"].endswith("+00:00")
    lines = store.session_path(sid, data_root).read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["seq"] for x in lines] == [1, 2, 3]


def _ev(seq, type_, **kw):
    return {"seq": seq, "ts": f"2026-11-11T01:00:{seq:02d}.000+00:00", "type": type_, **kw}


HEAD = _ev(1, "session_created", session_id="P01-20261111-090000", participant_id="P01", note="", run_id="r", seed=7)


def test_fold_full_turn_lifecycle():
    events = [
        HEAD, _ev(2, "session_started"),
        _ev(3, "question_submitted", turn=1, question="q1"),
        _ev(4, "answer_shown", turn=1, answer_index=0, slots={"left": "graph", "right": "baseline"}),
        _ev(5, "rating_changed", turn=1, field="upa", slot="left", value=3),
        _ev(6, "rating_changed", turn=1, field="upa", slot="left", value=4),
        _ev(7, "rating_changed", turn=1, field="preference", slot=None, value="tie"),
        _ev(8, "turn_submitted", turn=1, ratings={"left": {"upa": 4, "upc": 3}, "right": {"upa": 2, "upc": 2}, "preference": "tie", "comment": ""}, rate_ms=900),
        _ev(9, "question_submitted", turn=2, question="q2"),
        _ev(10, "ask_failed", turn=2, error="boom"),
        _ev(11, "question_submitted", turn=3, question="q3"),
        _ev(12, "answer_shown", turn=3, answer_index=1, slots={"left": "baseline", "right": "graph"}),
        _ev(13, "turn_skipped", turn=3, reason="typo", note=""),
        _ev(14, "question_submitted", turn=4, question="q4"),
    ]
    state = store.fold(events)
    assert state["phase"] is None
    assert state["status"] == "started" and state["seed"] == 7 and state["answer_count"] == 2
    t1, t2, t3, t4 = state["turns"]
    assert t1["status"] == "submitted" and t1["draft"]["left"]["upa"] == 4 and t1["draft"]["preference"] == "tie"
    assert t1["rate_ms"] == 900 and t1["submitted_at"] == events[7]["ts"]
    assert t2["status"] == "failed" and t2["error"] == "boom"
    assert t3["status"] == "skipped" and t3["skip"]["reason"] == "typo"
    assert t4["status"] == "asking" and store.current_turn(state) is t4
    state = store.fold(events + [_ev(15, "session_ended", by="admin")])
    assert state["status"] == "ended"
