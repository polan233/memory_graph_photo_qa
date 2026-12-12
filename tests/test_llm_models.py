import inspect
from pathlib import Path

from mgx.llm import QwenEngine, topic_text_model


def test_topic_text_model_default_and_override(monkeypatch):
    monkeypatch.delenv("TOPIC_TEXT_MODEL", raising=False)
    assert topic_text_model() == "deepseek-v4-pro"
    monkeypatch.setenv("TOPIC_TEXT_MODEL", "qwen-plus")
    assert topic_text_model() == "qwen-plus"


def test_qwen_engine_default_model():
    assert inspect.signature(QwenEngine.__init__).parameters["model_name"].default == "deepseek-v4-pro"


def _capture_engine_model(monkeypatch, module, function):
    seen = {}
    class Engine:
        def __init__(self, model_name="", **kwargs):
            seen["model"] = model_name
    monkeypatch.setattr("mgx.llm.QwenEngine", Engine)
    monkeypatch.setattr("mgx.llm.invoke_json_with_backoff", lambda *args, **kwargs: {})
    monkeypatch.setattr("mgx.llm.invoke_engine_json", lambda *args, **kwargs: {"json": {}})
    function()
    assert seen["model"] == "deepseek-v4-pro"


def test_tagging_uses_text_model(monkeypatch):
    from mgx.mining import tagging
    _capture_engine_model(monkeypatch, tagging, lambda: tagging.default_invoke("prompt"))


def test_alias_confirmation_uses_text_model(monkeypatch):
    from mgx.mining.consolidation import text_alias_normalize
    _capture_engine_model(
        monkeypatch, text_alias_normalize,
        lambda: text_alias_normalize.llm_confirm_alias_merges(
            [{"text_a": "公园", "text_b": "公园", "similarity": 1.0}], kind="location", alias_contexts={},
        ),
    )


def test_contextual_seed_analysis_uses_text_model(monkeypatch):
    from mgx.mining.agents.ContextualPatternMiningAgent import per_seed_agent
    seen = {}
    from mgx import llm
    class Engine:
        def __init__(self, model_name="", **kwargs):
            seen["model"] = model_name
    monkeypatch.setattr(llm, "QwenEngine", Engine)
    monkeypatch.setattr(per_seed_agent, "QwenEngine", Engine)
    monkeypatch.setattr(per_seed_agent, "invoke_engine_json", lambda *args, **kwargs: {"json": {}})
    monkeypatch.setattr(per_seed_agent, "expand_seed", lambda *args, **kwargs: [{"entity_label": "公园", "lift": 2.0, "shared_photos": 1}])
    monkeypatch.setattr(per_seed_agent, "collect_evidence", lambda *args, **kwargs: [{"photo_id": 1}])
    import mgx.mining.knowledge.evidence_collector
    mgx.mining.knowledge.evidence_collector.collect_evidence = per_seed_agent.collect_evidence
    per_seed_agent._process_single_seed(
        {"id": "p", "entity_label": "人物#1", "entity_type": "person", "photo_count": 2},
        {"p": {"photo_set": {1}}}, {}, str(Path(":memory:").resolve()), 2, False,
    )
    assert seen["model"] == "deepseek-v4-pro"
