from pathlib import Path

from mgx.vlm.extractor import extract_missing, missing_groups, normalize_objects
from mgx.vlm.prompts import ENVIRONMENT_PROMPT, OBJECTS_PROMPT, OCR_PROMPT, SHARED_PROMPT

IMG = Path("/tmp/a.jpg")
FULL = {
    "caption": "c", "activity": "a", "fuzzy_time": "t", "fuzzy_location": "l",
    "objects": ["杯"], "environment": "e", "text_blocks": ["牌"], "all_text": "牌",
}


def _invoke(responses, calls):
    def invoke(prompt, image, model):
        calls.append((prompt, model))
        return responses.get(prompt)
    return invoke


def test_four_calls_parse_fields_and_use_models(monkeypatch):
    monkeypatch.delenv("MGX_VLM_MODEL", raising=False)
    monkeypatch.delenv("MGX_OCR_MODEL", raising=False)
    calls = []
    responses = {
        SHARED_PROMPT: {"caption": " c ", "activity": "a", "fuzzy_time": "t", "fuzzy_location": None, "reason": "x"},
        OBJECTS_PROMPT: {"objects": ["杯", "杯", None, 3, "狗"]},
        ENVIRONMENT_PROMPT: {"reason": "r", "environment": "室内餐厅"},
        OCR_PROMPT: {"text_blocks": ["牌", " ", 5], "all_text": "牌"},
    }
    out = extract_missing(IMG, {}, invoke=_invoke(responses, calls))
    assert out == {
        "caption": "c", "activity": "a", "fuzzy_time": "t", "fuzzy_location": "",
        "objects": ["杯", "狗"], "environment": "室内餐厅", "text_blocks": ["牌"], "all_text": "牌",
    }
    assert [p for p, _ in calls] == [SHARED_PROMPT, OBJECTS_PROMPT, ENVIRONMENT_PROMPT, OCR_PROMPT]
    assert [m for _, m in calls] == ["qwen3.8-max"] * 3 + ["qwen-vl-ocr"]


def test_failed_call_leaves_its_fields_absent():
    responses = {
        SHARED_PROMPT: {"caption": "c", "activity": "", "fuzzy_time": "", "fuzzy_location": ""},
        OBJECTS_PROMPT: None,
        ENVIRONMENT_PROMPT: {"environment": ""},
        OCR_PROMPT: {"text_blocks": [], "all_text": ""},
    }
    out = extract_missing(IMG, {}, invoke=_invoke(responses, []))
    assert "objects" not in out
    assert out["environment"] == "" and out["text_blocks"] == []
    assert missing_groups(out) == ["objects"]


def test_reply_without_group_keys_counts_as_failure():
    responses = {SHARED_PROMPT: {"error": "x"}}
    out = extract_missing(IMG, {}, invoke=_invoke(responses, []))
    assert "caption" not in out
    assert "shared" in missing_groups(out)


def test_partial_reply_counts_as_failure():
    responses = {SHARED_PROMPT: {"caption": "c"}, OCR_PROMPT: {"all_text": "牌"}}
    out = extract_missing(IMG, {}, invoke=_invoke(responses, []))
    assert "caption" not in out and "all_text" not in out
    assert {"shared", "ocr"} <= set(missing_groups(out))


def test_only_missing_groups_are_called():
    cached = {k: v for k, v in FULL.items() if k != "environment"}
    cached["objects"] = "杯\n碗"
    calls = []
    responses = {OBJECTS_PROMPT: {"objects": ["杯"]}, ENVIRONMENT_PROMPT: {"environment": "户外"}}
    out = extract_missing(IMG, cached, invoke=_invoke(responses, calls))
    assert [p for p, _ in calls] == [OBJECTS_PROMPT, ENVIRONMENT_PROMPT]
    assert out["objects"] == ["杯"] and out["environment"] == "户外"
    assert missing_groups(FULL) == []


def test_normalize_objects_caps_and_dedupes():
    assert normalize_objects([" 桌 ", "", None, "桌", "椅"]) == ["桌", "椅"]
    assert len(normalize_objects([str(i) for i in range(30)])) == 20
    assert normalize_objects("not a list") == []


def test_prompts_are_chinese_and_follow_spec():
    for prompt in (SHARED_PROMPT, OBJECTS_PROMPT, ENVIRONMENT_PROMPT, OCR_PROMPT):
        assert "emotion" not in prompt and "未知" not in prompt
    assert "包含动物" in OBJECTS_PROMPT and "不包含人物" in OBJECTS_PROMPT
    assert '"text_blocks"' in OCR_PROMPT and "未检测到文字" not in OCR_PROMPT
    assert '"environment"' in ENVIRONMENT_PROMPT
