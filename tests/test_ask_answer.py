import base64
import io

import pytest
from PIL import Image

from mgx.ask.answer import answer_question, build_prompt, image_data_url, parse_citations


PHOTOS = [
    {"photo_id": 1, "image_path": "", "time": "2024-03-01T10:00:00", "location": "中国上海市", "text": "喝咖啡"},
    {"photo_id": 4, "image_path": "", "time": "", "location": "", "text": "朋友聚会"},
]
KNOWLEDGE = [{"id": "ka", "title": "常去咖啡馆", "summary": "用户常喝咖啡"}, {"id": "kb", "title": "爱聚会", "summary": "周末聚会"}]


def test_image_data_url_shrinks_long_side(tmp_path):
    path = tmp_path / "big.png"
    Image.new("RGB", (2000, 1000), (10, 20, 30)).save(path)
    url = image_data_url(path)
    assert url.startswith("data:image/jpeg;base64,")
    img = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert img.size == (1024, 512)


def test_build_prompt_lists_photos_and_knowledge():
    prompt = build_prompt("我喝过咖啡吗", PHOTOS, KNOWLEDGE, [True, False])
    assert "[P1] 2024-03-01T10:00:00 | 中国上海市 | 喝咖啡" in prompt
    assert "[P4]（无图像） 时间未知 | 地点未知 | 朋友聚会" in prompt
    assert "[K2] 爱聚会：周末聚会" in prompt
    assert prompt.rstrip().endswith("问题：我喝过咖啡吗")


def test_build_prompt_marks_empty_evidence():
    assert build_prompt("q", [], [], []).count("（无）") == 2


def test_parse_citations_keeps_only_passed_evidence():
    assert parse_citations("见 [P1][P9][P1]，参考 [K2][K7]", PHOTOS, KNOWLEDGE) == ([1], ["kb"])


def test_answer_question_sends_existing_images(tmp_path):
    path = tmp_path / "p1.jpg"
    Image.new("RGB", (32, 32)).save(path)
    photos = [{**PHOTOS[0], "image_path": str(path)}, PHOTOS[1]]
    sent = {}

    def fake(prompt, images):
        sent.update(prompt=prompt, images=images)
        return " 喝过 [P1] [K1] "

    out = answer_question("我喝过咖啡吗", {"photos": photos, "knowledge": KNOWLEDGE}, generate=fake)
    assert out == {"answer": "喝过 [P1] [K1]", "cited_photo_ids": [1], "cited_knowledge_ids": ["ka"]}
    assert len(sent["images"]) == 1
    assert "[P4]（无图像）" in sent["prompt"]


def test_answer_question_raises_when_model_fails():
    with pytest.raises(RuntimeError, match="answer model call failed"):
        answer_question("q", {"photos": [], "knowledge": []}, generate=lambda p, i: None)
