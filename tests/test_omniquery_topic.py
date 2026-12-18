import threading
import time

from mgx.baseline.topic_extractor import TopicExtractorConfig, extract_topics


def _memories(n=7):
    return [{"memory_id": str(i), "time": f"2022-01-{i:02d}T00:00:00", "caption": "x"} for i in range(1, n + 1)]


def test_extract_topics_reports_each_completed_window(monkeypatch):
    monkeypatch.setenv("MGX_CONCURRENCY", "1")
    events = []

    def invoke(prompt):
        if "<composite_contexts>" in prompt:
            return {"json": {"knowledge": []}}
        return {"json": {"composite_contexts": []}}

    extract_topics(
        _memories(3), invoke=invoke,
        config=TopicExtractorConfig(window_size=2, step=2),
        on_progress=lambda stage, completed, total: events.append((stage, completed, total)),
    )

    assert events == [
        ("composite", 0, 2), ("composite", 1, 2), ("composite", 2, 2),
        ("knowledge", 0, 2), ("knowledge", 1, 2), ("knowledge", 2, 2),
    ]


def test_non_object_window_items_are_skipped():
    def invoke(prompt):
        if "<composite_contexts>" in prompt:
            return {"json": {"knowledge": ["not an object", {"knowledge": "有效知识", "memory_ids": ["1"]}]}}
        return {"json": {"composite_contexts": ["not an object", {"event_name": "有效情境", "memory_ids": ["1"]}]}}

    out = extract_topics(_memories(), invoke=invoke, config=TopicExtractorConfig(window_size=7, step=7))
    assert [item["knowledge"] for item in out["knowledge"]] == ["有效知识"]
    assert [item["event_name"] for item in out["composite_contexts"]] == ["有效情境"]


