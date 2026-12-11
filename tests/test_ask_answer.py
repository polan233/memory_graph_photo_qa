import pytest

from mgx.ask.answer import (
    answer_question, ask_answer_model, build_prompt, default_generate, hide_person_labels, parse_citations,
)


PHOTOS = [
    {"photo_id": 1, "image_path": "", "time": "2024-03-01T10:00:00", "location": "中国上海市", "text": "喝咖啡"},
    {"photo_id": 4, "image_path": "", "time": "", "location": "", "text": "朋友聚会"},
]
KNOWLEDGE = [{"id": "ka", "title": "常去咖啡馆", "summary": "用户常喝咖啡"}, {"id": "kb", "title": "爱聚会", "summary": "周末聚会"}]


def test_build_prompt_lists_photos_and_knowledge():
    prompt = build_prompt("我喝过咖啡吗", PHOTOS, KNOWLEDGE)
    assert "[P1] 2024-03-01T10:00:00 | 中国上海市 | 喝咖啡" in prompt
    assert "[P4] 时间未知 | 地点未知 | 朋友聚会" in prompt
    assert "没有附带图像" in prompt
    assert "（无图像）" not in prompt
    assert "[K2] 爱聚会：周末聚会" in prompt
    assert prompt.rstrip().endswith("问题：我喝过咖啡吗")
    assert "先用一段话说结论" in prompt
    assert "与问题相关的记忆尽量说全" in prompt
    assert "逐一列出每一次或每一项" in prompt
    assert "同一件事发生在不同时间的照片也要考虑进去" in prompt
    assert "每个编号单独一个方括号" in prompt
    assert "[P12][P15]" in prompt
    assert "不要写成 [P12, P15]" in prompt
    assert "能用照片佐证的尽量引用照片" in prompt
    assert "不要写「人物#数字」" in prompt
    assert "一位常一起出现的朋友" in prompt
    assert "几位同伴" in prompt
    assert "与问题无关的照片和知识不写、不引用" in prompt
    assert "证据不足就明说不确定" in prompt
    assert "简单的是非或单一事实问题仍然简短" in prompt
    assert "简短的条目列表" in prompt
    assert "全文一般不超过 500 字" in prompt
    assert "不要寒暄和收尾总结" in prompt
    assert "150 字" not in prompt


def test_build_prompt_marks_empty_evidence():
    assert build_prompt("q", [], []).count("（无）") == 2


def test_parse_citations_keeps_only_passed_evidence():
    assert parse_citations("见 [P1][P9][P1]，参考 [K2][K7]", PHOTOS, KNOWLEDGE) == ([1], ["kb"])


def test_parse_citations_reads_grouped_ids_in_first_seen_order():
    photos = [{"photo_id": pid} for pid in (1, 2, 102, 110, 111, 116)]
    knowledge = [{"id": "k1"}, {"id": "k2"}, {"id": "k3"}, {"id": "k4"}]
    assert parse_citations("[P1]", photos, knowledge) == ([1], [])
    assert parse_citations("[P1][P2]", photos, knowledge) == ([1, 2], [])
    assert parse_citations("[P102, P110, P111, P116]", photos, knowledge) == ([102, 110, 111, 116], [])
    assert parse_citations("[P1，P2]", photos, knowledge) == ([1, 2], [])
    assert parse_citations("[P1、P2]", photos, knowledge) == ([1, 2], [])
    assert parse_citations("[ P1 , P2 ]", photos, knowledge) == ([1, 2], [])
    assert parse_citations("[K1, K3, K4]", photos, knowledge) == ([], ["k1", "k3", "k4"])
    assert parse_citations("[K1，K2]", photos, knowledge) == ([], ["k1", "k2"])
    assert parse_citations("[K1、K2]", photos, knowledge) == ([], ["k1", "k2"])
    assert parse_citations("先 [K2] 再 [P116, P102, P116] 后 [P1][K2]", photos, knowledge) == (
        [116, 102, 1], ["k2"],
    )
    assert parse_citations("[P1, 其他]", photos, knowledge) == ([], [])


def test_answer_model_defaults_to_flash_without_thinking(monkeypatch):
    monkeypatch.delenv("MGX_ASK_ANSWER_MODEL", raising=False)
    assert ask_answer_model() == "qwen3.8-flash"
    seen = {}

    class Engine:
        def __init__(self, model_name, enable_thinking=None, max_retries=2):
            seen["model"] = model_name
            seen["thinking"] = enable_thinking

    monkeypatch.setattr("mgx.ask.answer.QwenEngine", Engine)
    monkeypatch.setattr("mgx.ask.answer.invoke_text_with_backoff", lambda engine, prompt, image=None, **kwargs: "ok")
    assert default_generate("p", []) == "ok"
    assert seen == {"model": "qwen3.8-flash", "thinking": False}
    monkeypatch.setenv("MGX_ASK_ANSWER_MODEL", "answer-x")
    assert ask_answer_model() == "answer-x"


def test_answer_question_sends_text_only():
    sent = {}

    def fake(prompt, images):
        sent.update(prompt=prompt, images=images)
        return " 喝过 [P1] [K1] "

    photos = [{**PHOTOS[0], "image_path": "/tmp/does-not-matter.jpg"}, PHOTOS[1]]
    out = answer_question("我喝过咖啡吗", {"photos": photos, "knowledge": KNOWLEDGE}, generate=fake)
    assert out["answer"] == "喝过 [P1] [K1]"
    assert out["cited_photo_ids"] == [1]
    assert out["cited_knowledge_ids"] == ["ka"]
    assert out["raw_reply"] == " 喝过 [P1] [K1] "
    assert out["prompt"] == sent["prompt"]
    assert out["model"] == ask_answer_model()
    assert sent["images"] == []
    assert "[P1] 2024-03-01T10:00:00 | 中国上海市 | 喝咖啡" in sent["prompt"]


def test_hide_person_labels_replaces_cluster_numbers():
    assert hide_person_labels("人物#4") == "一位常一起出现的人"
    assert hide_person_labels("人物#4、#5、#6、#7") == "几位常一起出现的人"
    assert hide_person_labels("人物#5、#6") == "几位常一起出现的人"
    assert hide_person_labels("人物#4 至 #7") == "几位常一起出现的人"
    assert hide_person_labels("人物#8至#6") == "几位常一起出现的人"
    assert hide_person_labels("与人物#1（伴侣/情侣）同行") == "与一位常一起出现的人（伴侣/情侣）同行"
    assert hide_person_labels("人物#4和人物#5") == "一位常一起出现的人和一位常一起出现的人"
    assert hide_person_labels("没有编号，#5、#6 也不动") == "没有编号，#5、#6 也不动"


def test_answer_hides_person_labels_but_keeps_raw_reply():
    reply = " 和人物#4、#5、#6一起 [P1, P4] "
    out = answer_question("和谁一起", {"photos": PHOTOS, "knowledge": KNOWLEDGE}, generate=lambda p, i: reply)
    assert out["raw_reply"] == reply
    assert out["answer"] == "和几位常一起出现的人一起 [P1, P4]"
    assert "人物#" not in out["answer"]
    assert out["cited_photo_ids"] == [1, 4]


def test_answer_question_raises_when_model_fails():
    with pytest.raises(RuntimeError, match="answer model call failed"):
        answer_question("q", {"photos": [], "knowledge": []}, generate=lambda p, i: None)
