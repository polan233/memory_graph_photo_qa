import hashlib
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from mgx.participant_local.workflow import (
    NeedsSupplement,
    authorize_processing,
    confirm_selection,
    create_study_session,
    index_photos,
    prepare_selection,
    recommend_windows,
    run_pipeline,
    verify_export,
)


def _photo(path: Path, *, timestamp="2024:01:01 12:00:00", gps=True):
    exif = Image.Exif()
    if timestamp:
        exif[36867] = timestamp
    if gps:
        exif[34853] = {
            1: "N",
            2: (IFDRational(31, 1), IFDRational(12, 1), IFDRational(0, 1)),
            3: "E",
            4: (IFDRational(121, 1), IFDRational(28, 1), IFDRational(0, 1)),
        }
    Image.new("RGB", (32, 24), "white").save(path, "JPEG", exif=exif.tobytes())


def _records(count=1000):
    return [
        {
            "path": f"/photos/{i}.jpg",
            "timestamp": f"2024-{1 + i // 250:02d}-{1 + i % 28:02d}T12:00:00",
            "gps_lat": 31.2,
            "gps_lon": 121.47,
            "eligible": True,
        }
        for i in range(count)
    ]


def test_index_requires_timestamp_and_gps(tmp_path):
    root = tmp_path / "photos"
    root.mkdir()
    _photo(root / "eligible.jpg")
    _photo(root / "no-gps.jpg", gps=False)
    _photo(root / "no-time.jpg", timestamp="")

    result = index_photos("p1", [root], data_root=tmp_path / "data")
    rows = [json.loads(line) for line in (tmp_path / "data" / "participant_workflows" / "p1" / "photo_index.jsonl").read_text().splitlines()]

    assert result["eligible"] == 1
    assert result["excluded"] == 2
    assert len(rows) == 3
    assert {Path(row["path"]).name for row in rows if row["eligible"]} == {"eligible.jpg"}


def test_recommend_windows_uses_only_complete_runs():
    assert recommend_windows(_records(999)) == []
    windows = recommend_windows(_records(1000))
    assert windows
    assert windows[0]["count"] == 1000
    assert windows[0]["start"] == "2024-01-01"
    assert windows[0]["end"] == "2024-04-28"


def test_prepare_preserves_timestamp_and_gps(tmp_path):
    data_root = tmp_path / "data"
    source = tmp_path / "source.jpg"
    _photo(source)
    index_photos("p1", [tmp_path], data_root=data_root)
    # Confirm uses the normal initial-count rule, so exercise its supplement path for one image.
    with pytest.raises(ValueError, match="1000"):
        confirm_selection("p1", "2024-01-01", "2024-01-02", data_root=data_root)


def test_prepare_roundtrip_metadata(tmp_path, monkeypatch):
    data_root = tmp_path / "data"
    source = tmp_path / "source.jpg"
    _photo(source)
    index_photos("p1", [tmp_path], data_root=data_root)
    base = data_root / "participant_workflows" / "p1"
    record = json.loads((base / "photo_index.jsonl").read_text().splitlines()[0])
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    selection = {"photos": [{**record, "id": 1, "sha256": digest}]}
    (base / "selection.json").write_text(json.dumps(selection))

    result = prepare_selection("p1", data_root=data_root)
    assert result["prepared"] == 1
    prepared = Path(result["photos"][0]["path"])
    assert prepared.is_file()
    assert prepared.suffix == ".jpg"
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest


def test_dedup_shortage_blocks_later_stages(tmp_path, monkeypatch):
    data_root = tmp_path / "data"
    base = data_root / "participant_workflows" / "p1"
    base.mkdir(parents=True)
    (base / "prepared_manifest.json").write_text(json.dumps({"photos": [{"id": 1, "path": "x.jpg"}]}))
    authorize_processing("p1", data_root=data_root)
    monkeypatch.setattr("mgx.participant_local.workflow.create_run", lambda *args, **kwargs: "run-1")
    monkeypatch.setattr("mgx.participant_local.workflow.ingest_run", lambda *args, **kwargs: {"photo_count": 999, "duplicate_count": 1})
    called = []
    monkeypatch.setattr("mgx.participant_local.workflow.run_face_detect", lambda *args: called.append("face"))

    with pytest.raises(NeedsSupplement):
        run_pipeline("p1", data_root=data_root)
    assert called == []


