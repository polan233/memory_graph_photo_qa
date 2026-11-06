import pytest

from mgx.ask.plan import ask_plan_model, domain_queries, make_plan, parse_plan, query_texts
from mgx.ask.select import select_photos

FULL = {
    "main_query": "在上海喝咖啡的照片",
    "paraphrases": ["上海咖啡馆", "在上海喝咖啡的照片", " ", "上海 喝咖啡"],
    "fields": {"event": "喝咖啡", "environment": "", "objects": ["咖啡杯", "咖啡杯", ""], "fuzzy_time": "下午",
               "location": "上海", "text": None},
    "time_range": {"start": "2024-03-01", "end": "2024-03-31"},
    "people": ["人物#1", ""],
}


def test_parse_plan_normalizes_fields():
    plan = parse_plan(FULL, "我在上海喝过咖啡吗")
    assert plan["main_query"] == "在上海喝咖啡的照片"
    assert plan["paraphrases"] == ["上海咖啡馆", "上海 喝咖啡"]
    assert plan["fields"] == {"event": "喝咖啡", "environment": "", "fuzzy_time": "下午", "location": "上海",
                              "text": "", "objects": ["咖啡杯"]}
    assert plan["time_range"] == {"start": "2024-03-01", "end": "2024-03-31"}
    assert plan["people"] == ["人物#1"]
    assert plan["plan_fallback"] is False


@pytest.mark.parametrize("time_range", [
    {"start": "2024-03", "end": "2024-03-31"},
    {"start": "2024-04-01", "end": "2024-03-01"},
    "2024",
    None,
])
def test_parse_plan_drops_invalid_time_range(time_range):
    assert parse_plan({**FULL, "time_range": time_range}, "q")["time_range"] is None


def test_parse_plan_fallback_uses_question():
    plan = parse_plan(None, " 我去过海边吗 ")
    assert plan["main_query"] == "我去过海边吗"
    assert plan["plan_fallback"] is True
    assert domain_queries(plan) == {"main": ["我去过海边吗"]}


def test_ask_plan_model_defaults_to_small_flash(monkeypatch):
    monkeypatch.delenv("MGX_ASK_PLAN_MODEL", raising=False)
    assert ask_plan_model() == "qwen3.6-flash"
    monkeypatch.setenv("MGX_ASK_PLAN_MODEL", "plan-x")
    assert ask_plan_model() == "plan-x"


def test_make_plan_uses_small_model_without_thinking(monkeypatch):
    seen = {}

    class Engine:
        def __init__(self, model_name, enable_thinking=None, max_retries=2):
            seen["model"] = model_name
            seen["thinking"] = enable_thinking

    monkeypatch.delenv("MGX_ASK_PLAN_MODEL", raising=False)
    monkeypatch.setattr("mgx.ask.plan.QwenEngine", Engine)
    monkeypatch.setattr("mgx.ask.plan.invoke_json_with_backoff", lambda engine, prompt: FULL)
    make_plan("我去过海边吗")
    assert seen == {"model": "qwen3.6-flash", "thinking": False}


def test_make_plan_sends_question_and_today():
    prompts = []
    plan = make_plan("我去过海边吗", invoke=lambda p: prompts.append(p) or FULL)
    assert "问题：我去过海边吗" in prompts[0]
    assert "今天是 20" in prompts[0]
    assert plan["main_query"] == "在上海喝咖啡的照片"


def test_domain_queries_and_query_texts():
    plan = parse_plan(FULL, "q")
    assert domain_queries(plan) == {
        "main": ["在上海喝咖啡的照片", "上海咖啡馆", "上海 喝咖啡"],
        "event": ["喝咖啡"], "fuzzy_time": ["下午"], "location": ["上海"], "objects": ["咖啡杯"],
    }
    assert query_texts(plan) == ["在上海喝咖啡的照片", "上海咖啡馆", "上海 喝咖啡", "喝咖啡", "下午", "上海", "咖啡杯"]


def test_select_photos_cross_domains():
    hits = {"main": {1: 0.9, 2: 0.5}, "location": {3: 1.0, 2: 1.0}, "objects": {3: 0.8}}
    photos = select_photos(hits, limit=2)
    assert [p["photo_id"] for p in photos] == [2, 3]
    assert photos[1] == {"photo_id": 3, "matched_domains": {"location": 1.0, "objects": 0.8}, "expanded": False, "via": []}
