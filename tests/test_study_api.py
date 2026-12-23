import io
import json
import zipfile

import pytest

from mgx.api.app import create_app
from mgx.photo_io.db import connect_run_db, upsert_photo
from mgx.photo_io.manifest import run_dir
from mgx.study import store

BANNED = ("graph", "baseline", "omniquery", "knowledge_type", "method")
PLAN = {"main_query": "在上海喝咖啡", "fields": {"location": "上海"}}


@pytest.fixture
def client(ask_run, monkeypatch):
    run_id, root = ask_run
    monkeypatch.setattr("mgx.ask.plan.QwenEngine", lambda **kw: None)
    monkeypatch.setattr("mgx.ask.plan.invoke_json_with_backoff", lambda engine, prompt: PLAN)
    monkeypatch.setattr("mgx.ask.answer.default_generate", lambda prompt, images: "上海 [P1][K1]")
    conn = connect_run_db(run_dir(run_id, data_root=root) / "run.db")
    for pid in (1, 2, 3):
        upsert_photo(conn, photo_id=pid, path=f"/x/p{pid}.jpg", jpeg_path=None, exif_time=f"2024:05:0{pid} 10:00:00",
                     address_full=f"RUNDB地址{pid}", address_nearest_poi=None, embedding_json=None)
    conn.commit()
    conn.close()
    app = create_app(data_root=root)
    app.config["TESTING"] = True
    return app.test_client(), run_id, root


def _blind(resp):
    text = resp.get_data(as_text=True)
    assert not any(word in text for word in BANNED), text
    assert "in_pool" not in text and "matched_domains" not in text, text
    return resp.get_json()


def _new(c, run_id, pid="P01", phase="free"):
    resp = c.post(
        "/api/study/sessions",
        json={"run_id": run_id, "participant_id": pid, "note": "", "phase": phase},
    )
    assert resp.status_code == 201
    return resp.get_json()["session_id"]


def test_full_participant_flow_is_blind(client):
    c, run_id, root = client
    sid = _new(c, run_id)
    base = f"/api/study/sessions/{sid}"
    assert c.post(f"{base}/questions", json={"question": "咖啡"}).status_code == 409
    _blind(c.get("/api/study/rubric"))
    started = _blind(c.post(f"{base}/start"))
    v = _blind(c.post(f"{base}/questions", json={"question": "我在上海喝过咖啡吗"}))
    assert '"phase"' not in json.dumps(started) and '"phase"' not in json.dumps(v)
    cur = v["current"]
    assert cur["turn"] == 1 and cur["status"] == "answered"
    photo = cur["panels"]["A"]["photos"][0]
    assert photo["time"].startswith("2024:05:0") and photo["location"].startswith("RUNDB地址")
    assert c.post(f"{base}/questions", json={"question": "再问"}).status_code == 409
    _blind(c.post(f"{base}/ui", json={"turn": 1, "action": "open_photo", "slot": "A", "ref": "P1"}))
    _blind(c.post(f"{base}/rating", json={"turn": 1, "field": "upa", "slot": "A", "value": 4}))
    assert c.post(f"{base}/rating", json={"turn": 1, "field": "upa", "slot": "A", "value": 9}).status_code == 400
    assert c.post(f"{base}/submit", json={"turn": 1, "ratings": {"A": {"upa": 4}}}).status_code == 400
    ratings = {"A": {"upa": 4, "upc": 3}, "B": {"upa": 2, "upc": 2}, "preference": "A", "comment": ""}
    v = _blind(c.post(f"{base}/submit", json={"turn": 1, "ratings": ratings}))
    assert v["completed"] == 1 and v["current"] is None
    assert c.post(f"{base}/rating", json={"turn": 1, "field": "upa", "slot": "A", "value": 1}).status_code == 409
    _blind(c.post(f"{base}/questions", json={"question": "第二题"}))
    v = _blind(c.post(f"{base}/skip", json={"turn": 2, "reason": "typo", "note": ""}))
    assert v["skipped"] == 1
    _blind(c.get(f"{base}/view"))
    finished = _blind(c.post(f"{base}/finish"))
    download_url = finished["export"]["download_url"]
    downloaded = c.get(download_url)
    assert downloaded.status_code == 200
    with zipfile.ZipFile(io.BytesIO(downloaded.data)) as zf:
        assert "ratings.csv" in zf.namelist()
    assert c.post(f"{base}/questions", json={"question": "x"}).status_code == 409

    events = store.read_events(sid, data_root=root)
    assert events[0]["phase"] == "free"
    shown = [e for e in events if e["type"] == "answer_shown"]
    assert [e["answer_index"] for e in shown] == [0, 1]
    assert shown[0]["slots"]["left"] != shown[1]["slots"]["left"]
    assert shown[0]["methods"]["graph"]["prompt"] and shown[0]["plan_call"]["prompt"]
    assert events[-1]["type"] == "session_ended" and events[-1]["by"] == "participant"
    csv_text = c.get(f"{base}/ratings.csv").get_data().decode("utf-8-sig")
    assert len(csv_text.strip().splitlines()) == 3
    assert c.get(f"{base}/log.jsonl").get_data() == store.session_path(sid, root).read_bytes()


