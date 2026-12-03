import csv
import io
import json
import zipfile
from pathlib import Path

from mgx.study import export, knowledge_export, knowledge_store, store
from knowledge_factory import fill_omnis, fill_patterns, hours, write_run
from test_knowledge_store import _events


def test_csv_keeps_the_none_time_layer():
    events = json.loads(json.dumps(_events()))
    events[0]["sample"]["items"].append({
        "order": 3,
        "knowledge_id": "n1",
        "source": "omniquery",
        "subtype": None,
        "time_quartile": "none",
        "median_time": None,
        "original_text": "没有时间",
        "display_text": "没有时间",
    })
    events.insert(5, {"seq": 50, "ts": "2026-01-01T00:00:04.000+00:00", "type": "rating_changed", "order": 3, "score": 2})
    row = next(item for item in knowledge_export.rating_rows(events) if item["order"] == 3)
    assert row["time_quartile"] == "none"
    table = knowledge_export.ratings_csv([row]).decode("utf-8-sig")
    assert "none" in table.splitlines()[1]


def test_csv_columns_and_dwell_values():
    rows = knowledge_export.rating_rows(_events())
    assert [row["order"] for row in rows] == [1, 2]
    data = knowledge_export.ratings_csv(rows)
    assert data.startswith("\ufeff".encode())
    parsed = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    assert parsed[0] == knowledge_export.COLUMNS
    assert parsed[1][4] == "k1"
    assert parsed[1][5] == "pattern"
    assert parsed[1][8] == "小李在"
    assert parsed[1][10] == "5"
    assert parsed[1][11] == "6500"
    body = {row["order"]: row for row in rows}
    assert body[2]["source"] == "omniquery" and body[2]["subtype"] == "" and body[2]["time_quartile"] == ""


def test_zip_keeps_qa_ratings_and_adds_knowledge(tmp_path):
    write_run(
        tmp_path,
        patterns=fill_patterns({"stable": 4, "contextual": 4, "evolving": 4}),
        omnis=fill_omnis(12),
        photos=hours(12),
    )
    qa = store.create_session("rknow1", "P01", "", phase="prompt", data_root=tmp_path)
    kid = knowledge_store.create_session("rknow1", "P09", "", data_root=tmp_path, seed=1)
    knowledge_store.append_event(
        kid, "rating_changed", {"order": 1, "score": 4}, data_root=tmp_path,
    )
    raw = export.export_zip(tmp_path)
    with zipfile.ZipFile(io.BytesIO(raw)) as zipped:
        names = set(zipped.namelist())
        assert names == {
            f"sessions/{qa}.jsonl",
            "ratings.csv",
            f"knowledge/{kid}.jsonl",
            "knowledge_ratings.csv",
        }
        assert zipped.read(f"sessions/{qa}.jsonl") == store.session_path(qa, tmp_path).read_bytes()
        assert zipped.read(f"knowledge/{kid}.jsonl") == knowledge_store.session_path(kid, tmp_path).read_bytes()
        qa_csv = zipped.read("ratings.csv").decode("utf-8-sig")
        assert qa_csv.splitlines()[0].split(",")[3] == "phase"
        knowledge_csv = list(csv.reader(io.StringIO(zipped.read("knowledge_ratings.csv").decode("utf-8-sig"))))
        assert knowledge_csv[0] == knowledge_export.COLUMNS
        assert len(knowledge_csv) == 2
        assert knowledge_csv[1][0] == "P09" and knowledge_csv[1][10] == "4"
    assert Path(tmp_path / "study_sessions" / f"{kid}.jsonl").exists() is False
