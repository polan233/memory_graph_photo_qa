from mgx.baseline.info_extractor import extract_photo_info
from mgx.baseline.info_prompts import (
    EXTRACT_ACTIVITY_PROMPT,
    EXTRACT_CAPTION_PROMPT,
    EXTRACT_EMOTION_PROMPT,
    EXTRACT_ENVIRONMENT_PROMPT,
    EXTRACT_FUZZY_TIME_LOCATION_PROMPT,
    EXTRACT_OBJECTS_PROMPT,
    EXTRACT_TEXT_OCR_PROMPT,
)


def test_extract_photo_info_merges_field_calls():
    calls = []
    responses = [
        {"json": {"objects": ["学位服", "眼镜"]}},
        {"json": {"environment": "操场"}},
        {"json": {"activity": "毕业合影"}},
        {"json": {"emotion": "高兴"}},
        {"json": {"caption": "毕业生合影"}},
        {"json": {"text_blocks": ["2022"], "all_text": "2022"}},
        {"json": {"fuzzy_time": "白天", "fuzzy_location": "校园"}},
    ]

    def invoke(prompt, image, model_name):
        calls.append((prompt, image, model_name))
        return responses[len(calls) - 1]

    info = extract_photo_info("/tmp/a.jpg", invoke=invoke)
    assert info["objects"] == "学位服\n眼镜"
    assert info["environment"] == "操场"
    assert info["activity"] == "毕业合影"
    assert info["emotion"] == "高兴"
    assert info["caption"] == "毕业生合影"
    assert info["all_text"] == "2022"
    assert info["fuzzy_time"] == "白天"
    assert info["fuzzy_location"] == "校园"
    assert "theme_tags" not in info
    assert "reason" not in info
    assert [prompt for prompt, _, _ in calls] == [
        EXTRACT_OBJECTS_PROMPT,
        EXTRACT_ENVIRONMENT_PROMPT,
        EXTRACT_ACTIVITY_PROMPT,
        EXTRACT_EMOTION_PROMPT,
        EXTRACT_CAPTION_PROMPT,
        EXTRACT_TEXT_OCR_PROMPT,
        EXTRACT_FUZZY_TIME_LOCATION_PROMPT,
    ]
    assert [image for _, image, _ in calls] == ["/tmp/a.jpg"] * 7
    model_names = [name for _, _, name in calls]
    assert model_names == ["qwen-vl-plus"] * 5 + ["qwen-vl-ocr", "qwen-vl-plus"]
    assert any(name == "qwen-vl-ocr" for name in model_names)
    assert any(name == "qwen-vl-plus" for name in model_names)


def test_extract_photo_info_fills_missing_json_fields():
    def invoke(prompt, image, model_name):
        return {"json": {}}

    info = extract_photo_info("/tmp/a.jpg", invoke=invoke)
    assert info == {
        "objects": "",
        "environment": "",
        "activity": "",
        "emotion": "",
        "caption": "",
        "text_blocks": [],
        "all_text": "",
        "fuzzy_time": "",
        "fuzzy_location": "",
    }


def test_objects_join_keeps_only_strings():
    def invoke(prompt, image, model_name):
        return {"json": {"objects": ["树", None, 3, "花"]}} if prompt == EXTRACT_OBJECTS_PROMPT else {"json": {}}

    assert extract_photo_info("/tmp/a.jpg", invoke=invoke)["objects"] == "树\n花"
