import csv
import hashlib
import json
import zipfile
from datetime import datetime
from pathlib import Path
import shutil
import sqlite3

from mgx.photo_io.manifest import run_dir
from mgx.study import store
from mgx.study.participant_export import build_participant_export
from mgx.study.rubric import RUBRIC


def _session(run_id, participant, phase, day=None):
    sid = store.create_session(run_id, participant, "", phase=phase, data_root=ROOT, now=datetime(2026, 1, day or (1 if phase == "practice" else 2)))
    store.append_event(sid, "session_started", {}, data_root=ROOT)
    store.append_event(sid, "question_submitted", {"turn": 1, "question": "咖啡"}, data_root=ROOT)
    shown = {
        "turn": 1,
        "answer_index": 0,
        "query_id": "q1",
        "slots": {"left": "graph", "right": "baseline"},
        "plan": {"main_query": "咖啡"},
        "methods": {
            "graph": {
                "answer": "图谱回答",
                "error": None,
                "photos": [
                    {"photo_id": 1, "expanded": False, "in_pool": True},
                    {"photo_id": 2, "expanded": True, "in_pool": False, "via": []},
                ],
                "cited_photo_ids": [2],
                "knowledge": [],
            },
            "baseline": {
                "answer": "滑窗回答",
                "error": None,
                "photos": [{"photo_id": 1, "expanded": False}],
                "cited_photo_ids": [1],
                "knowledge": [],
            },
        },
        "display": {
            "left": {"answer": "图谱回答", "photos": [{"photo_id": 2, "cited": True}], "failed": False},
            "right": {"answer": "滑窗回答", "photos": [{"photo_id": 1, "cited": True}], "failed": False},
        },
    }
    store.append_event(sid, "answer_shown", shown, data_root=ROOT)
    store.append_event(
        sid,
        "turn_submitted",
        {
            "turn": 1,
            "ratings": {
                "left": {"upa": 4, "upc": 5},
                "right": {"upa": 3, "upc": 4},
                "preference": "left",
                "comment": "",
            },
            "rate_ms": 1000,
        },
        data_root=ROOT,
    )
    store.append_event(sid, "session_ended", {"by": "participant"}, data_root=ROOT)
    return sid


def test_minimal_export_contains_analysis_and_replay_inputs_only(ask_run):
    global ROOT
    run_id, ROOT = ask_run
    conn = sqlite3.connect(run_dir(run_id, data_root=ROOT) / "baseline.db")
    conn.execute("UPDATE photo_info SET exif_time = NULL WHERE photo_id = 4")
    conn.commit()
    conn.close()
    _session(run_id, "P01", "practice")
    _session(run_id, "P01", "free")

    path = build_participant_export("P01", data_root=ROOT)

    assert path == ROOT / "study_exports" / "participants" / "P01" / "participant_export.zip"
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        expected = {
            "README.md",
            "manifest.json",
            "ratings.csv",
            "photo_metadata.csv",
            "knowledge.jsonl",
            "run_manifest.json",
            "analysis_environment.json",
            "qa_replay_participant.html",
            "qa_replay_researcher.html",
        }
        assert expected <= names
        session_names = {name for name in names if name.startswith("sessions/")}
        assert len(session_names) == 2

        with zf.open("photo_metadata.csv") as handle:
            rows = list(csv.DictReader((line.decode("utf-8-sig") for line in handle)))
        assert rows
        assert {row["run_id"] for row in rows} == {run_id}
        assert {"photo_id", "exif_time", "auto_segment", "baseline_window", "source_order"} <= set(rows[0])
        assert any(row["auto_segment"] for row in rows)
        assert any(row["exif_time"] == "" for row in rows)

        knowledge = [json.loads(line) for line in zf.read("knowledge.jsonl").decode("utf-8").splitlines()]
        assert {row["source"] for row in knowledge} == {"graph_baseline", "pattern", "omniquery"}
        assert all("content_tags" not in row and "abstraction_level" not in row and "coder" not in row for row in knowledge)
        assert all(row["title"] and row["summary"] for row in knowledge)

        manifest = json.loads(zf.read("manifest.json"))
        portable_run_manifest = zf.read("run_manifest.json").decode("utf-8")
        assert str(ROOT) not in portable_run_manifest
        exported_run = json.loads(portable_run_manifest)[run_id]
        assert all(photo["path"] == f"photos/{photo['id']}" for photo in exported_run["photos"])
        assert manifest["schema_version"] == 1
        assert manifest["run_ids"] == [run_id]
        assert manifest["participant_id"] == "P01"
        assert len(manifest["session_ids"]) == 2
        assert manifest["exported_at"]
        for item in manifest["files"]:
            payload = zf.read(item["path"])
            assert hashlib.sha256(payload).hexdigest() == item["sha256"]

        assert b"practice" in zf.read("qa_replay_participant.html")
        assert b'"method"' not in zf.read("qa_replay_participant.html")
        assert b"omniquery" not in zf.read("qa_replay_participant.html")
        assert b'"baseline"' not in zf.read("qa_replay_participant.html")
        assert run_id.encode() not in zf.read("qa_replay_participant.html")
        assert b"expanded" in zf.read("qa_replay_researcher.html")

        for name in names:
            assert not name.endswith((".db", ".sqlite", ".npy", ".jsonl.tmp"))
            assert "coding" not in name
            assert "analysis" in name or "codebook" not in name


def test_export_preserves_all_runs(ask_run):
    global ROOT
    run_id, ROOT = ask_run
    _session(run_id, "P01", "free")
    second_id = "second-run"
    source = run_dir(run_id, data_root=ROOT)
    target = run_dir(second_id, data_root=ROOT)
    shutil.copytree(source, target)
    manifest = json.loads((target / "run_manifest.json").read_text())
    manifest["run_id"] = second_id
    (target / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _session(second_id, "P01", "free", day=3)

    path = build_participant_export("P01", data_root=ROOT)

    with zipfile.ZipFile(path) as zf:
        knowledge = [json.loads(line) for line in zf.read("knowledge.jsonl").decode().splitlines()]
        assert {row["run_id"] for row in knowledge} == {run_id, second_id}
        metadata = list(csv.DictReader(zf.read("photo_metadata.csv").decode("utf-8-sig").splitlines()))
        assert {row["run_id"] for row in metadata} == {run_id, second_id}
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["run_ids"] == sorted([run_id, second_id])
        run_manifest = json.loads(zf.read("run_manifest.json"))
        assert set(run_manifest) == {run_id, second_id}


def test_export_can_exclude_sessions(ask_run):
    global ROOT
    run_id, ROOT = ask_run
    keep = _session(run_id, "P01", "free")
    excluded = _session(run_id, "P01", "free", day=3)

    path = build_participant_export("P01", data_root=ROOT, exclude_session_ids={excluded})

    with zipfile.ZipFile(path) as zf:
        sessions = {name for name in zf.namelist() if name.startswith("sessions/")}
        assert sessions == {f"sessions/{keep}.jsonl"}
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["session_ids"] == [keep]
