import csv
import io
from pathlib import Path

from mgx.api.app import create_app
from mgx.study import knowledge_store, store
from knowledge_factory import fill_omnis, hours, write_run

BANNED = (
    "pattern", "omniquery", "source", "knowledge_type", "subtype",
    "graph", "baseline", "stable", "contextual", "evolving", "knowledge_id",
)
ROOT = Path(__file__).resolve().parents[1]


def _blind(resp):
    if (resp.mimetype or "").startswith("application/json"):
        text = resp.get_data(as_text=True)
        found = [word for word in BANNED if word in text]
        assert not found, (found, text)
    return resp


def _client(tmp_path):
    app = create_app(data_root=tmp_path)
    app.config["TESTING"] = True
    return app.test_client()


def _ready(tmp_path):
    patterns = []
    for source, mark in (("stable", "甲"), ("contextual", "乙"), ("evolving", "丙")):
        for index in range(1, 5):
            summary = f"句子{mark}{index}，记一次出门"
            if source == "stable" and index == 1:
                summary = "人物#4、#5常一起吃饭"
            patterns.append({"id": f"{mark}{index}", "source": source, "summary": summary})
    photos = hours(12)
    omnis = [
        {"id": f"om{index}", "summary": f"第{index}天出门散步", "memory_ids": [str(index)]}
        for index in range(1, 13)
    ]
    persons = [
        {"id": "c4", "label": "人物#4", "source_ids": ["a", "b", "c"]},
        {"id": "c5", "label": "人物#5", "source_ids": ["d"]},
    ]
    faces = [
        {"unit_id": 1, "photo_id": 1, "source_id": "a", "bbox": [10, 10, 40, 50]},
        {"unit_id": 2, "photo_id": 2, "source_id": "b", "bbox": [12, 12, 36, 48]},
        {"unit_id": 3, "photo_id": 3, "source_id": "c", "bbox": [8, 8, 30, 40]},
        {"unit_id": 4, "photo_id": 4, "source_id": "d", "bbox": [10, 10, 28, 36]},
    ]
    return write_run(tmp_path, patterns=patterns, omnis=omnis, photos=photos, persons=persons, faces=faces)


def test_participant_files_hide_method_words():
    for name in ("web/study/knowledge.html", "web/study/knowledge.js"):
        text = (ROOT / name).read_text(encoding="utf-8")
        found = [word for word in BANNED if word in text]
        assert not found, (name, found)


def test_short_pool_is_400(tmp_path):
    write_run(
        tmp_path,
        patterns=[{"id": "only", "source": "stable", "summary": "只有一句"}],
        omnis=fill_omnis(12),
        photos=hours(12),
        run_id="rshort",
    )
    client = _client(tmp_path)
    resp = client.post(
        "/api/study/knowledge/sessions",
        json={"run_id": "rshort", "participant_id": "P01", "note": ""},
    )
    assert resp.status_code == 400
    assert "12" in resp.get_json()["error"]
    assert knowledge_store.list_session_ids(tmp_path) == []


