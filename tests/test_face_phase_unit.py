import io
import json
import sqlite3
from pathlib import Path

from PIL import Image

from mgx.photo_io.ingest import ingest_run
from mgx.photo_io.manifest import create_run, run_dir
from mgx.pipeline import phases_face_vlm
from mgx.vlm.extractor import EMPTY_SEMANTICS, PipelineSemantics


def _setup_run(tmp_path, monkeypatch):
    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.setenv("NO_METADATA", "1")
    photo = tmp_path / "p.jpg"
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(1, 2, 3)).save(buf, format="JPEG")
    photo.write_bytes(buf.getvalue())
    run_id = create_run([photo], data_root=tmp_path)
    ingest_run(run_id, data_root=tmp_path)
    return run_id


def test_run_vlm_semantics_writes_cache(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    monkeypatch.setattr(
        phases_face_vlm,
        "extract_for_photo",
        lambda path: PipelineSemantics("cap", "act", "t", "loc", ["杯"]),
    )
    out = phases_face_vlm.run_vlm_semantics(run_id, data_root=tmp_path)
    assert out == {"photo_count": 1, "done": 1, "failed": 0}
    f = run_dir(run_id, data_root=tmp_path) / "cache" / "vlm" / "1.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    assert data["caption"] == "cap" and data["objects"] == ["杯"]


def test_run_face_detect_writes_cache_and_table(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    fake = [{"bbox": [1.0, 2.0, 3.0, 4.0], "score": 0.9, "landmarks": [[0.0, 0.0]], "embedding": [0.1, 0.2]}]
    monkeypatch.setattr(phases_face_vlm, "detect_faces", lambda path: fake)
    out = phases_face_vlm.run_face_detect(run_id, data_root=tmp_path)
    assert out == {"photo_count": 1, "face_count": 1}
    base = run_dir(run_id, data_root=tmp_path)
    cached = json.loads((base / "cache" / "faces" / "1.json").read_text(encoding="utf-8"))
    assert cached["faces"][0]["score"] == 0.9
    conn = sqlite3.connect(str(base / "run.db"))
    rows = conn.execute("SELECT photo_id, score FROM faces").fetchall()
    conn.close()
    assert rows == [(1, 0.9)]


def test_run_vlm_semantics_failure_writes_no_cache(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    monkeypatch.setattr(phases_face_vlm, "extract_for_photo", lambda path: EMPTY_SEMANTICS)
    out = phases_face_vlm.run_vlm_semantics(run_id, data_root=tmp_path)
    assert out == {"photo_count": 1, "done": 0, "failed": 1}
    assert not (run_dir(run_id, data_root=tmp_path) / "cache" / "vlm" / "1.json").exists()