def test_knowledge_memory_ids_capped_at_three():
    calls = []

    def invoke(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return {"json": {"composite_contexts": [{"event_name": "e", "memory_ids": ["1", "2", "3", "4"]}]}}
        return {"json": {"knowledge": [{"knowledge": "k", "memory_ids": ["1", "2", "3", "4", "5"]}]}}

    config = TopicExtractorConfig(window_size=7, step=7, enable_merge=False, merge_size=4, merge_step=2, merge_max_iterations=1)
    out = extract_topics(_memories(), invoke=invoke, config=config)
    assert out["knowledge"][0]["memory_ids"] == ["1", "2", "3"]
    assert out["composite_contexts"][0]["memory_ids"] == ["1", "2", "3", "4"]


def test_extract_topics_calls_one_composite_window_per_slice():
    prompts = []
    lock = threading.Lock()

    def invoke(prompt):
        with lock:
            prompts.append(prompt)
            n = len(prompts)
        if n <= 4:
            return {"json": {"composite_contexts": [{"event_name": f"毕业{n}", "memory_ids": ["1"]}]}}
        return {"json": {"knowledge": [{"knowledge": "毕业", "memory_ids": ["1"]}]}}

    config = TopicExtractorConfig(window_size=7, step=2, enable_merge=False, merge_size=4, merge_step=2, merge_max_iterations=100)
    out = extract_topics(_memories(), invoke=invoke, config=config)
    assert len(prompts) == 8
    assert isinstance(out["composite_contexts"], list)
    assert isinstance(out["knowledge"], list)
    assert len(out["composite_contexts"]) == 4
    assert len(out["knowledge"]) == 4


def test_window_results_keep_window_order_when_calls_finish_out_of_order(monkeypatch):
    monkeypatch.delenv("MGX_CONCURRENCY", raising=False)
    memories = _memories(6)
    for m in memories[::2]:
        m["caption"] = f"cap{m['memory_id']}"

    def invoke(prompt):
        w = next(w for w in (1, 3, 5) if f"cap{w}" in prompt)
        time.sleep(0.05 * (5 - w))
        if "<composite_contexts>" in prompt:
            return {"json": {"knowledge": [{"knowledge": f"k{w}", "memory_ids": [str(w)]}]}}
        return {"json": {"composite_contexts": [{"event_name": f"e{w}", "memory_ids": [str(w)]}]}}

    config = TopicExtractorConfig(window_size=2, step=2, enable_merge=False)
    out = extract_topics(memories, invoke=invoke, config=config)
    assert [(c["event_name"], c["_window_index"]) for c in out["composite_contexts"]] == [("e1", 1), ("e3", 2), ("e5", 3)]
    assert [(k["knowledge"], k["_window_index"]) for k in out["knowledge"]] == [("k1", 1), ("k3", 2), ("k5", 3)]


def test_extract_topics_keeps_window_items_without_merge():
    prompts = []

    def invoke(prompt):
        prompts.append(prompt)
        if "<composite_contexts>" in prompt:
            return {"json": {"knowledge": [{"knowledge": "k", "memory_ids": ["1"]}]}}
        return {"json": {"composite_contexts": [{"event_name": "e", "memory_ids": ["1"]}]}}

    config = TopicExtractorConfig(window_size=7, step=2, enable_merge=True, merge_size=4, merge_step=2, merge_max_iterations=100)
    out = extract_topics(_memories(), invoke=invoke, config=config)
    assert [c["event_name"] for c in out["composite_contexts"]] == ["e"]
    assert all(c["_stage"] == "window" for c in out["composite_contexts"])
    assert len(out["knowledge"]) == 4
    assert all(item["_stage"] == "window" for item in out["knowledge"])
    assert not any("merged_contexts" in prompt or "merged_knowledge" in prompt for prompt in prompts)


def test_merge_call_failure_keeps_window_items():
    def invoke(prompt):
        if "merged_contexts" in prompt or "merged_knowledge" in prompt:
            raise RuntimeError("Connection error")
        if "<composite_contexts>" in prompt:
            return {"json": {"knowledge": [{"knowledge": "k", "memory_ids": ["1"]}]}}
        return {"json": {"composite_contexts": [{"event_name": "e", "memory_ids": ["1"]}]}}

    config = TopicExtractorConfig(window_size=7, step=7, enable_merge=True, merge_size=4, merge_step=2, merge_max_iterations=2)
    out = extract_topics(_memories(7), invoke=invoke, config=config)
    assert [c["event_name"] for c in out["composite_contexts"]] == ["e"]
    assert out["knowledge"][0]["knowledge"] == "k"


def test_config_defaults_and_env_override(monkeypatch):
    monkeypatch.delenv("TOPIC_WINDOW_SIZE", raising=False)
    cfg = TopicExtractorConfig()
    assert (cfg.window_size, cfg.step, cfg.enable_merge, cfg.merge_size, cfg.merge_step, cfg.merge_max_iterations) == (
        7, 2, False, 4, 2, 100,
    )
    monkeypatch.setenv("TOPIC_WINDOW_SIZE", "5")
    monkeypatch.setenv("ENABLE_MERGE", "false")
    cfg = TopicExtractorConfig()
    assert cfg.window_size == 5 and cfg.enable_merge is False


def test_composite_contexts_deduped_by_name_dates_location_even_without_merge():
    def invoke(prompt):
        if "<composite_contexts>" in prompt:
            return {"json": {"knowledge": [{"knowledge": "k", "memory_ids": ["1"]}]}}
        ctx = {"event_name": " 毕业 ", "start_date": "2022-01-01", "end_date": "2022-01-02", "location": "校园", "memory_ids": ["1"]}
        return {"json": {"composite_contexts": [ctx]}}

    config = TopicExtractorConfig(window_size=7, step=2, enable_merge=False)
    out = extract_topics(_memories(), invoke=invoke, config=config)
    assert len(out["composite_contexts"]) == 1
    assert len(out["knowledge"]) == 4


def test_fuzzy_backfill_from_window_memories_keeps_model_values():
    memories = _memories(3)
    memories[0].update(fuzzy_time="白天", fuzzy_location="校园")
    memories[1].update(fuzzy_time="白天", fuzzy_location="操场")
    memories[2].update(fuzzy_time="夜晚", fuzzy_location="宿舍")

    def invoke(prompt):
        if "<composite_contexts>" in prompt:
            return {"json": {"knowledge": []}}
        return {"json": {"composite_contexts": [
            {"event_name": "a", "memory_ids": ["1", "2"]},
            {"event_name": "b", "memory_ids": "3", "fuzzy_time": "模型时间", "fuzzy_location": ""},
            {"event_name": "c", "memory_ids": ["9"]},
        ]}}

    config = TopicExtractorConfig(window_size=7, step=7, enable_merge=False)
    a, b, c = extract_topics(memories, invoke=invoke, config=config)["composite_contexts"]
    assert (a["fuzzy_time"], a["fuzzy_location"]) == ("白天", "校园; 操场")
    assert (b["fuzzy_time"], b["fuzzy_location"]) == ("模型时间", "宿舍")
    assert not c.get("fuzzy_time") and not c.get("fuzzy_location")
