from pathlib import Path

from mgx.photo_io.manifest import create_run, load_manifest
from mgx.photo_io.scan import scan_photos


def test_scan_skips_appledouble(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"x")
    (tmp_path / "._a.jpg").write_bytes(b"x")
    paths = scan_photos(photo_dir=tmp_path)
    assert len(paths) == 1
    assert paths[0].name == "a.jpg"


def test_create_run_writes_manifest(tmp_path, monkeypatch):
    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    p = tmp_path / "p.jpg"
    p.write_bytes(b"x")
    run_id = create_run([p], data_root=tmp_path)
    m = load_manifest(run_id, data_root=tmp_path)
    assert m["photo_count"] == 1
    assert Path(m["photos"][0]["path"]).name == "p.jpg"
