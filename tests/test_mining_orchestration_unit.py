import json
import sqlite3

import pytest

from mgx.graph.schema import connect_graph_db

ORCH = "mgx.mining.orchestrator"


def _insert_knowledge(db_path, k_id, knowledge_type, source):
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, created_at)"
        " VALUES (?, ?, 't', 's', ?, datetime('now'))",
        (k_id, knowledge_type, json.dumps({"source": source})),
    )
    conn.commit()
    conn.close()


@pytest.fixture
def tmp_graph(tmp_path):
    path = tmp_path / "graph.db"
    connect_graph_db(path).close()
    return path


def _stub_pre_steps(monkeypatch, order):
    monkeypatch.setattr(f"{ORCH}.generate_tags", lambda conn, cache_dir: order.append("g") or {"time": 1, "location": 0, "event": 0, "failed": 0})
    monkeypatch.setattr(f"{ORCH}.ensure_context_text_embeddings", lambda conn: order.append("e") or {})
    monkeypatch.setattr(f"{ORCH}.segment_report", lambda conn: {"mode": "fallback", "segment_count": 0, "comparable_count": 0})


def test_graph_schema_has_mining_tables(tmp_graph):
    conn = sqlite3.connect(str(tmp_graph))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert {"consolidated_entities", "akb_knowledge", "akb_knowledge_entities",
            "context_visual_units", "context_text_embeddings"} <= tables


def test_run_mining_calls_consolidation_triple_then_baseline(monkeypatch, tmp_graph):
    order = []

    def fake_triple(path):
        order.append("t")
        _insert_knowledge(path, "sp_1", "pattern", "stable")
        return {"results": {"stable": {}}}

    def fake_baseline(conn, **kwargs):
        order.append("b")
        assert kwargs["run_id"] == "fake"
        conn.execute(
            "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, created_at)"
            " VALUES ('bl_1', 'baseline', 't', 's', '{\"photo_ids\": [1]}', datetime('now'))"
        )
        conn.commit()
        return {"windows": 1}

    _stub_pre_steps(monkeypatch, order)
    monkeypatch.setattr(f"{ORCH}.run_full_consolidation", lambda c: order.append("c") or {})
    monkeypatch.setattr(f"{ORCH}.run_triple_pattern_mining", fake_triple)
    monkeypatch.setattr(f"{ORCH}.run_baseline_knowledge_mining", fake_baseline)
    from mgx.mining.orchestrator import run_mining

    result = run_mining("fake", graph_db_path=tmp_graph)

    assert order == ["g", "e", "c", "t", "b"]
    assert result["tags"]["time"] == 1
    assert result["segments"]["mode"] == "fallback"
    assert result["triple"] == {"results": {"stable": {}}}
    assert result["baseline"] == {"windows": 1}
    assert result["pattern_count"] == 1
    assert result["baseline_count"] == 1


def test_baseline_failure_does_not_block_triple(monkeypatch, tmp_graph):
    def fake_triple(path):
        _insert_knowledge(path, "cp_1", "pattern", "contextual")
        return {"ok": True}

    def boom(*a, **k):
        raise RuntimeError("baseline down")

    _stub_pre_steps(monkeypatch, [])
    monkeypatch.setattr(f"{ORCH}.run_full_consolidation", lambda c: {})
    monkeypatch.setattr(f"{ORCH}.run_triple_pattern_mining", fake_triple)
    monkeypatch.setattr(f"{ORCH}.run_baseline_knowledge_mining", boom)
    from mgx.mining.orchestrator import run_mining

    result = run_mining("fake", graph_db_path=tmp_graph)

    assert result["triple"] == {"ok": True}
    assert result["pattern_count"] == 1
    assert result["baseline_count"] == 0
    assert "baseline down" in result["baseline"]["error"]


def test_write_report_json(tmp_path):
    from mgx.mining.triple import _write_report_json
    db = tmp_path / "graph.db"
    db.touch()
    _write_report_json(str(db), "x.json", {"a": 1})
    assert json.loads((tmp_path / "reports" / "x.json").read_text()) == {"a": 1}


def test_collect_patterns_since(tmp_graph):
    from datetime import datetime, timezone
    from mgx.mining.triple import _collect_patterns
    conn = connect_graph_db(tmp_graph)
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, created_at) VALUES ('old1', 'pattern', 't', 's', '{}', '2000-01-01T00:00:00+00:00')")
    conn.execute("INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, created_at) VALUES ('new1', 'pattern', 't', 's', '{}', ?)", (now,))
    conn.commit()
    out = _collect_patterns(conn, since=now)
    assert len(out) == 1
    conn.close()


def test_merge_patterns_dedupes_same_batch(tmp_graph):
    # 两条 title 完全相同的同 source 新 pattern → 只留高 confidence 那条
    from mgx.mining.agents.PatternConsolidationAgent.agent import merge_patterns
    new = [
        {"title": "傍晚拍日落", "summary": "a", "confidence": 0.9, "knowledge_json": {"source": "contextual"}},
        {"title": "傍晚拍日落", "summary": "b", "confidence": 0.6, "knowledge_json": {"source": "contextual"}},
    ]
    with connect_graph_db(tmp_graph) as conn:
        stats = merge_patterns(conn, new)
    assert stats["deduped"] == 1 and stats["new"] == 1
    with connect_graph_db(tmp_graph) as conn:
        rows = conn.execute(
            "SELECT summary, confidence FROM akb_knowledge WHERE knowledge_type='pattern'"
        ).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "a" and abs(rows[0][1] - 0.9) < 1e-6


def test_merge_patterns_person_guard(tmp_graph):
    # 人物不同即便相似也不合并：用注入式 sim 验证守护逻辑
    from mgx.mining.agents.PatternConsolidationAgent.agent import _dedupe_new_patterns
    new = [
        {"title": "与人物#3泡温泉", "summary": "x", "confidence": 0.9, "knowledge_json": {"source": "contextual"}},
        {"title": "与人物#5泡温泉", "summary": "y", "confidence": 0.6, "knowledge_json": {"source": "contextual"}},
    ]
    kept, dropped = _dedupe_new_patterns(new, sim_fn=lambda a, b: 0.99)
    assert dropped == set() and len(kept) == 2
