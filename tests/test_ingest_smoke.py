import io
import json
import sqlite3
from pathlib import Path

from PIL import Image

from mgx.photo_io.ingest import ingest_run
from mgx.photo_io.manifest import create_run, run_dir


def _write_min_jpeg(path: Path) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(120, 80, 40)).save(buf, format="JPEG")
    path.write_bytes(buf.getvalue())


def test_ingest_smoke_writes_run_db(tmp_path, monkeypatch):
    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.setenv("NO_METADATA", "1")

    photo = tmp_path / "sample.jpg"
    _write_min_jpeg(photo)
    run_id = create_run([photo], data_root=tmp_path)
    out = ingest_run(run_id, data_root=tmp_path)

    assert out["photo_count"] == 1
    run_db = Path(out["run_db"])
    assert run_db.is_file()

    conn = sqlite3.connect(str(run_db))
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM photos WHERE id = 1").fetchone()
    conn.close()

    assert row["path"] == str(photo.resolve())
    assert row["jpeg_path"]
    assert Path(row["jpeg_path"]).is_file()
    assert row["embedding_json"] is None


def test_ingest_keeps_per_photo_metadata_when_lookups_finish_out_of_order(tmp_path, monkeypatch):
    import time

    from mgx.photo_io import ingest

    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.delenv("MGX_CONCURRENCY", raising=False)
    photos = []
    for i in range(3):
        photos.append(tmp_path / f"p{i}.jpg")
        _write_min_jpeg(photos[-1])

    def fake_meta(path):
        i = int(path.stem[1:])
        time.sleep(0.1 * (3 - i))
        return {"exif_time": f"2024-01-0{i + 1}T00:00:00", "address_full": path.stem}

    monkeypatch.setattr(ingest, "extract_photo_metadata", fake_meta)
    run_id = create_run(photos, data_root=tmp_path)
    out = ingest_run(run_id, data_root=tmp_path)

    conn = sqlite3.connect(out["run_db"])
    rows = conn.execute("SELECT id, path, exif_time, address_full FROM photos ORDER BY id").fetchall()
    conn.close()
    assert rows == [
        (i + 1, str(photos[i].resolve()), f"2024-01-0{i + 1}T00:00:00", f"p{i}") for i in range(3)
    ]


def test_ingest_caps_workers_with_ingest_concurrency(tmp_path, monkeypatch):
    from mgx.photo_io import ingest

    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.setenv("NO_METADATA", "1")
    monkeypatch.setenv("MGX_CONCURRENCY", "8")
    seen = []

    def fake_thread_map(fn, items, workers=None):
        seen.append(workers)
        return [fn(item) for item in items]

    monkeypatch.setattr(ingest, "thread_map", fake_thread_map)
    photo = tmp_path / "a.jpg"
    _write_min_jpeg(photo)
    run_id = create_run([photo], data_root=tmp_path)

    monkeypatch.delenv("MGX_INGEST_CONCURRENCY", raising=False)
    ingest_run(run_id, data_root=tmp_path)
    monkeypatch.setenv("MGX_INGEST_CONCURRENCY", "1")
    ingest_run(run_id, data_root=tmp_path)
    assert seen == [3, 1]


def test_ingest_heic_creates_jpeg_cache(tmp_path, monkeypatch):
    pytest = __import__("pytest")
    pillow_heif = pytest.importorskip("pillow_heif")
    pillow_heif.register_heif_opener()

    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.setenv("NO_METADATA", "1")

    heic_path = tmp_path / "sample.heic"
    Image.new("RGB", (4, 4), color=(10, 20, 30)).save(heic_path, format="HEIF")

    run_id = create_run([heic_path], data_root=tmp_path)
    ingest_run(run_id, data_root=tmp_path)

    cache_dir = run_dir(run_id, data_root=tmp_path) / "cache" / "jpeg"
    jpegs = list(cache_dir.glob("*.jpg"))
    assert len(jpegs) == 1
    assert jpegs[0].stat().st_size > 0


def test_missing_dashscope_key_warns(tmp_path, monkeypatch, caplog):
    from mgx.photo_io import embedding

    monkeypatch.delenv("MGX_SKIP_EMBEDDING", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.setattr(embedding, "_warned_missing_dashscope_key", False)
    photo = tmp_path / "a.jpg"
    _write_min_jpeg(photo)

    with caplog.at_level("WARNING"):
        assert embedding.embed_jpeg_path(photo) is None
    assert "DASHSCOPE_API_KEY" in caplog.text


def test_ingest_deduplicates_before_downstream_and_preserves_audit(tmp_path, monkeypatch):
    from mgx.photo_io import ingest
    from mgx.photo_io.manifest import load_manifest

    monkeypatch.setenv("NO_METADATA", "1")
    photos = [tmp_path / f"p{i}.jpg" for i in range(3)]
    for photo in photos:
        _write_min_jpeg(photo)
    vectors = {
        photos[0]: [1.0, 0.0],
        photos[1]: [0.95, 0.3122499],
        photos[2]: [0.0, 1.0],
    }
    monkeypatch.setattr(ingest, "ensure_jpeg_preview", lambda source, _jpeg_dir: source)
    monkeypatch.setattr(
        ingest,
        "embedding_json_for_jpeg",
        lambda path: json.dumps(vectors[path]),
    )
    run_id = create_run(photos, data_root=tmp_path)

    first = ingest_run(run_id, data_root=tmp_path)

    assert first["photo_count"] == 2
    assert first["duplicate_count"] == 1
    conn = sqlite3.connect(first["run_db"])
    ids = [row[0] for row in conn.execute("SELECT id FROM photos ORDER BY id")]
    conn.close()
    assert ids == [1, 3]
    assert all(photo.is_file() for photo in photos)

    manifest = load_manifest(run_id, data_root=tmp_path)
    assert [p["id"] for p in manifest["photos"]] == [1, 3]
    assert manifest["photo_count"] == 2
    assert manifest["deduplication"]["threshold"] == 0.9
    assert manifest["deduplication"]["input_photo_count"] == 3
    assert manifest["deduplication"]["duplicate_count"] == 1

    report_path = run_dir(run_id, data_root=tmp_path) / "dedup.json"
    report_text = report_path.read_text()
    report = json.loads(report_text)
    assert report["embedding_model"] == "tongyi-embedding-vision-flash"
    assert report["kept_photo_ids"] == [1, 3]
    assert report["duplicates"][0]["photo_id"] == 2
    assert report["duplicates"][0]["kept_photo_id"] == 1
    assert report["duplicates"][0]["path"] == str(photos[1].resolve())

    second = ingest_run(run_id, data_root=tmp_path)
    assert second["duplicate_count"] == 0
    assert report_path.read_text() == report_text
    assert load_manifest(run_id, data_root=tmp_path)["deduplication"] == manifest["deduplication"]
    conn = sqlite3.connect(second["run_db"])
    assert conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 2
    conn.close()