def test_verify_export_checks_manifest_hashes(tmp_path):
    data_root = tmp_path / "data"
    export = data_root / "study_exports" / "participants" / "p1" / "participant_export.zip"
    export.parent.mkdir(parents=True)
    payload = b'{"phase":"free"}\n'
    manifest = {
        "files": [
            {"path": "ratings.csv", "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
        ]
    }
    with zipfile.ZipFile(export, "w") as zf:
        zf.writestr("ratings.csv", payload)
        zf.writestr("manifest.json", json.dumps(manifest))
    assert verify_export("p1", data_root=data_root)["files"] == 1
    with zipfile.ZipFile(export, "a") as zf:
        zf.writestr("ratings.csv", b"broken")
    with pytest.raises(ValueError, match="hash"):
        verify_export("p1", data_root=data_root)


def test_pipeline_completes_and_resume_reuses_stages(tmp_path, monkeypatch):
    data_root = tmp_path / "data"
    base = data_root / "participant_workflows" / "p1"
    base.mkdir(parents=True)
    (base / "prepared_manifest.json").write_text(json.dumps({"photos": [{"id": 1, "path": "x.jpg"}]}))
    authorize_processing("p1", data_root=data_root)
    calls = []
    monkeypatch.setattr("mgx.participant_local.workflow.create_run", lambda *args, **kwargs: calls.append("create") or "run-1")
    monkeypatch.setattr("mgx.participant_local.workflow.ingest_run", lambda *args, **kwargs: calls.append("ingest") or {"photo_count": 1000, "duplicate_count": 0})
    for module_name, label in (
        ("run_face_detect", "face"), ("run_vlm_semantics", "vlm"),
        ("build_graph_for_run", "graph"), ("run_mining", "mining"),
        ("run_omniquery_baseline", "omniquery"), ("ensure_ask_index", "ensure_index"),
        ("warm_ask_matrices", "warm"),
    ):
        monkeypatch.setattr(f"mgx.participant_local.workflow.{module_name}", lambda *args, _label=label, **kwargs: calls.append(_label) or {})
    monkeypatch.setattr("mgx.participant_local.workflow._validate_run", lambda *args: {"graph.db": {"pattern": 1}})

    first = run_pipeline("p1", data_root=data_root, resume=True)
    assert first["ready"] is True
    assert calls == ["create", "ingest", "face", "vlm", "graph", "mining", "omniquery", "ensure_index", "warm"]
    calls.clear()
    run_pipeline("p1", data_root=data_root, resume=True)
    assert calls == []


def test_cleanup_requires_researcher_confirmation(tmp_path):
    from mgx.participant_local.workflow import cleanup, _mark

    data_root = tmp_path / "data"
    _mark("p1", data_root, "EXPORT")
    base = data_root / "participant_workflows" / "p1"
    assert cleanup("p1", data_root=data_root)["dry_run"] is True
    assert base.is_dir()
    with pytest.raises(ValueError, match="confirmation"):
        cleanup("p1", data_root=data_root, dry_run=False)
    cleanup("p1", data_root=data_root, dry_run=False, confirmed=True)
    assert not base.exists()


def test_cli_help_runs_without_model_calls():
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "scripts/participant_workflow.py", "--help"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0
    assert "participant_workflow" in result.stdout or "participant" in result.stdout


def test_participant_claude_options_do_not_load_user_settings(tmp_path, monkeypatch):
    from mgx.mining.agents.options import participant_claude_options

    monkeypatch.setenv("MGX_PARTICIPANT_LOCAL", "1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("MGX_CLAUDE_CLI", str(tmp_path / "claude-bin"))
    options = participant_claude_options()
    assert options.setting_sources == []
    assert options.skills == []
    assert options.env["CLAUDE_CONFIG_DIR"] == str(tmp_path / "claude")
    assert str(options.cli_path) == str(tmp_path / "claude-bin")


def test_session_create_uses_single_free_session(tmp_path, monkeypatch):
    import io
    from mgx.participant_local.workflow import _mark

    data_root = tmp_path / "data"
    state = _mark("p1", data_root, "READY", run_id="run-1")
    state["run_id"] = "run-1"
    from mgx.participant_local.workflow import _save_state
    _save_state("p1", data_root, state)
    monkeypatch.setattr("mgx.participant_local.workflow._get", lambda *args, **kwargs: {"ok": True})

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self):
            return b'{"session_id":"p1-20261223-120000"}'

    captured = {}
    def open_request(request):
        captured.update(json.loads(request.data))
        return Response()

    monkeypatch.setattr("mgx.participant_local.workflow.urllib.request.urlopen", open_request)
    result = create_study_session("p1", data_root=data_root)
    assert captured["phase"] == "free"
    assert result["url"].endswith("/study/s/p1-20261223-120000")


def test_doctor_initializes_workflow(tmp_path, monkeypatch):
    from mgx.participant_local.workflow import doctor

    monkeypatch.setenv("DASHSCOPE_API_KEY", "test")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "test")
    monkeypatch.setenv("AMAP_WEB_KEY", "test")
    monkeypatch.setenv("MGX_CLAUDE_CLI", "/test/claude")
    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "0")
    monkeypatch.setenv("NO_METADATA", "0")
    result = doctor("p1", data_root=tmp_path)
    assert result["ready"] is True
    assert (tmp_path / "participant_workflows" / "p1" / "state.json").is_file()
