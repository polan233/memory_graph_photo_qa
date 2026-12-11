import json
from pathlib import Path

import pytest

from mgx.study import view
from mgx.study.store import fold

BANNED = ("graph", "baseline", "omniquery", "knowledge_type", "method")

PANEL = {
    "method": "graph", "answer": "去过 [P1][K1]", "error": None,
    "photos": [{"photo_id": 1, "expanded": False, "in_pool": True, "matched_domains": {"main": 0.9},
                "time": {"absolute": "X"}, "location": {"full": "Y"}, "text": "t"},
               {"photo_id": 2, "expanded": True, "in_pool": False, "matched_domains": {"location": 1.0},
                "via": [{"edge": "address_edge", "from_photo_id": 1}]}],
    "knowledge": [{"id": "k1", "knowledge_type": "pattern", "title": "t", "summary": "s"}],
    "cited_photo_ids": [1], "cited_knowledge_ids": ["k1"],
}
META = {1: {"time": "2024:05:01 10:00:00", "location": "RUNDB上海"}, 2: {"time": None, "location": None}}


def test_participant_page_hides_retrieved_photo_counts():
    root = Path(__file__).resolve().parents[1] / "web" / "study"
    js = (root / "participant.js").read_text(encoding="utf-8")
    html = (root / "participant.html").read_text(encoding="utf-8")
    assert "查看全部检索照片" in js
    assert "查看全部检索照片（" not in js
    assert "photos.length" not in js
    assert "张" not in html


def test_build_display_is_blind_and_uses_run_db():
    d = view.build_display(PANEL, META, "run1")
    assert d["photos"][0] == {"photo_id": 1, "url": "/media/run1/photo/1", "thumb_url": "/media/run1/thumb/1", "time": "2024:05:01 10:00:00", "location": "RUNDB上海", "cited": True}
    assert d["photos"][1]["cited"] is False and d["knowledge_count"] == 1 and d["failed"] is False
    text = json.dumps(d, ensure_ascii=False)
    assert not any(word in text for word in BANNED)
    assert "in_pool" not in text and "matched_domains" not in text


def test_failed_panel_hides_error():
    d = view.build_display({**PANEL, "error": "baseline.db not found", "answer": ""}, META, "run1")
    assert d["failed"] is True and d["answer"] == "" and "baseline" not in json.dumps(d)


def _panel(photo_ids, answer, cited, error=None):
    return {
        "answer": answer,
        "error": error,
        "photos": [{"photo_id": pid} for pid in photo_ids],
        "knowledge": [],
        "cited_photo_ids": list(cited),
    }


def _shown_order(panel):
    shown = view.build_display(panel, {}, "run1")
    return [(photo["photo_id"], photo["cited"]) for photo in shown["photos"]]


def test_cited_photos_follow_first_mention_in_the_answer():
    panel = _panel([4, 1, 3, 2], "先 [P1] 再 [P3]", [1, 3])
    assert _shown_order(panel) == [(1, True), (3, True), (4, False), (2, False)]
    assert [photo["photo_id"] for photo in panel["photos"]] == [4, 1, 3, 2]


def test_grouped_citations_follow_first_mention():
    panel = _panel([116, 102, 110, 111], "日本 [P102, P110、P111，P116]", [102, 110, 111, 116])
    assert _shown_order(panel) == [(102, True), (110, True), (111, True), (116, True)]


def test_repeated_citation_uses_the_first_occurrence():
    panel = _panel([1, 2, 3], "[P2] 然后 [P1][P2]", [2, 1])
    assert _shown_order(panel) == [(2, True), (1, True), (3, False)]


def test_citation_missing_from_the_panel_is_ignored():
    panel = _panel([1, 2, 3], "[P9][P2][P1]", [2, 1])
    assert _shown_order(panel) == [(2, True), (1, True), (3, False)]


def test_panel_without_citations_keeps_retrieval_order():
    panel = _panel([3, 1, 2], "没有相关照片", [])
    assert _shown_order(panel) == [(3, False), (1, False), (2, False)]


def test_failed_panel_keeps_retrieval_order():
    panel = _panel([1, 2, 3], "[P3][P1]", [3, 1], error="boom")
    shown = view.build_display(panel, {}, "run1")
    assert shown["failed"] is True and shown["answer"] == ""
    assert [(photo["photo_id"], photo["cited"]) for photo in shown["photos"]] == [(1, True), (2, False), (3, True)]


