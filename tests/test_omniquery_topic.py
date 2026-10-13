from mgx.baseline.topic_extractor import TopicExtractorConfig, extract_topics


def _memories(n=7):
    return [{"memory_id": str(i), "time": f"2022-01-{i:02d}T00:00:00", "caption": "x"} for i in range(1, n + 1)]


def test_extract_topics_calls_one_composite_window_per_slice():
    prompts = []

    def invoke(prompt):
        prompts.append(prompt)
        if len(prompts) <= 4:
            return {"json": {"composite_contexts": [{"event_name": "毕业", "memory_ids": ["1"]}]}}
        return {"json": {"knowledge": [{"knowledge": "毕业", "memory_ids": ["1"]}]}}

    config = TopicExtractorConfig(window_size=7, step=2, enable_merge=False, merge_size=4, merge_step=2, merge_max_iterations=100)
    out = extract_topics(_memories(), invoke=invoke, config=config)
    assert len(prompts) == 8
    assert isinstance(out["composite_contexts"], list)
    assert isinstance(out["knowledge"], list)
    assert len(out["composite_contexts"]) == 4
    assert len(out["knowledge"]) == 4


def test_merge_replaces_group_only_when_can_merge_and_fewer_items():
    def invoke(prompt):
        if "merged_contexts" in prompt:
            return {"json": {"can_merge": True, "merged_contexts": [{"event_name": "合并", "memory_ids": ["1"]}]}}
        if "merged_knowledge" in prompt:
            return {"json": {"can_merge": False, "merged_knowledge": []}}
        if "<composite_contexts>" in prompt:
            return {"json": {"knowledge": [{"knowledge": "k", "memory_ids": ["1"]}]}}
        return {"json": {"composite_contexts": [{"event_name": "e", "memory_ids": ["1"]}]}}

    config = TopicExtractorConfig(window_size=7, step=2, enable_merge=True, merge_size=4, merge_step=2, merge_max_iterations=100)
    out = extract_topics(_memories(), invoke=invoke, config=config)
    assert [c["event_name"] for c in out["composite_contexts"]] == ["合并"]
    assert all(c["_stage"] == "merged" and "_window_index" not in c for c in out["composite_contexts"])
    assert len(out["knowledge"]) == 4
    assert all(item["_stage"] == "window" for item in out["knowledge"])


def test_config_defaults_and_env_override(monkeypatch):
    monkeypatch.delenv("TOPIC_WINDOW_SIZE", raising=False)
    cfg = TopicExtractorConfig()
    assert (cfg.window_size, cfg.step, cfg.enable_merge, cfg.merge_size, cfg.merge_step, cfg.merge_max_iterations) == (
        7, 2, True, 4, 2, 100,
    )
    monkeypatch.setenv("TOPIC_WINDOW_SIZE", "5")
    monkeypatch.setenv("ENABLE_MERGE", "false")
    cfg = TopicExtractorConfig()
    assert cfg.window_size == 5 and cfg.enable_merge is False
