import json

import pytest

from mgx.photo_io.manifest import run_dir

PLAN = {"main_query": "在上海喝咖啡", "paraphrases": ["上海的咖啡馆"], "fields": {"event": "喝咖啡", "location": "上海"}}


@pytest.fixture
def run(ask_run, monkeypatch):
    monkeypatch.setenv("MGX_ASK_PHOTO_LIMIT", "1")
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
    assert [(p["photo_id"], p["expanded"]) for p in left["photos"]] == [(1, False), (4, True)]
    assert left["photos"][0]["url"] == f"/media/{run[0]}/photo/1"
    assert [k["id"] for k in left["knowledge"]] == ["k_pat"]
    assert left["cited_knowledge_ids"] == ["k_pat"] and right["cited_knowledge_ids"] == ["b_omni"]
    assert [p["photo_id"] for p in right["photos"]] == [1]
    assert left["error"] is None and right["error"] is None
    assert set(left["timings"]) == {"retrieve_ms", "answer_ms"}

    lines = _log_lines(run)
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["query_id"] == out["query_id"]
    assert record["slots"] == {"left": "graph", "right": "baseline"}
    assert record["panels"]["graph"]["photos"] == [{"photo_id": 1, "expanded": False}, {"photo_id": 4, "expanded": True}]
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
        assert "照片：" in panel["prompt"]
        assert panel["raw_reply"] == "在上海喝过咖啡 [P1][K1]"
        assert panel["model"]
    line = json.loads(_log_lines(run)[-1])
    assert line["slots"] == {"left": "baseline", "right": "graph"}
    assert "plan_call" not in line
    for panel in line["panels"].values():
        assert not {"prompt", "raw_reply", "model"} & panel.keys()


def test_retrieval_params_reads_env(monkeypatch):
    from mgx.ask.service import retrieval_params

    monkeypatch.setenv("MGX_ASK_EXPAND_LIMIT", "2")
    params = retrieval_params()
    assert params["expand_limit"] == 2
    assert set(params) == {"photo_limit", "knowledge_limit", "expand_limit", "knowledge_min_score"}
