"""Flask API: create/list runs and progress.json shape."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from mgx.api.app import create_app
from mgx.baseline.store import connect_baseline_db, insert_baseline_meta
from mgx.photo_io.manifest import load_manifest, run_dir
from mgx.pipeline.timings import append_timing


@pytest.fixture
def app_client(tmp_path, monkeypatch):
    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    app = create_app(data_root=tmp_path)
    app.config["TESTING"] = True
    return app.test_client(), tmp_path


def _make_photos(tmp_path: Path, n: int = 2) -> Path:
    photo_dir = tmp_path / "photos"
    photo_dir.mkdir()
    for i in range(n):
        (photo_dir / f"p{i}.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    (photo_dir / "._skip.jpg").write_bytes(b"x")
    return photo_dir


def test_create_and_list_runs(app_client):
    client, data_root = app_client
    photo_dir = _make_photos(data_root)

    resp = client.post(
        "/api/runs",
        json={"photo_dir": str(photo_dir), "limit": 2, "seed": 1},
    )
    assert resp.status_code == 201
    body = resp.get_json()
    assert "run_id" in body
    run_id = body["run_id"]
    assert body["photo_count"] == 2

    manifest = load_manifest(run_id, data_root=data_root)
    assert manifest["photo_count"] == 2

    listed = client.get("/api/runs")
    assert listed.status_code == 200
    runs = listed.get_json()["runs"]
    assert any(r["run_id"] == run_id for r in runs)

    detail = client.get(f"/api/runs/{run_id}")
    assert detail.status_code == 200
    detail_body = detail.get_json()
    assert detail_body["run_id"] == run_id
    assert detail_body["photo_count"] == 2
    assert "status" in detail_body


def test_progress_shape_after_pipeline_trigger(app_client, monkeypatch):
    client, data_root = app_client
    photo_dir = _make_photos(data_root, n=1)

    create = client.post("/api/runs", json={"photo_dir": str(photo_dir)})
    run_id = create.get_json()["run_id"]

    # Stub phases so pipeline finishes quickly without ML/API.
    order: list[str] = []

    def _stub(name):
        def _fn(run_id, **kwargs):
            order.append(name)
            return {"ok": True, "phase": name}

        return _fn

    monkeypatch.setattr("mgx.pipeline.runner.ingest_run", _stub("ingest"))
    monkeypatch.setattr("mgx.pipeline.runner.run_face_detect", _stub("face_detect"))
    monkeypatch.setattr("mgx.pipeline.runner.run_vlm_semantics", _stub("vlm_semantics"))
    monkeypatch.setattr("mgx.pipeline.runner.build_graph_for_run", _stub("build_graph"))
    monkeypatch.setattr("mgx.pipeline.runner.run_mining", _stub("knowledge_mining"))

    resp = client.post(
        f"/api/runs/{run_id}/pipeline",
        json={"phases": ["ingest", "face_detect"]},
    )
    assert resp.status_code == 202

    progress_path = run_dir(run_id, data_root=data_root) / "progress.json"
    deadline = time.time() + 5
    progress = None
    while time.time() < deadline:
        prog = client.get(f"/api/runs/{run_id}/progress")
        assert prog.status_code == 200
        progress = prog.get_json()
        assert set(progress.keys()) >= {"phase", "percent", "message", "error"}
        if progress_path.is_file():
            on_disk = json.loads(progress_path.read_text(encoding="utf-8"))
            assert set(on_disk.keys()) >= {"phase", "percent", "message", "error"}
        if progress.get("phase") == "done" or progress.get("percent") == 100:
            break
        if progress.get("error"):
            break
        time.sleep(0.05)

    assert progress is not None
    assert progress["error"] in (None, "")
    assert order == ["ingest", "face_detect"]
    assert progress["phase"] in ("done", "face_detect")
    assert isinstance(progress["percent"], (int, float))
    assert isinstance(progress["message"], str)


def test_create_run_from_paths(app_client):
    client, data_root = app_client
    photo_dir = _make_photos(data_root, n=1)
    path = str(photo_dir / "p0.jpg")
    resp = client.post("/api/runs", json={"paths": [path]})
    assert resp.status_code == 201
    assert resp.get_json()["photo_count"] == 1


def test_preparation_status_tracks_baseline_and_ask(app_client):
    client, data_root = app_client
    photo_dir = _make_photos(data_root, n=1)
    run_id = client.post("/api/runs", json={"photo_dir": str(photo_dir)}).get_json()["run_id"]
    db_path = run_dir(run_id, data_root=data_root) / "baseline.db"
    conn = connect_baseline_db(db_path)
    conn.execute("INSERT INTO photo_info (photo_id, memory_id) VALUES (1, '1')")
    conn.commit()
    append_timing(
        run_id, phase="omniquery_baseline", started_at="2000-01-01T00:00:00+00:00",
        ended_at="2000-01-01T00:01:00+00:00", duration_s=60.0,
        result="error", error="previous failure", photo_count=None, data_root=data_root,
    )
    progress_path = run_dir(run_id, data_root=data_root) / "reports" / "omniquery_progress.json"
    progress_path.parent.mkdir(parents=True, exist_ok=True)
    progress_path.write_text(json.dumps({
        "status": "running", "stage": "composite", "completed": 3, "total": 10, "percent": 30.0,
    }), encoding="utf-8")

    running = client.get(f"/api/runs/{run_id}/preparation")
    assert running.status_code == 200
    assert running.get_json()["baseline"]["progress"]["completed"] == 3
    running_baseline = running.get_json()["baseline"]
    assert {key: running_baseline[key] for key in ("status", "photo_info", "composite_contexts", "knowledge")} == {
        "status": "running", "photo_info": 1, "composite_contexts": 0, "knowledge": 0,
    }
    assert running.get_json()["ask"]["status"] == "pending"

    insert_baseline_meta(
        conn, window_size=7, step=2, enable_merge=False,
        merge_size=4, merge_step=2, text_model="test", photo_count=1,
    )
    conn.commit()
    conn.close()
    for phase in ("omniquery_baseline", "ask_index"):
        append_timing(
            run_id, phase=phase, started_at="2026-12-17T00:00:00+00:00",
            ended_at="2026-12-17T00:01:00+00:00", duration_s=60.0,
            result="ok", error=None, photo_count=1, data_root=data_root,
        )

    ready = client.get(f"/api/runs/{run_id}/preparation").get_json()
    assert ready["status"] == "ready"
    assert ready["baseline"]["status"] == "done"
    assert ready["ask"]["status"] == "done"
