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
    assert "扁平的一级条目" in prompt
    assert "一条一件事、一行说完" in prompt
    assert "同一件事发生在不同时间的照片也要考虑进去" in prompt
    assert "每个编号单独一个方括号" in prompt
    assert "[P12][P15]" in prompt
    assert "不要写成 [P12, P15]" in prompt
    assert "优先引用照片" in prompt
    assert "不要写「人物#数字」" in prompt
    assert "一位常一起出现的朋友" in prompt
    assert "几位同伴" in prompt
    assert "严格限定在所问范围" in prompt
    assert "证据不足就明说不确定" in prompt
    assert "简单的是非或单一事实问题仍然简短" in prompt
    assert "简短条目" in prompt
    assert "简单问题最多 500 字" in prompt
    assert "复杂聚合、对比或盘点问题最多 1000 字" in prompt
    assert "特别复杂时可略长以保证完整" in prompt
    assert "不要寒暄和收尾总结" in prompt
    assert "150 字" not in prompt


def test_build_prompt_marks_empty_evidence():
    assert build_prompt("q", [], []).count("（无）") == 3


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


def test_build_prompt_groups_retrieval_domains_without_duplicating_details():
    photos = [
        {**PHOTOS[0], "matched_domains": {"time_range": 1.0, "main": 0.6}},
        {**PHOTOS[1], "matched_domains": {}, "expanded": True},
    ]
    prompt = build_prompt("2024年3月1日做了什么", photos, [])
    assert "EXIF日期匹配：P1" in prompt
    assert "主查询语义匹配：P1" in prompt
    assert "图谱扩展：P4" in prompt
    assert prompt.count("[P1] 2024-03-01T10:00:00 | 中国上海市 | 喝咖啡") == 1
    assert prompt.count("[P4] 时间未知 | 地点未知 | 朋友聚会") == 1


def test_answer_question_sends_every_photo_batch_and_merges_every_partial():
    photos = [
        {
            "photo_id": pid,
            "time": f"2024-03-{pid:02d}T10:00:00",
            "location": "上海",
            "text": f"活动{pid}",
            "matched_domains": {"main": 0.8},
            "expanded": False,
        }
        for pid in range(1, 6)
    ]
    prompts = []

    def fake(prompt, images):
        prompts.append(prompt)
        if "分批检索结果" in prompt:
            return "汇总 [P1][P2][P3][P4][P5][K2]"
        return f"PARTIAL-{len(prompts)}"

    out = answer_question("做了什么", {"photos": photos, "knowledge": KNOWLEDGE}, generate=fake, batch_size=2)
    assert len(prompts) == 4
    assert out["candidate_photo_count"] == 5
    assert out["prompt_batch_count"] == 3
    assert out["prompt_batches"] == [[1, 2], [3, 4], [5]]
    assert out["batch_raw_replies"] == ["PARTIAL-1", "PARTIAL-2", "PARTIAL-3"]
    for marker in ("PARTIAL-1", "PARTIAL-2", "PARTIAL-3", "[K2] 爱聚会：周末聚会"):
        assert marker in prompts[-1]
    for pid in range(1, 6):
        detail = f"[P{pid}] 2024-03-{pid:02d}T10:00:00 | 上海 | 活动{pid}"
        assert sum(prompt.count(detail) for prompt in prompts[:3]) == 1
    assert out["cited_photo_ids"] == [1, 2, 3, 4, 5]
    assert out["cited_knowledge_ids"] == ["kb"]


def test_answer_question_stops_when_one_photo_batch_fails(monkeypatch):
    monkeypatch.setenv("MGX_ASK_ANSWER_BATCH_CONCURRENCY", "1")
    photos = [{**PHOTOS[0], "photo_id": pid} for pid in range(1, 4)]
    prompts = []

    def fake(prompt, images):
        prompts.append(prompt)
        return None if len(prompts) == 2 else "ok"

    with pytest.raises(RuntimeError, match="batch 2"):
        answer_question("q", {"photos": photos, "knowledge": []}, generate=fake, batch_size=1)
    assert len(prompts) == 2


