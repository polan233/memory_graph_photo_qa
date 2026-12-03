"""Per-run stage timings: append, failure, atomic replace, report script."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from mgx.pipeline import runner, timings
from mgx.pipeline.runner import read_progress
from mgx.pipeline.timings import append_timing, load_timings, timings_path

ROOT = Path(__file__).resolve().parents[1]


def _load_script(filename: str):
    spec = importlib.util.spec_from_file_location(filename.removesuffix(".py"), ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _record(run_id: str, tmp_path: Path, **overrides) -> dict:
    fields = {
        "phase": "ingest",
        "started_at": "2026-12-03T00:00:00+00:00",
        "ended_at": "2026-12-03T00:00:01+00:00",
        "duration_s": 1.0,
        "result": "ok",
        "error": None,
        "photo_count": 1,
        "data_root": tmp_path,
    }
    fields.update(overrides)
    return append_timing(run_id, **fields)


def test_run_timed_records_success_duration_and_photo_count(tmp_path, monkeypatch):
    stamps = [
        datetime(2026, 12, 3, 0, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 12, 3, 0, 0, 2, tzinfo=timezone.utc),
    ]
    perfs = [10.0, 12.25]
    monkeypatch.setattr(timings, "_now", lambda: stamps.pop(0))
    monkeypatch.setattr(timings, "_perf", lambda: perfs.pop(0))

    out = timings.run_timed("run-ok", "ingest", lambda: {"photo_count": 5}, data_root=tmp_path)

    assert out == {"photo_count": 5}
    record = load_timings("run-ok", data_root=tmp_path)[0]
    assert record["phase"] == "ingest"
    assert record["result"] == "ok"
    assert record["error"] is None
    assert record["duration_s"] == 2.25
    assert record["photo_count"] == 5
    assert record["started_at"].startswith("2026-12-03T00:00:00")
    assert record["ended_at"].startswith("2026-12-03T00:00:02")


def test_run_timed_records_error_and_reraises(tmp_path):
    def boom():
        raise RuntimeError("nope")

    with pytest.raises(RuntimeError, match="nope"):
        timings.run_timed("run-bad", "face_detect", boom, data_root=tmp_path)

    record = load_timings("run-bad", data_root=tmp_path)[0]
    assert record["result"] == "error"
    assert record["error"] == "nope"
    assert record["photo_count"] is None


def test_photo_count_prefers_photo_count_then_node_count(tmp_path):
    timings.run_timed(
        "run-nodes",
        "build_graph",
        lambda: {"node_count": 7, "edge_count": 3},
        data_root=tmp_path,
    )
    timings.run_timed(
        "run-nodes",
        "build_graph",
        lambda: {"photo_count": 2, "node_count": 9},
        data_root=tmp_path,
    )
    records = load_timings("run-nodes", data_root=tmp_path)
    assert [item["photo_count"] for item in records] == [7, 2]


def test_rerun_appends_and_keeps_history(tmp_path):
    _record("run-hist", tmp_path, duration_s=1.0, photo_count=1)
    _record("run-hist", tmp_path, duration_s=4.5, photo_count=2)
    records = load_timings("run-hist", data_root=tmp_path)
    assert [item["duration_s"] for item in records] == [1.0, 4.5]
    assert [item["photo_count"] for item in records] == [1, 2]


def test_append_replaces_temp_file(tmp_path, monkeypatch):
    seen = []
    real_replace = os.replace

    def spy(src, dst):
        seen.append((Path(src).name, Path(dst).name))
        assert Path(src).is_file()
        real_replace(src, dst)

    monkeypatch.setattr(timings.os, "replace", spy)
    _record("run-atomic", tmp_path)
    path = timings_path("run-atomic", data_root=tmp_path)
    assert seen == [("timings.json.tmp", "timings.json")]
    assert path.is_file()
    assert not (path.parent / "timings.json.tmp").exists()
    assert json.loads(path.read_text(encoding="utf-8"))["records"][0]["phase"] == "ingest"


def test_failed_replace_keeps_previous_file(tmp_path, monkeypatch):
    _record("run-keep", tmp_path, duration_s=1.0)
    path = timings_path("run-keep", data_root=tmp_path)
    before = path.read_bytes()

    def boom(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(timings.os, "replace", boom)
    with pytest.raises(OSError, match="replace failed"):
        _record("run-keep", tmp_path, duration_s=9.0)

    assert path.read_bytes() == before
    assert json.loads(path.read_text(encoding="utf-8"))["records"][0]["duration_s"] == 1.0


def test_run_phases_records_success_then_stops_on_error(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "ingest_run", lambda run_id, data_root=None: {"photo_count": 2})

    def fail_face(run_id, data_root=None):
        raise RuntimeError("face boom")

    monkeypatch.setattr(runner, "run_face_detect", fail_face)
    monkeypatch.setattr(
        runner,
        "run_vlm_semantics",
        lambda run_id, data_root=None: (_ for _ in ()).throw(AssertionError("vlm should not run")),
    )

    runner._run_phases("run-pipe", ["ingest", "face_detect", "vlm_semantics"], data_root=tmp_path)

    progress = read_progress("run-pipe", data_root=tmp_path)
    assert progress["phase"] == "face_detect"
    assert progress["error"] == "face boom"
    records = load_timings("run-pipe", data_root=tmp_path)
    assert [item["phase"] for item in records] == ["ingest", "face_detect"]
    assert records[0]["result"] == "ok"
    assert records[0]["photo_count"] == 2
    assert records[1]["result"] == "error"
    assert records[1]["error"] == "face boom"
    assert records[1]["photo_count"] is None


def test_ingest_script_records_ok(tmp_path, monkeypatch):
    mod = _load_script("ingest_photos.py")
    monkeypatch.setattr(mod, "scan_photos", lambda **kwargs: [tmp_path / "a.jpg"])
    monkeypatch.setattr(mod, "create_run", lambda paths, data_root: "ingest-run")
    monkeypatch.setattr(
        mod,
        "ingest_run",
        lambda run_id, data_root: {"photo_count": 1, "run_db": "x"},
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["ingest_photos.py", "--data-root", str(tmp_path), "--photo-dir", str(tmp_path)],
    )
    assert mod.main() == 0
    record = load_timings("ingest-run", data_root=tmp_path)[0]
    assert record["phase"] == "ingest"
    assert record["result"] == "ok"
    assert record["photo_count"] == 1


def test_build_graph_script_records_node_count(tmp_path, monkeypatch):
    mod = _load_script("build_graph.py")
    monkeypatch.setattr(
        mod,
        "build_graph_for_run",
        lambda run_id, data_root: {
            "run_id": run_id,
            "node_count": 6,
            "edge_count": 1,
            "object_edge_count": 0,
            "db_path": "g",
        },
    )
    monkeypatch.setattr(sys, "argv", ["build_graph.py", "--run-id", "g1", "--data-root", str(tmp_path)])
    assert mod.main() == 0
    record = load_timings("g1", data_root=tmp_path)[0]
    assert record["phase"] == "build_graph"
    assert record["photo_count"] == 6


def test_mining_script_records_error(tmp_path, monkeypatch):
    mod = _load_script("run_mining.py")

    def boom(run_id, graph_db_path=None, data_root=None):
        raise FileNotFoundError("graph.db not found")

    monkeypatch.setattr(mod, "run_mining", boom)
    monkeypatch.setattr(sys, "argv", ["run_mining.py", "--run-id", "m1", "--data-root", str(tmp_path)])
    with pytest.raises(FileNotFoundError, match="graph.db not found"):
        mod.main()
    record = load_timings("m1", data_root=tmp_path)[0]
    assert record["phase"] == "knowledge_mining"
    assert record["result"] == "error"
    assert record["error"] == "graph.db not found"
    assert record["photo_count"] is None


def test_omniquery_script_appends_error_after_success(tmp_path, monkeypatch):
    mod = _load_script("run_omniquery_baseline.py")
    calls = {"n": 0}

    def fake(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "run_id": args[0],
                "photo_count": 3,
                "context_count": 1,
                "knowledge_count": 2,
                "db_path": "b",
            }
        raise RuntimeError("VLM cache incomplete")

    monkeypatch.setattr(mod, "run_omniquery_baseline", fake)
    monkeypatch.setattr(
        sys,
        "argv",
        ["run_omniquery_baseline.py", "--run-id", "oq1", "--data-root", str(tmp_path), "--info-only"],
    )
    assert mod.main() == 0
    with pytest.raises(RuntimeError, match="VLM cache incomplete"):
        mod.main()
    records = load_timings("oq1", data_root=tmp_path)
    assert [item["phase"] for item in records] == ["omniquery_baseline", "omniquery_baseline"]
    assert records[0]["result"] == "ok"
    assert records[0]["photo_count"] == 3
    assert records[1]["result"] == "error"
    assert records[1]["error"] == "VLM cache incomplete"


def test_ask_index_script_records_ok(tmp_path, monkeypatch, capsys):
    mod = _load_script("build_ask_index.py")
    monkeypatch.setattr(mod, "ensure_ask_index", lambda run_id, data_root: {"graph_units": 4})
    monkeypatch.setattr(mod, "warm_ask_matrices", lambda run_id, data_root: {"graph": 2})
    monkeypatch.setattr(sys, "argv", ["build_ask_index.py", "--run-id", "ask1", "--data-root", str(tmp_path)])
    assert mod.main() == 0
    record = load_timings("ask1", data_root=tmp_path)[0]
    assert record["phase"] == "ask_index"
    assert record["result"] == "ok"
    assert record["photo_count"] is None
    printed = capsys.readouterr().out
    assert "graph_units=4" in printed
    assert "warm_graph=2" in printed


def test_report_script_prints_latest_and_total(tmp_path, monkeypatch, capsys):
    _record(tmp_path=tmp_path, run_id="rep1", phase="ask_index", duration_s=0.5, result="error", error="disk", photo_count=None)
    _record(tmp_path=tmp_path, run_id="rep1", phase="ingest", duration_s=1.0, photo_count=3)
    _record(tmp_path=tmp_path, run_id="rep1", phase="ingest", duration_s=4.5, photo_count=3)
    mod = _load_script("report_timings.py")
    monkeypatch.setattr(sys, "argv", ["report_timings.py", "--run-id", "rep1", "--data-root", str(tmp_path)])
    assert mod.main() == 0
    out = capsys.readouterr().out
    assert out == (
        "phase\tresult\tduration_s\tphoto_count\terror\n"
        "ingest\tok\t4.500\t3\t\n"
        "ask_index\terror\t0.500\t\tdisk\n"
        "total\t\t5.000\t\t\n"
    )
    assert "1.000" not in out


def test_report_script_missing_file(tmp_path, monkeypatch, capsys):
    mod = _load_script("report_timings.py")
    monkeypatch.setattr(sys, "argv", ["report_timings.py", "--run-id", "missing", "--data-root", str(tmp_path)])
    assert mod.main() == 0
    assert capsys.readouterr().out == "no timings\n"
