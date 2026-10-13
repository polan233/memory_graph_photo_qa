"""Flask API: create/list runs and progress.json shape."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from mgx.api.app import create_app
from mgx.photo_io.manifest import load_manifest, run_dir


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
