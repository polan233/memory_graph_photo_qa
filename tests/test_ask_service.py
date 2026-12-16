import json

import pytest

from mgx.photo_io.manifest import run_dir

PLAN = {"main_query": "在上海喝咖啡", "paraphrases": ["上海的咖啡馆"], "fields": {"event": "喝咖啡", "location": "上海"}}


@pytest.fixture
def run(ask_run, monkeypatch):
    monkeypatch.delenv("MGX_ASK_PHOTO_LIMIT", raising=False)
    monkeypatch.setenv("MGX_ASK_PHOTO_BATCH_SIZE", "24")
    return ask_run


def _ask(run, **kw):
    from mgx.ask.service import ask

    run_id, root = run
    kw.setdefault("plan_invoke", lambda prompt: PLAN)
    kw.setdefault("generate", lambda prompt, images: "在上海喝过咖啡 [P1][K1]")
    return ask(run_id, "我在上海喝过咖啡吗", data_root=root, **kw)


def _log_lines(run):
    run_id, root = run
    return (run_dir(run_id, data_root=root) / "ask_log.jsonl").read_text(encoding="utf-8").splitlines()


def test_ask_returns_two_panels_and_logs(run):
    out = _ask(run)
    assert [(p["slot"], p["method"]) for p in out["panels"]] == [("left", "graph"), ("right", "baseline")]
    left, right = out["panels"]
    assert [(p["photo_id"], p["expanded"]) for p in left["photos"]] == [(1, False), (4, False)]
    assert left["photos"][0]["url"] == f"/media/{run[0]}/photo/1"
    assert [k["id"] for k in left["knowledge"]] == ["k_pat"]
    assert left["cited_knowledge_ids"] == ["k_pat"] and right["cited_knowledge_ids"] == ["b_omni"]
    assert {p["photo_id"] for p in right["photos"]} == {1, 4}
    assert left["error"] is None and right["error"] is None
    assert set(left["timings"]) == {"retrieve_ms", "answer_ms"}

    lines = _log_lines(run)
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["query_id"] == out["query_id"]
    assert record["slots"] == {"left": "graph", "right": "baseline"}
    assert record["panels"]["graph"]["photos"] == [{"photo_id": 1, "expanded": False}, {"photo_id": 4, "expanded": False}]
    assert all(p["in_pool"] for p in left["photos"] if not p["expanded"])
    assert "in_pool" not in lines[0] and "matched_domains" not in lines[0]
    assert record["panels"]["baseline"]["knowledge_ids"] == ["b_omni"]
    assert record["panels"]["graph"]["cited_photo_ids"] == [1]


def test_missing_baseline_db_only_breaks_right_panel(run):
    run_id, root = run
    (run_dir(run_id, data_root=root) / "baseline.db").unlink()
    left, right = _ask(run)["panels"]
    assert right["error"] == "baseline.db not found" and right["photos"] == []
    assert left["error"] is None and left["answer"]


def test_answer_failure_keeps_evidence(run):
    left, right = _ask(run, generate=lambda prompt, images: None)["panels"]
    assert left["error"] == "RuntimeError: answer model call failed"
    assert left["answer"] == "" and left["photos"]


def test_plan_fallback_still_answers(run):
    out = _ask(run, plan_invoke=lambda prompt: None)
    assert out["plan"]["plan_fallback"] is True
    assert out["plan"]["main_query"] == "我在上海喝过咖啡吗"
    assert all(p["error"] is None for p in out["panels"])
    _ask(run)
    assert len(_log_lines(run)) == 2


def test_ask_accepts_slots_and_exposes_calls(run):
    result = _ask(run, slots={"left": "baseline", "right": "graph"})
    assert [p["method"] for p in result["panels"]] == ["baseline", "graph"]
    assert result["plan_call"]["prompt"].endswith("问题：我在上海喝过咖啡吗\n")
    assert result["plan_call"]["raw"] == PLAN
    assert result["plan_call"]["model"]
    for panel in result["panels"]:
        assert "照片详情" in panel["prompt"]
        assert panel["raw_reply"] == "在上海喝过咖啡 [P1][K1]"
        assert panel["model"]
    line = json.loads(_log_lines(run)[-1])
    assert line["slots"] == {"left": "baseline", "right": "graph"}
    assert "plan_call" not in line
    for panel in line["panels"].values():
        assert not {"prompt", "raw_reply", "model"} & panel.keys()