@pytest.mark.parametrize("count", [25, 49, 80])
@pytest.mark.parametrize("batch_size", [3, 8, 24])
def test_photo_batches_preserve_complete_candidate_and_citation_sets(count, batch_size):
    photos = [
        {
            "photo_id": pid,
            "time": "2024-03-01T10:00:00",
            "location": "上海",
            "text": f"活动{pid}",
            "matched_domains": {"main": 0.8},
            "expanded": False,
        }
        for pid in range(1, count + 1)
    ]
    ids = list(range(1, count + 1))
    partials = []

    def fake(prompt, images):
        if "分批检索结果" in prompt:
            for marker in partials:
                assert marker in prompt
            return " ".join(f"[P{pid}]" for pid in ids)
        marker = f"PARTIAL-{len(partials) + 1}"
        partials.append(marker)
        return marker

    out = answer_question("做了什么", {"photos": photos, "knowledge": []}, generate=fake, batch_size=batch_size)
    flattened = [pid for batch in out["prompt_batches"] for pid in batch]
    assert flattened == ids
    assert len(flattened) == len(set(flattened)) == count
    assert out["candidate_photo_count"] == count
    assert out["prompt_batch_count"] == (count + batch_size - 1) // batch_size
    assert out["cited_photo_ids"] == ids
    for pid in ids:
        detail = f"[P{pid}] 2024-03-01T10:00:00 | 上海 | 活动{pid}"
        assert sum(prompt.count(detail) for prompt in out["batch_prompts"]) == 1


def test_source_question_includes_existing_ocr_text():
    photo = {**PHOTOS[0], "matched_domains": {"main": 0.8}, "ocr": "游泳池\n33\n补票\n5"}
    prompt = build_prompt("累计游泳33次怎么看出来？", [photo], [])
    assert "OCR：游泳池 / 33 / 补票 / 5" in prompt


def test_visual_question_does_not_expand_unneeded_ocr():
    photo = {**PHOTOS[0], "matched_domains": {"main": 0.8}, "ocr": "无关长文本"}
    prompt = build_prompt("照片里喝的是什么？", [photo], [])
    assert "无关长文本" not in prompt


def test_photo_range_citations_expand_to_valid_evidence_ids():
    photos = [{"photo_id": pid} for pid in (916, 918, 922)]
    assert parse_citations("见[P916]-[P922]", photos, [])[0] == [916, 918, 922]


def test_answer_expands_photo_ranges_for_frontend_chips():
    photos = [{**PHOTOS[0], "photo_id": pid} for pid in (916, 918, 922)]
    out = answer_question("q", {"photos": photos, "knowledge": []}, generate=lambda p, i: "见[P916]-[P922]")
    assert "[P916][P918][P922]" in out["answer"]
    assert "[P916]-[P922]" not in out["answer"]
    assert out["cited_photo_ids"] == [916, 918, 922]


@pytest.mark.parametrize("question", ["这个结论的来源是什么？", "游泳的次数是多少？", "累计数据依据是什么？"])
def test_source_and_count_question_variants_include_ocr(question):
    photo = {**PHOTOS[0], "matched_domains": {"main": 0.8}, "ocr": "游泳池\n33"}
    assert "OCR：游泳池 / 33" in build_prompt(question, [photo], [])


def test_photo_batches_overlap_and_keep_input_order(monkeypatch):
    import re
    import threading
    import time

    monkeypatch.delenv("MGX_ASK_ANSWER_BATCH_CONCURRENCY", raising=False)
    photos = [{**PHOTOS[0], "photo_id": pid} for pid in range(1, 5)]
    lock = threading.Lock()
    active = 0
    max_active = 0

    def fake(prompt, images):
        nonlocal active, max_active
        if "分批检索结果" in prompt:
            return "done"
        index = int(re.search(r"第 (\d+)/4 批", prompt).group(1))
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return f"PARTIAL-{index}"

    out = answer_question("q", {"photos": photos, "knowledge": []}, generate=fake, batch_size=1)
    assert max_active == 2
    assert out["batch_raw_replies"] == ["PARTIAL-1", "PARTIAL-2", "PARTIAL-3", "PARTIAL-4"]
    assert out["answer_batch_concurrency"] == 2


def test_compact_photo_range_citation_expands():
    photos = [{"photo_id": pid} for pid in (994, 1000, 1006)]
    assert parse_citations("见[P994-P1006]", photos, [])[0] == [994, 1000, 1006]
