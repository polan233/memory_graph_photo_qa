"""Atomic progress.json writes and tolerant reads."""

from __future__ import annotations

import json
from pathlib import Path

from mgx.pipeline.runner import progress_path, read_progress, write_progress


def test_read_progress_missing_file(tmp_path):
    assert read_progress("no-such-run", data_root=tmp_path) == {
        "phase": "idle",
        "percent": 0,
        "message": "",
        "error": None,
    }


def test_read_progress_invalid_json_returns_idle(tmp_path):
    run_id = "run-invalid"
    path = progress_path(run_id, data_root=tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert read_progress(run_id, data_root=tmp_path)["phase"] == "idle"


def test_write_progress_atomic_replace(tmp_path):
    run_id = "run-atomic"
    payload = write_progress(
        run_id,
        phase="ingest",
        percent=12.5,
        message="hello",
        data_root=tmp_path,
    )
    path = progress_path(run_id, data_root=tmp_path)
    assert path.is_file()
    assert not (path.parent / "progress.json.tmp").exists()
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk == payload
    assert read_progress(run_id, data_root=tmp_path) == payload