def test_ask_failure_logs_and_allows_retry(client, monkeypatch):
    c, run_id, root = client
    sid = _new(c, run_id, "P02")
    base = f"/api/study/sessions/{sid}"
    c.post(f"{base}/start")
    monkeypatch.setattr("mgx.api.study.ask", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    resp = c.post(f"{base}/questions", json={"question": "q"})
    assert resp.status_code == 502
    _blind(resp)
    assert store.read_events(sid, data_root=root)[-1]["type"] == "ask_failed"


def test_restart_recovery_marks_stale_asking(client, monkeypatch):
    c, run_id, root = client
    sid = _new(c, run_id, "P03")
    store.append_event(sid, "session_started", {}, data_root=root)
    store.append_event(sid, "question_submitted", {"turn": 1, "question": "q"}, data_root=root)
    monkeypatch.setattr(store, "PROCESS_STARTED_AT", "9999-01-01T00:00:00.000+00:00")
    v = c.get(f"/api/study/sessions/{sid}/view").get_json()
    assert v["current"] is None
    last = store.read_events(sid, data_root=root)[-1]
    assert last["type"] == "ask_failed" and last["error"] == "server restarted"


def test_admin_endpoints(client):
    c, run_id, root = client
    assert any(r["run_id"] == run_id and r["ready"] for r in c.get("/api/study/runs").get_json()["runs"])
    assert c.post("/api/study/sessions", json={"run_id": "nope", "participant_id": "P1", "note": "", "phase": "free"}).status_code == 400
    assert c.post("/api/study/sessions", json={"run_id": run_id, "participant_id": "a b", "note": "", "phase": "free"}).status_code == 400
    assert c.post("/api/study/sessions", json={"run_id": run_id, "participant_id": "P1", "note": ""}).status_code == 400
    assert c.post("/api/study/sessions", json={"run_id": run_id, "participant_id": "P1", "note": "", "phase": "warmup"}).status_code == 400
    sid = _new(c, run_id, "P04", phase="prompt")
    assert c.get("/api/study/sessions/nobody-20260101-000000/view").status_code == 404
    listed = c.get("/api/study/sessions").get_json()["sessions"]
    assert listed[0]["session_id"] == sid and listed[0]["status"] == "created" and listed[0]["phase"] == "prompt"
    page = c.get("/study/admin").get_data(as_text=True)
    assert 'id="sessionPhase"' in page and "practice" in page and "prompt" in page and "free" in page
    assert c.post(f"/api/study/sessions/{sid}/end").status_code == 200
    assert not (root / "study_exports" / "participants" / "P04" / "participant_export.zip").exists()
    assert c.post(f"/api/study/sessions/{sid}/end").status_code == 409
    events = c.get(f"/api/study/sessions/{sid}/events").get_json()["events"]
    assert events[-1]["by"] == "admin"
    assert c.get("/api/study/export.zip").status_code == 200
    for page in ("/study/admin", f"/study/s/{sid}", f"/study/replay/{sid}", "/study/replay"):
        assert c.get(page).status_code == 200