def test_ask_shifts_undated_month_from_run_db(run):
    from mgx.ask.service import ask
    from mgx.photo_io.db import connect_run_db, upsert_photo

    run_id, root = run
    conn = connect_run_db(run_dir(run_id, data_root=root) / "run.db")
    for pid, exif in ((1, "2025-04-27T10:00:00"), (2, None), (3, "2025-12-02T10:00:00")):
        upsert_photo(
            conn, photo_id=pid, path=f"/x/{pid}.jpg", jpeg_path=None, exif_time=exif,
            address_full=None, address_nearest_poi=None, embedding_json=None,
        )
    conn.commit()
    conn.close()
    prompts = []
    raw = {**PLAN, "time_range": {"start": "2026-06-01", "end": "2026-06-30"}}
    out = ask(
        run_id, "6月份我做了些什么？", data_root=root,
        plan_invoke=lambda prompt: prompts.append(prompt) or raw,
        generate=lambda prompt, images: "六月有照片 [P1]",
    )
    assert "2025-04-27 至 2025-12-02" in prompts[0]
    assert out["plan"]["time_range"] == {"start": "2025-06-01", "end": "2025-06-30"}
    assert out["plan"]["time_range_shifted"] is True
    assert all(panel["error"] is None for panel in out["panels"])


def test_ask_without_exif_does_not_error(run):
    from mgx.ask.service import ask
    from mgx.photo_io.db import connect_run_db, upsert_photo

    run_id, root = run
    conn = connect_run_db(run_dir(run_id, data_root=root) / "run.db")
    for pid, exif in ((1, None), (2, "not-a-time")):
        upsert_photo(
            conn, photo_id=pid, path=f"/x/{pid}.jpg", jpeg_path=None, exif_time=exif,
            address_full=None, address_nearest_poi=None, embedding_json=None,
        )
    conn.commit()
    conn.close()
    prompts = []
    raw = {**PLAN, "time_range": {"start": "2026-06-01", "end": "2026-06-30"}}
    out = ask(
        run_id, "6月份我做了些什么？", data_root=root,
        plan_invoke=lambda prompt: prompts.append(prompt) or raw,
        generate=lambda prompt, images: "没有把握",
    )
    assert "相册照片的拍摄日期范围是 未知" in prompts[0]
    assert out["plan"]["time_range"] == {"start": "2026-06-01", "end": "2026-06-30"}
    assert out["plan"]["time_range_shifted"] is False
    assert all(panel["error"] is None for panel in out["panels"])


def test_retrieval_params_reads_env(monkeypatch):
    from mgx.ask.service import retrieval_params

    monkeypatch.delenv("MGX_ASK_PHOTO_BATCH_SIZE", raising=False)
    monkeypatch.delenv("MGX_ASK_PHOTO_LIMIT", raising=False)
    monkeypatch.setenv("MGX_ASK_EXPAND_LIMIT", "2")
    assert retrieval_params()["photo_batch_size"] == 96
    monkeypatch.setenv("MGX_ASK_PHOTO_LIMIT", "16")
    assert retrieval_params()["photo_batch_size"] == 16
    monkeypatch.setenv("MGX_ASK_PHOTO_BATCH_SIZE", "5")
    params = retrieval_params()
    assert params["photo_batch_size"] == 5
    assert params["expand_limit"] == 2
    assert set(params) == {"photo_batch_size", "knowledge_limit", "expand_limit", "knowledge_min_score"}


def test_ask_batches_all_candidates_and_logs_batch_membership(run, monkeypatch):
    monkeypatch.setenv("MGX_ASK_PHOTO_BATCH_SIZE", "1")
    out = _ask(run)
    for panel in out["panels"]:
        ids = [photo["photo_id"] for photo in panel["photos"]]
        assert len(ids) >= 2
        assert panel["candidate_photo_count"] == len(ids)
        assert panel["prompt_batch_count"] == len(ids)
        assert panel["prompt_batches"] == [[pid] for pid in ids]
    record = json.loads(_log_lines(run)[-1])
    for panel in record["panels"].values():
        ids = [photo["photo_id"] for photo in panel["photos"]]
        assert panel["candidate_photo_count"] == len(ids)
        assert panel["prompt_batch_count"] == len(ids)
        assert panel["prompt_batches"] == [[pid] for pid in ids]
