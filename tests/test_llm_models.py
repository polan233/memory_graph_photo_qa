import inspect

from mgx.llm import QwenEngine, topic_text_model


def test_topic_text_model_default_and_override(monkeypatch):
    monkeypatch.delenv("TOPIC_TEXT_MODEL", raising=False)
    assert topic_text_model() == "qwen3.8-max"
    monkeypatch.setenv("TOPIC_TEXT_MODEL", "qwen-plus")
    assert topic_text_model() == "qwen-plus"


def test_qwen_engine_default_model():
    assert inspect.signature(QwenEngine.__init__).parameters["model_name"].default == "qwen3.8-max"