def test_flow_is_blind_and_leaves_qa_sessions_alone(tmp_path):
    run_id = _ready(tmp_path)
    client = _client(tmp_path)
    qa = store.create_session(run_id, "P01", "", phase="free", data_root=tmp_path)
    qa_before = store.session_path(qa, tmp_path).read_bytes()

    opened = _blind(client.get(
        "/api/study/knowledge/open-qa",
        query_string={"run_id": run_id, "participant_id": "P01"},
    ))
    assert opened.get_json()["open_qa_session_ids"] == [qa]
    assert client.get("/api/study/knowledge/open-qa").status_code == 400
    assert client.post(
        "/api/study/sessions",
        json={"run_id": run_id, "participant_id": "P03", "note": "", "phase": "knowledge"},
    ).status_code == 400
    assert client.post(
        "/api/study/knowledge/sessions",
        json={"run_id": run_id, "participant_id": "a b", "note": ""},
    ).status_code == 400

    created = _blind(client.post(
        "/api/study/knowledge/sessions",
        json={"run_id": run_id, "participant_id": "P01", "note": "", "seed": 7},
    ))
    assert created.status_code == 201
    body = created.get_json()
    assert body["open_qa_session_ids"] == [qa]
    kid = body["session_id"]
    base = f"/api/study/knowledge/sessions/{kid}"

    _blind(client.get("/api/study/rubric"))
    view = _blind(client.get(f"{base}/view")).get_json()
    assert view["step"] == "intro" and view["total"] == 24
    assert client.post(f"{base}/rating", json={"order": 1, "score": 3}).status_code == 409
    assert client.post(f"{base}/names", json={"names": []}).status_code == 409
    assert client.get("/api/study/knowledge/sessions/missing-20260101-000000/view").status_code == 404
    assert client.get("/api/study/knowledge/sessions/not-valid/view").status_code == 404
    assert client.post(f"/api/study/sessions/{kid}/questions", json={"question": "你好"}).status_code == 404
    assert client.post(f"/api/study/sessions/{qa}/questions", json={"question": "你好"}).status_code == 409

    started = _blind(client.post(f"{base}/start", json={})).get_json()
    assert started["step"] == "naming" and len(started["persons"]) == 2
    face = client.get(started["persons"][0]["faces"][0])
    assert face.status_code == 200 and face.mimetype == "image/jpeg" and face.data[:2] == b"\xff\xd8"
    assert client.post(f"{base}/rating", json={"order": 1, "score": 3}).status_code == 409
    assert client.post(
        f"{base}/names", json={"names": [{"p": 1, "name": "一二三四五六七八九十一二三四五六七"}]},
    ).status_code == 400

    named = _blind(client.post(
        f"{base}/names", json={"names": [{"p": 1, "name": "小李"}]},
    )).get_json()
    assert named["step"] == "rating"
    meal = next(item for item in named["items"] if "吃饭" in item["text"])
    assert meal["text"] == "小李、某位常出现的人常一起吃饭"
    joined = "".join(item["text"] for item in named["items"])
    assert "人物#" not in joined
    _blind_text = joined
    assert not any(word in _blind_text for word in BANNED)
    assert client.post(f"{base}/names", json={"names": []}).status_code == 409
    assert client.post(f"{base}/rating", json={"order": meal["order"], "score": 9}).status_code == 400
    assert client.post(f"{base}/rating", json={"order": meal["order"], "score": True}).status_code == 400
    assert client.post(f"{base}/submit", json={}).status_code == 400

    orders = [item["order"] for item in named["items"]]
    for order in orders:
        _blind(client.post(f"{base}/shown", json={"order": order}))
        _blind(client.post(f"{base}/rating", json={"order": order, "score": 4}))
    changed = _blind(client.post(f"{base}/rating", json={"order": orders[0], "score": 5})).get_json()
    assert next(item["score"] for item in changed["items"] if item["order"] == orders[0]) == 5
    _blind(client.post(f"{base}/shown", json={"order": orders[0]}))
    done = _blind(client.post(f"{base}/submit", json={})).get_json()
    assert done["step"] == "done" and done["submitted"] is True and done["items"] == []
    assert client.post(f"{base}/submit", json={}).status_code == 409
    assert client.post(f"{base}/end", json={}).status_code == 409

    events = knowledge_store.read_events(kid, data_root=tmp_path)
    assert [event["type"] for event in events if event["type"] in (
        "session_created", "persons_named", "ratings_submitted", "session_ended",
    )] == ["session_created", "persons_named", "ratings_submitted", "session_ended"]
    assert events[0]["seed"] == 7 and events[0]["phase"] == "knowledge"
    assert events[-1]["by"] == "participant"
    scores = {row["order"]: row["score"] for row in events[-2]["scores"]}
    assert scores[orders[0]] == 5 and set(scores) == set(orders)

    table = client.get(f"{base}/ratings.csv").get_data().decode("utf-8-sig")
    parsed = list(csv.reader(io.StringIO(table)))
    assert parsed[0] == [
        "participant_id", "session_id", "run_id", "order", "knowledge_id", "source",
        "subtype", "time_quartile", "display_text", "original_text", "score", "rate_ms", "rated_at",
    ]
    assert len(parsed) == 25
    meal_row = next(row for row in parsed[1:] if "吃饭" in row[8])
    assert meal_row[5] == "pattern" and meal_row[8].startswith("小李")

    listed = client.get("/api/study/sessions").get_json()["sessions"]
    assert [row["session_id"] for row in listed] == [qa]
    klisted = client.get("/api/study/knowledge/sessions").get_json()["sessions"]
    assert klisted[0]["session_id"] == kid and klisted[0]["submitted"] is True
    qa_state = store.fold(store.read_events(qa, data_root=tmp_path))
    assert qa_state["phase"] == "free" and qa_state["turns"] == []
    assert store.session_path(qa, tmp_path).read_bytes() == qa_before
    assert not (tmp_path / "study_sessions" / f"{kid}.jsonl").exists()
