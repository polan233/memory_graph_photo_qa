import importlib
import json
import re
import time

import pytest

from mgx.graph.schema import connect_graph_db
from mgx.mining.knowledge import baseline
from mgx.mining.knowledge.baseline import _sanitize_photo_ids

AGENT_MODULES = [
    "mgx.mining.triple",
    "mgx.mining.agents.StablePatternMiningAgent.stable_pattern_mining_agent",
    "mgx.mining.agents.ContextualPatternMiningAgent.per_seed_agent",
    "mgx.mining.agents.ContextualPatternMiningAgent.synthesis_agent",
    "mgx.mining.agents.EvolvingPatternMiningAgent.sweep_runner",
    "mgx.mining.agents.EvolvingPatternMiningAgent.consolidation_agent",
    "mgx.mining.agents.PatternConsolidationAgent.agent",
]


@pytest.mark.parametrize("name", AGENT_MODULES)
def test_agent_modules_import(name):
    importlib.import_module(name)


def test_baseline_sorts_by_exif_time_and_writes_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    conn = connect_graph_db(tmp_path / "graph.db")
    for photo_id, ts in [(1, "2024-03-01 10:00:00"), (2, "2023-01-01 09:00:00"), (3, "2024-01-01 08:00:00")]:
        payload = {"photo_id": photo_id, "time": {"absolute": ts}, "ai_event": f"事件{photo_id}", "objects": ["咖啡杯"],
                   "environment": "室内咖啡馆", "all_text": "拿铁"}
        conn.execute("INSERT INTO nodes (photo_id, type, payload_json) VALUES (?, 'memory', ?)",
                     (photo_id, json.dumps(payload, ensure_ascii=False)))
    conn.execute(
        "INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at)"
        " VALUES (1, 2, 'alias', 'location', '咖啡馆', 'h', '{}', 'now')"
    )
    conn.commit()

    seen = {}

    def fake_extract(window_text):
        seen["text"] = window_text
        return [{"knowledge_title": "咖啡习惯", "knowledge": "常喝咖啡", "photo_ids": [2, "w1_k1"]}]

    monkeypatch.setattr(baseline, "_extract_window_knowledge", fake_extract)
    stats = baseline.run_baseline_knowledge_mining(conn, run_id="r1")

    assert [line for line in seen["text"].splitlines() if line.startswith("photo_id=")] == [
        "photo_id=2", "photo_id=3", "photo_id=1",
    ]
    assert "caption: 事件2" in seen["text"] and "objects: 咖啡杯" in seen["text"]
    assert "environment: 室内咖啡馆" in seen["text"] and "ocr: 拿铁" in seen["text"]
    assert "location_tags: 咖啡馆" in seen["text"] and "narration" not in seen["text"]
    assert stats["windows"] == 1
    rows = conn.execute("SELECT knowledge_type, knowledge_json, source_run_id FROM akb_knowledge").fetchall()
    assert len(rows) == 2
    assert {r["knowledge_type"] for r in rows} == {"baseline"}
    assert all(json.loads(r["knowledge_json"])["photo_ids"] == [2] for r in rows)
    assert {r["source_run_id"] for r in rows} == {"r1"}


def test_sanitize_photo_ids_keeps_three_representative():
    assert _sanitize_photo_ids([1, "2", "w1_k1", 3, 4]) == [1, 2, 3]


def test_concurrent_windows_and_merges_keep_window_order(tmp_path, monkeypatch):
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.delenv("MGX_CONCURRENCY", raising=False)
    conn = connect_graph_db(tmp_path / "graph.db")
    for photo_id in range(1, 51):
        payload = {"time": {"absolute": f"2024-01-01 {photo_id // 60:02d}:{photo_id % 60:02d}:00"}}
        conn.execute("INSERT INTO nodes (photo_id, type, payload_json) VALUES (?, 'memory', ?)",
                     (photo_id, json.dumps(payload)))
    conn.commit()

    def fake_extract(window_text):
        idx = (int(window_text.split("\n", 1)[0].removeprefix("photo_id=")) - 1) // 8
        time.sleep(0.03 * (6 - idx))
        if idx == 1:
            raise RuntimeError("window failed")
        return [{"knowledge_title": f"w{idx}", "knowledge": "k", "photo_ids": [idx]}]

    def fake_merge(engine, prompt, **kw):
        titles = re.findall(r"- \[(w\d)\]", prompt)
        time.sleep(0.1 if "w0" in titles else 0)
        return {"json": {"merged_knowledge": [{"knowledge_title": "+".join(titles), "knowledge": "k", "photo_ids": [1]}]}}

    monkeypatch.setattr(baseline, "_extract_window_knowledge", fake_extract)
    monkeypatch.setattr(baseline, "QwenEngine", lambda model_name: None)
    monkeypatch.setattr(baseline, "invoke_engine_json", fake_merge)
    stats = baseline.run_baseline_knowledge_mining(conn, run_id="r1")

    rows = [(r["title"], json.loads(r["knowledge_json"])) for r in conn.execute(
        "SELECT title, knowledge_json FROM akb_knowledge ORDER BY rowid")]
    assert [(t, k["source"], k.get("window_index")) for t, k in rows] == [
        ("w0", "window", 0), ("w2", "window", 2), ("w3", "window", 3), ("w4", "window", 4), ("w5", "window", 5),
        ("w0+w2+w3", "merged_3w", None), ("w4+w5", "merged_3w", None),
    ]
    assert stats == {"total_photos": 50, "windows": 6, "window_knowledge_generated": 5, "merged_knowledge_generated": 2}


def test_window_model_reads_topic_text_model(monkeypatch):
    monkeypatch.setenv("TOPIC_TEXT_MODEL", "qwen-test")
    models = []

    class _Engine:
        def __init__(self, model_name):
            models.append(model_name)

    monkeypatch.setattr(baseline, "QwenEngine", _Engine)
    monkeypatch.setattr(baseline, "invoke_engine_json", lambda engine, prompt, **kw: {"json": {"knowledge": []}})
    assert baseline._extract_window_knowledge("photo_id=1") == []
    assert models == ["qwen-test"]
