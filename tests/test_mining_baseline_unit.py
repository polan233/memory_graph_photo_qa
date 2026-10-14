import importlib
import json

import pytest

from mgx.graph.schema import connect_graph_db
from mgx.mining.knowledge import baseline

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

    def fake_extract(window, graph_conn):
        seen["window"] = window
        seen["text"] = baseline._photo_id_to_text(graph_conn, window[0])
        return [{"knowledge_title": "咖啡习惯", "knowledge": "常喝咖啡", "photo_ids": [2, "w1_k1"]}]

    monkeypatch.setattr(baseline, "_extract_window_knowledge", fake_extract)
    stats = baseline.run_baseline_knowledge_mining(conn, run_id="r1")

    assert seen["window"] == [2, 3, 1]
    assert "caption: 事件2" in seen["text"] and "objects: 咖啡杯" in seen["text"]
    assert "environment: 室内咖啡馆" in seen["text"] and "ocr: 拿铁" in seen["text"]
    assert "location_tags: 咖啡馆" in seen["text"] and "narration" not in seen["text"]
    assert stats["windows"] == 1
    rows = conn.execute("SELECT knowledge_type, knowledge_json, source_run_id FROM akb_knowledge").fetchall()
    assert len(rows) == 2
    assert {r["knowledge_type"] for r in rows} == {"baseline"}
    assert all(json.loads(r["knowledge_json"])["photo_ids"] == [2] for r in rows)
    assert {r["source_run_id"] for r in rows} == {"r1"}


def test_window_model_reads_topic_text_model(tmp_path, monkeypatch):
    monkeypatch.setenv("TOPIC_TEXT_MODEL", "qwen-test")
    conn = connect_graph_db(tmp_path / "graph.db")
    models = []

    class _Engine:
        def __init__(self, model_name):
            models.append(model_name)

    monkeypatch.setattr(baseline, "QwenEngine", _Engine)
    monkeypatch.setattr(baseline, "invoke_engine_json", lambda engine, prompt, **kw: {"json": {"knowledge": []}})
    assert baseline._extract_window_knowledge([1], conn) == []
    assert models == ["qwen-test"]
