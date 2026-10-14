import json
from collections import Counter

from conftest import insert_alias_unit
from mgx.graph.schema import connect_graph_db
from mgx.mining import consolidation
from mgx.mining.consolidation import run_full_consolidation
from mgx.mining.labels import canonical_names, label_counts, photo_persons, photo_tags


def test_photo_tags_map_variants_to_canonical(tagged_graph):
    assert canonical_names(tagged_graph, "location") == {"火锅店": "火锅店", "火锅馆": "火锅店"}
    assert photo_tags(tagged_graph, "location") == {1: ["火锅店"], 2: ["火锅店"], 3: ["海边"]}
    assert label_counts(photo_tags(tagged_graph, "location")) == Counter({"火锅店": 2, "海边": 1})
    assert label_counts(photo_tags(tagged_graph, "event")) == Counter({"聚餐": 2})


def test_photo_persons_from_face_clusters(tagged_graph):
    assert photo_persons(tagged_graph) == {1: ["人物#1"], 2: ["人物#1"]}


def test_tag_merges_run_for_time_location_event(tmp_path, monkeypatch):
    conn = connect_graph_db(tmp_path / "graph.db")
    for photo_id in (1, 2):
        conn.execute("INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', '{}')", (photo_id, photo_id))
    for kind in ("time", "location", "event"):
        insert_alias_unit(conn, 1, kind, f"{kind}A")
        insert_alias_unit(conn, 2, kind, f"{kind}B")
    conn.commit()
    seen = []
    monkeypatch.setattr(
        consolidation, "find_alias_candidates_by_embedding",
        lambda c, kind, threshold: seen.append(kind) or [{"text_a": f"{kind}A", "text_b": f"{kind}B", "similarity": 0.9}],
    )
    monkeypatch.setattr(
        consolidation, "llm_confirm_alias_merges",
        lambda candidates, kind, alias_contexts: [{"canonical": f"{kind}A", "variant_texts": [f"{kind}A", f"{kind}B"], "reason": "同义"}],
    )

    stats = run_full_consolidation(conn)

    assert seen == ["time", "location", "event"]
    assert stats["text_alias_merges"] == 3
    assert photo_tags(conn, "location") == {1: ["locationA"], 2: ["locationA"]}


def test_merge_prompt_says_inferred_tags(monkeypatch):
    from mgx.mining.consolidation import text_alias_normalize

    prompts = []
    monkeypatch.setattr("mgx.llm.QwenEngine", lambda model_name: None)
    monkeypatch.setattr("mgx.llm.invoke_engine_json", lambda engine, prompt, **kw: prompts.append(prompt) or {"json": {"merge_groups": []}})
    text_alias_normalize.llm_confirm_alias_merges(
        [{"text_a": "海边", "text_b": "海滩", "similarity": 0.9}], kind="location", alias_contexts={}
    )
    assert "从照片推断出的地点标签" in prompts[0] and "别名" not in prompts[0]