def test_uncited_photos_keep_retrieval_order_after_citations():
    panel = _panel([5, 1, 4, 2, 3], "提到 [P2]，也提到 [P1]", [2, 1])
    assert _shown_order(panel) == [(2, True), (1, True), (5, False), (4, False), (3, False)]


def _events():
    disp = view.build_display(PANEL, META, "run1")
    return [
        {"seq": 1, "ts": "t1", "type": "session_created", "session_id": "P01-20261111-090000", "participant_id": "P01", "note": "", "run_id": "run1", "seed": 1},
        {"seq": 2, "ts": "t2", "type": "session_started"},
        {"seq": 3, "ts": "t3", "type": "question_submitted", "turn": 1, "question": "q"},
        {"seq": 4, "ts": "t4", "type": "answer_shown", "turn": 1, "answer_index": 0,
         "slots": {"left": "baseline", "right": "graph"}, "methods": {"graph": PANEL, "baseline": PANEL},
         "display": {"left": disp, "right": disp}},
        {"seq": 5, "ts": "t5", "type": "rating_changed", "turn": 1, "field": "upa", "slot": "right", "value": 5},
        {"seq": 6, "ts": "t6", "type": "rating_changed", "turn": 1, "field": "preference", "slot": None, "value": "left"},
    ]


def test_participant_view_maps_to_labels_and_is_blind():
    v = view.participant_view(fold(_events()))
    cur = v["current"]
    assert cur["status"] == "answered" and set(cur["panels"]) == {"A", "B"}
    assert cur["draft"]["B"]["upa"] == 5 and cur["draft"]["preference"] == "A"
    assert v["completed"] == 0 and v["skipped"] == 0
    dumped = json.dumps(v, ensure_ascii=False)
    assert not any(word in dumped for word in BANNED)
    assert "in_pool" not in dumped and "matched_domains" not in dumped


def test_photo_meta_reads_run_db(tmp_path):
    from mgx.photo_io.db import connect_run_db, upsert_photo

    db = tmp_path / "run.db"
    conn = connect_run_db(db)
    upsert_photo(conn, photo_id=1, path="/x/p1.jpg", jpeg_path=None, exif_time="2024:05:01 10:00:00",
                 address_full="上海市", address_nearest_poi=None, embedding_json=None)
    conn.commit()
    conn.close()
    meta = view.photo_meta(db, [1, 7])
    assert meta == {1: {"time": "2024:05:01 10:00:00", "location": "上海市"}, 7: None}
    assert view.photo_meta(tmp_path / "missing.db", [1]) == {1: None}


def test_parse_rating_and_ratings():
    assert view.parse_rating("upa", "A", 3) == ("upa", "left", 3)
    assert view.parse_rating("preference", None, "B") == ("preference", None, "right")
    assert view.parse_rating("comment", None, "  ok ") == ("comment", None, "ok")
    for bad in (("upa", "C", 3), ("upc", "A", 6), ("upa", "A", "3"), ("preference", None, "left"), ("x", None, 1)):
        with pytest.raises(ValueError):
            view.parse_rating(*bad)
    full = {"A": {"upa": 4, "upc": 3}, "B": {"upa": 2, "upc": 5}, "preference": "tie"}
    assert view.parse_ratings(full) == {"left": {"upa": 4, "upc": 3}, "right": {"upa": 2, "upc": 5}, "preference": "tie", "comment": ""}
    with pytest.raises(ValueError):
        view.parse_ratings({"A": {"upa": 4}, "B": {"upa": 2, "upc": 5}, "preference": "tie"})


def test_parse_rating_rejects_bools_and_long_comment():
    with pytest.raises(ValueError):
        view.parse_rating("upa", "A", True)
    with pytest.raises(ValueError):
        view.parse_rating("comment", None, "x" * 2001)


def test_participant_view_counts_and_asking_panels():
    events = _events() + [
        {"seq": 7, "ts": "t7", "type": "turn_submitted", "turn": 1, "rate_ms": 1, "ratings": {}},
        {"seq": 8, "ts": "t8", "type": "question_submitted", "turn": 2, "question": "q2"},
        {"seq": 9, "ts": "t9", "type": "answer_shown", "turn": 2, "answer_index": 1, "slots": {}, "display": {}},
        {"seq": 10, "ts": "t10", "type": "turn_skipped", "turn": 2, "reason": "typo", "note": ""},
        {"seq": 11, "ts": "t11", "type": "question_submitted", "turn": 3, "question": "q3"},
    ]
    v = view.participant_view(fold(events))
    assert v["completed"] == 1 and v["skipped"] == 1
    assert v["current"]["status"] == "asking" and v["current"]["panels"] is None
