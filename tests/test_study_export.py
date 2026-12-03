import csv
import io
import zipfile

from mgx.study import export, store


def _ev(seq, type_, **kw):
    return {"seq": seq, "ts": f"T{seq}", "type": type_, **kw}


EVENTS = [
    _ev(1, "session_created", session_id="P01-20261111-090000", participant_id="P01", note="", run_id="r1", seed=1),
    _ev(2, "session_started"),
    _ev(3, "question_submitted", turn=1, question="q1"),
    _ev(4, "answer_shown", turn=1, answer_index=0, query_id="qa", slots={"left": "baseline", "right": "graph"},
        methods={"graph": {"error": None}, "baseline": {"error": "x"}}),
    _ev(5, "turn_submitted", turn=1, rate_ms=1200, ratings={"left": {"upa": 2, "upc": 4}, "right": {"upa": 4, "upc": 3}, "preference": "right", "comment": "好"}),
    _ev(6, "question_submitted", turn=2, question="q2"),
    _ev(7, "answer_shown", turn=2, answer_index=1, query_id="qb", slots={"left": "graph", "right": "baseline"},
        methods={"graph": {"error": None}, "baseline": {"error": None}}),
    _ev(8, "turn_skipped", turn=2, reason="typo", note=""),
]


def test_rating_rows_map_slots_to_methods():
    rows = export.rating_rows(EVENTS)
    assert [r["turn"] for r in rows] == [1, 2]
    r1, r2 = rows
    assert r1["left_method"] == "baseline"
    assert (r1["graph_upa"], r1["graph_upc"], r1["baseline_upa"], r1["baseline_upc"]) == (4, 3, 2, 4)
    assert r1["preference"] == "graph" and r1["rule_outcome"] == "graph"
    assert r1["baseline_failed"] is True and r1["graph_failed"] is False
    assert r1["asked_at"] == "T3" and r1["submitted_at"] == "T5" and r1["rate_ms"] == 1200 and r1["comment"] == "好"
    assert r2["status"] == "skipped" and r2["skip_reason"] == "typo" and r2["graph_upa"] == "" and r2["rule_outcome"] == ""


def test_ratings_csv_has_bom_and_columns():
    data = export.ratings_csv(export.rating_rows(EVENTS))
    assert data.startswith("\ufeff".encode("utf-8"))
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig")))
    assert next(reader) == export.COLUMNS
    assert export.COLUMNS[:5] == ["session_id", "participant_id", "run_id", "phase", "turn"]
    body = list(reader)
    assert len(body) == 2 and body[0][3] == ""
    assert export.rating_rows(EVENTS)[0]["phase"] is None
    phased = [{**EVENTS[0], "phase": "free"}, *EVENTS[1:]]
    assert export.rating_rows(phased)[0]["phase"] == "free"
    phased_csv = export.ratings_csv(export.rating_rows(phased)).decode("utf-8-sig")
    assert next(csv.reader(io.StringIO(phased_csv)))[3] == "phase"
    assert next(csv.reader(io.StringIO("\n".join(phased_csv.splitlines()[1:]))))[3] == "free"


def test_export_zip_contains_logs_and_merged_csv(ask_run):
    run_id, data_root = ask_run
    sid = store.create_session(run_id, "P09", "", phase="free", data_root=data_root)
    with zipfile.ZipFile(io.BytesIO(export.export_zip(data_root))) as zf:
        assert set(zf.namelist()) == {f"sessions/{sid}.jsonl", "ratings.csv", "knowledge_ratings.csv"}
        assert zf.read(f"sessions/{sid}.jsonl") == store.session_path(sid, data_root).read_bytes()
