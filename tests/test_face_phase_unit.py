import io
import json
import sqlite3
from pathlib import Path

from PIL import Image

from mgx.photo_io.ingest import ingest_run
from mgx.photo_io.manifest import create_run, run_dir
from mgx.pipeline import phases_face_vlm
from mgx.vlm.prompts import OCR_PROMPT

RESPONSE = {
    "caption": "cap", "activity": "act", "fuzzy_time": "t", "fuzzy_location": "loc",
    "objects": ["杯"], "environment": "户外", "text_blocks": [], "all_text": "",
}


def _vlm_file(tmp_path, run_id):
    return run_dir(run_id, data_root=tmp_path) / "cache" / "vlm" / "1.json"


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
    out = phases_face_vlm.run_vlm_semantics(run_id, data_root=tmp_path, invoke=lambda p, i, m: RESPONSE)
    assert out == {"photo_count": 1, "done": 1, "failed": 0}
    data = json.loads(_vlm_file(tmp_path, run_id).read_text(encoding="utf-8"))
    assert data["photo_id"] == 1
    assert data["caption"] == "cap" and data["objects"] == ["杯"] and data["environment"] == "户外"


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


def test_run_vlm_semantics_keeps_successes_and_retries_only_missing(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    out = phases_face_vlm.run_vlm_semantics(
        run_id, data_root=tmp_path, invoke=lambda p, i, m: None if p == OCR_PROMPT else RESPONSE
    )
    assert out == {"photo_count": 1, "done": 0, "failed": 1}
    data = json.loads(_vlm_file(tmp_path, run_id).read_text(encoding="utf-8"))
    assert data["caption"] == "cap" and "text_blocks" not in data

    calls = []
    out = phases_face_vlm.run_vlm_semantics(
        run_id, data_root=tmp_path, invoke=lambda p, i, m: calls.append(p) or RESPONSE
    )
    assert calls == [OCR_PROMPT]
    assert out == {"photo_count": 1, "done": 1, "failed": 0}


def test_run_vlm_semantics_all_failed_writes_no_cache(tmp_path, monkeypatch):
    run_id = _setup_run(tmp_path, monkeypatch)
    out = phases_face_vlm.run_vlm_semantics(run_id, data_root=tmp_path, invoke=lambda p, i, m: None)
    assert out == {"photo_count": 1, "done": 0, "failed": 1}
    assert not _vlm_file(tmp_path, run_id).exists()
