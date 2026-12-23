from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
import urllib.parse
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import exifread
from PIL import Image, ImageOps

from mgx.ask.index import ensure_ask_index
from mgx.ask.warm import warm_ask_matrices
from mgx.baseline.runner import run_omniquery_baseline
from mgx.config import DATA_ROOT
from mgx.graph.repository import build_graph_for_run
from mgx.llm import QwenEngine, invoke_engine_json, topic_text_model
from mgx.mining.orchestrator import run_mining
from mgx.photo_io.exif_meta import (
    _gps_from_exifread,
    _gps_from_pil,
    _time_from_exifread,
    _time_from_pil_exif,
)
from mgx.photo_io.ingest import ingest_run
from mgx.photo_io.manifest import create_run, run_dir
from mgx.photo_io.scan import PHOTO_EXTENSIONS, scan_photos
from mgx.pipeline.phases_face_vlm import run_face_detect, run_vlm_semantics

PARTICIPANT_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
LONG_EDGE = 2048
JPEG_QUALITY = 90


class NeedsSupplement(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _base(participant_id: str, data_root: Path) -> Path:
    if not PARTICIPANT_ID.fullmatch(participant_id):
        raise ValueError("invalid participant_id")
    return data_root.expanduser().resolve() / "participant_workflows" / participant_id


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _load_json(path: Path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _state(participant_id: str, data_root: Path) -> dict:
    return _load_json(_base(participant_id, data_root) / "state.json", {"participant_id": participant_id, "stages": {}})


def _save_state(participant_id: str, data_root: Path, state: dict) -> None:
    state["updated_at"] = _now()
    base = _base(participant_id, data_root)
    _write_json(base / "state.json", state)
    run_ids = list(dict.fromkeys([*state.get("run_ids", []), state.get("run_id")]))
    owned = [base]
    owned.extend(run_dir(run_id, data_root=data_root) for run_id in run_ids if run_id)
    if state.get("free_session_id"):
        owned.append(data_root / "study_sessions" / f"{state['free_session_id']}.jsonl")
    _write_json(base / "install_manifest.json", {
        "created_by_workflow": True,
        "participant_id": participant_id,
        "owned_paths": [str(path) for path in owned],
        "server_pid": state.get("server_pid"),
        "updated_at": state["updated_at"],
    })


def _mark(participant_id: str, data_root: Path, stage: str, **values) -> dict:
    state = _state(participant_id, data_root)
    state["current_state"] = stage
    state.setdefault("stages", {})[stage] = {"at": _now(), **values}
    _save_state(participant_id, data_root, state)
    return state


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _raw_metadata(path: Path) -> dict:
    try:
        with path.open("rb") as handle:
            tags = exifread.process_file(handle, details=False)
    except Exception:
        tags = {}
    timestamp = _time_from_exifread(tags) or _time_from_pil_exif(path)
    gps = _gps_from_exifread(tags) or _gps_from_pil(path)
    return {
        "timestamp": timestamp,
        "gps_lat": gps[0] if gps else None,
        "gps_lon": gps[1] if gps else None,
    }


def _eligible(metadata: dict) -> bool:
    lat, lon = metadata.get("gps_lat"), metadata.get("gps_lon")
    return bool(
        metadata.get("timestamp")
        and lat is not None and lon is not None
        and -90 <= lat <= 90 and -180 <= lon <= 180
        and (lat != 0 or lon != 0)
    )


def discover_locations() -> list[Path]:
    home = Path.home()
    candidates = [
        home / "Pictures",
        home / "OneDrive" / "Pictures",
        home / "Pictures" / "Photos Library.photoslibrary",
        home / "DCIM",
    ]
    return [path for path in candidates if path.exists()]


def index_photos(participant_id: str, roots: list[Path], *, data_root: Path = DATA_ROOT) -> dict:
    base = _base(participant_id, data_root)
    base.mkdir(parents=True, exist_ok=True)
    paths = []
    for root in roots:
        paths.extend(scan_photos(photo_dir=root))
    paths = list(dict.fromkeys(paths))
    rows = []
    for path in paths:
        row = {"path": str(path), "bytes": path.stat().st_size, **_raw_metadata(path)}
        try:
            with Image.open(path) as image:
                image.verify()
            row["decode_error"] = ""
        except (OSError, ValueError) as exc:
            row["decode_error"] = str(exc)
        row["eligible"] = _eligible(row) and not row["decode_error"]
        rows.append(row)
    tmp = base / "photo_index.jsonl.tmp"
    tmp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    os.replace(tmp, base / "photo_index.jsonl")
    result = {"total": len(rows), "eligible": sum(row["eligible"] for row in rows), "excluded": sum(not row["eligible"] for row in rows)}
    _mark(participant_id, data_root, "DISCOVER", roots=[str(root) for root in roots], **result)
    return result


def _index_rows(participant_id: str, data_root: Path) -> list[dict]:
    path = _base(participant_id, data_root) / "photo_index.jsonl"
    if not path.is_file():
        raise ValueError("photo index missing; run photos index first")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _span_days(rows: list[dict]) -> int:
    dates = sorted(row["timestamp"][:10] for row in rows)
    return (datetime.fromisoformat(dates[-1]) - datetime.fromisoformat(dates[0])).days if len(dates) > 1 else 0


def recommend_windows(rows: list[dict], limit: int = 3) -> list[dict]:
    eligible = sorted((row for row in rows if row.get("eligible")), key=lambda row: row["timestamp"])
    if len(eligible) < 1000:
        return []
    by_month = {}
    for row in eligible:
        by_month.setdefault(row["timestamp"][:7], []).append(row)
    months = sorted(by_month)
    candidates = {}
    for start in range(len(months)):
        selected = []
        for end in range(start, len(months)):
            selected.extend(by_month[months[end]])
            if len(selected) > 2000:
                break
            if len(selected) < 1000 or _span_days(selected) < 90:
                continue
            start_date = selected[0]["timestamp"][:10]
            end_date = selected[-1]["timestamp"][:10]
            candidates[(start_date, end_date)] = {
                "start": start_date,
                "end": end_date,
                "count": len(selected),
                "span_days": _span_days(selected),
            }
    ranked = sorted(candidates.values(), key=lambda item: (abs(item["count"] - 1500), item["span_days"], item["start"]))
    return ranked[:limit]


def confirm_selection(
    participant_id: str,
    start: str,
    end: str,
    *,
    data_root: Path = DATA_ROOT,
    supplement: bool = False,
) -> dict:
    rows = [row for row in _index_rows(participant_id, data_root) if row.get("eligible") and start <= row["timestamp"][:10] <= end]
    if not supplement and not (1000 <= len(rows) <= 2000):
        raise ValueError("initial selection must contain 1000–2000 eligible photos")
    if not supplement and _span_days(rows) < 90:
        raise ValueError("initial selection must span at least three months")
    if supplement and not rows:
        raise ValueError("supplement contains no eligible photos")
    base = _base(participant_id, data_root)
    selection = _load_json(base / "selection.json", {"photos": []}) if supplement else {"photos": [], "initial_valid": True}
    if supplement and not selection.get("initial_valid"):
        raise ValueError("valid initial selection required before supplement")
    before = len(selection["photos"])
    known = {item["path"] for item in selection["photos"]}
    next_id = max((item["id"] for item in selection["photos"]), default=0) + 1
    for row in rows:
        if row["path"] in known:
            continue
        source = Path(row["path"])
        selection["photos"].append({**row, "id": next_id, "sha256": _sha256(source)})
        next_id += 1
    selection["updated_at"] = _now()
    _write_json(base / "selection.json", selection)
    _mark(participant_id, data_root, "SUPPLEMENT" if supplement else "SELECT", selected=len(selection["photos"]))
    return {"selected": len(selection["photos"]), "added": len(selection["photos"]) - before}


def exclude_photo(participant_id: str, photo_id: int, *, data_root: Path = DATA_ROOT) -> dict:
    base = _base(participant_id, data_root)
    selection = _load_json(base / "selection.json")
    if not selection:
        raise ValueError("selection missing")
    before = len(selection["photos"])
    selection["photos"] = [item for item in selection["photos"] if item["id"] != photo_id]
    if len(selection["photos"]) == before:
        raise ValueError("photo id not selected")
    _write_json(base / "selection.json", selection)
    prepared_path = base / "prepared" / f"{photo_id}.jpg"
    prepared_path.unlink(missing_ok=True)
    if len(selection["photos"]) < 1000 or _span_days(selection["photos"]) < 90:
        _mark(participant_id, data_root, "SUPPLEMENT", selected=len(selection["photos"]))
        raise NeedsSupplement(f"only {len(selection['photos'])} eligible photos remain; supplement required")
    _mark(participant_id, data_root, "SELECT", selected=len(selection["photos"]))
    return {"selected": len(selection["photos"]), "excluded": photo_id}


def prepare_selection(participant_id: str, *, data_root: Path = DATA_ROOT) -> dict:
    base = _base(participant_id, data_root)
    selection = _load_json(base / "selection.json")
    if not selection or not selection.get("photos"):
        raise ValueError("selection missing; run photos confirm first")
    out_dir = base / "prepared"
    out_dir.mkdir(parents=True, exist_ok=True)
    prepared = []
    for item in selection["photos"]:
        source = Path(item["path"])
        if _sha256(source) != item["sha256"]:
            raise ValueError(f"original changed: {source}")
        output = out_dir / f"{item['id']}.jpg"
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((LONG_EDGE, LONG_EDGE), Image.Resampling.LANCZOS)
            exif = image.getexif()
            image.convert("RGB").save(output, "JPEG", quality=JPEG_QUALITY, exif=exif.tobytes())
        copied = _raw_metadata(output)
        if copied["timestamp"] != item["timestamp"]:
            output.unlink(missing_ok=True)
            raise ValueError(f"timestamp mismatch after compression: {source}")
        if copied["gps_lat"] is None or copied["gps_lon"] is None:
            output.unlink(missing_ok=True)
            raise ValueError(f"GPS missing after compression: {source}")
        if abs(copied["gps_lat"] - item["gps_lat"]) > 1e-6 or abs(copied["gps_lon"] - item["gps_lon"]) > 1e-6:
            output.unlink(missing_ok=True)
            raise ValueError(f"GPS mismatch after compression: {source}")
        if _sha256(source) != item["sha256"]:
            raise ValueError(f"original changed during preparation: {source}")
        prepared.append({**item, "path": str(output), "source_path": str(source), "compression": {"long_edge": LONG_EDGE, "quality": JPEG_QUALITY}})
    manifest = {"photos": prepared, "updated_at": _now()}
    _write_json(base / "prepared_manifest.json", manifest)
    _mark(participant_id, data_root, "PREPARE", prepared=len(prepared))
    return {"prepared": len(prepared), "photos": prepared}


def authorize_processing(participant_id: str, *, data_root: Path = DATA_ROOT) -> dict:
    state = _state(participant_id, data_root)
    state["processing_authorized"] = True
    state["current_state"] = "AUTHORIZE_PROCESSING"
    _save_state(participant_id, data_root, state)
    return {"authorized": True}


def _selection_digest(manifest: dict) -> str:
    raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _invoke_text(prompt):
    return invoke_engine_json(QwenEngine(model_name=topic_text_model()), prompt)


def _validate_run(run_id: str, data_root: Path) -> dict:
    base = run_dir(run_id, data_root=data_root)
    for name in ("run.db", "graph.db", "baseline.db"):
        if not (base / name).is_file():
            raise ValueError(f"missing {name}")
    counts = {}
    for name in ("graph.db", "baseline.db"):
        with sqlite3.connect(base / name) as conn:
            counts[name] = dict(conn.execute("SELECT knowledge_type, COUNT(*) FROM akb_knowledge GROUP BY knowledge_type").fetchall())
    if not counts["graph.db"].get("pattern") or not counts["graph.db"].get("baseline") or not counts["baseline.db"].get("omniquery"):
        raise ValueError(f"knowledge validation failed: {counts}")
    if not (base / "ask_matrices").is_dir():
        raise ValueError("Ask matrices missing")
    return counts


def run_pipeline(participant_id: str, *, data_root: Path = DATA_ROOT, resume: bool = False) -> dict:
    base = _base(participant_id, data_root)
    base.mkdir(parents=True, exist_ok=True)
    os.environ["MGX_PARTICIPANT_LOCAL"] = "1"
    os.environ["CLAUDE_CONFIG_DIR"] = str(base / "claude-config")
    os.environ["MGX_INSIGHTFACE_ROOT"] = str(base / "insightface")
    state = _state(participant_id, data_root)
    if not state.get("processing_authorized"):
        raise ValueError("processing authorization required")
    manifest = _load_json(base / "prepared_manifest.json")
    if not manifest or not manifest.get("photos"):
        raise ValueError("prepared photos missing")
    digest = _selection_digest(manifest)
    run_id = state.get("run_id") if resume else None
    completed = set(state.get("completed_stages", [])) if resume else set()
    if not run_id or state.get("selection_digest") != digest:
        run_id = create_run([Path(item["path"]) for item in manifest["photos"]], data_root=data_root)
        completed = set()
        state.update({"run_id": run_id, "selection_digest": digest, "completed_stages": []})
        state["run_ids"] = list(dict.fromkeys([*state.get("run_ids", []), run_id]))
        _save_state(participant_id, data_root, state)
    if "ingest" not in completed:
        result = ingest_run(run_id, data_root=data_root)
        if result["photo_count"] < 1000:
            _mark(participant_id, data_root, "SUPPLEMENT", run_id=run_id, kept=result["photo_count"])
            raise NeedsSupplement(f"only {result['photo_count']} photos remain; supplement eligible photos")
        completed.add("ingest")
        state = _state(participant_id, data_root)
        state["completed_stages"] = sorted(completed)
        _save_state(participant_id, data_root, state)
    stages = [
        ("face", lambda: run_face_detect(run_id, data_root=data_root)),
        ("vlm", lambda: run_vlm_semantics(run_id, data_root=data_root)),
        ("graph", lambda: build_graph_for_run(run_id, data_root=data_root)),
        ("mining", lambda: run_mining(run_id, data_root=data_root)),
        ("omniquery", lambda: run_omniquery_baseline(run_id, data_root=data_root, invoke_text=_invoke_text)),
        ("ask_index", lambda: {"stats": ensure_ask_index(run_id, data_root=data_root), "warmed": warm_ask_matrices(run_id, data_root=data_root)}),
    ]
    for name, call in stages:
        if name in completed:
            continue
        result = call()
        if name == "vlm" and result.get("failed", 0):
            raise RuntimeError(f"VLM incomplete: {result}")
        if name == "mining":
            phases = ((result.get("triple") or {}).get("results") or {})
            if any(not phases.get(phase) for phase in ("stable", "contextual", "evolving")):
                raise RuntimeError(f"pattern mining incomplete: {phases}")
        if name == "omniquery" and (not result.get("knowledge_count") or not result.get("context_count")):
            raise RuntimeError(f"OmniQuery incomplete: {result}")
        completed.add(name)
        state = _state(participant_id, data_root)
        state["completed_stages"] = sorted(completed)
        _save_state(participant_id, data_root, state)
    counts = _validate_run(run_id, data_root)
    _mark(participant_id, data_root, "READY", run_id=run_id, knowledge=counts)
    return {"run_id": run_id, "ready": True, "knowledge": counts}


def _get(url: str, timeout: float = 2) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def create_study_session(participant_id: str, *, data_root: Path = DATA_ROOT, port: int = 5050) -> dict:
    state = _state(participant_id, data_root)
    run_id = state.get("run_id")
    if not run_id or state.get("current_state") not in {"READY", "STUDY"}:
        raise ValueError("run is not READY or STUDY")
    existing_session_id = state.get("free_session_id")
    base_url = f"http://127.0.0.1:{port}"
    try:
        _get(base_url + "/api/health")
    except Exception:
        log_path = _base(participant_id, data_root) / "server.log"
        log = log_path.open("ab")
        process = subprocess.Popen(
            [sys.executable, "scripts/run_server.py", "--port", str(port), "--data-root", str(data_root)],
            stdout=log, stderr=subprocess.STDOUT, cwd=Path(__file__).resolve().parents[2],
        )
        state["server_pid"] = process.pid
        _save_state(participant_id, data_root, state)
        for _ in range(30):
            try:
                _get(base_url + "/api/health")
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("server did not become healthy")
    if existing_session_id:
        return {"session_id": existing_session_id, "phase": "free", "url": f"{base_url}/study/s/{existing_session_id}", "recovered": True}
    request = urllib.request.Request(
        base_url + "/api/study/sessions",
        data=json.dumps({"run_id": run_id, "participant_id": participant_id, "phase": "free", "note": "local participant workflow"}).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(request) as response:
        body = json.loads(response.read().decode("utf-8"))
    session_id = body["session_id"]
    state["free_session_id"] = session_id
    state["current_state"] = "STUDY"
    _save_state(participant_id, data_root, state)
    return {"session_id": session_id, "phase": "free", "url": f"{base_url}/study/s/{session_id}"}


def verify_export(participant_id: str, *, data_root: Path = DATA_ROOT) -> dict:
    export = data_root / "study_exports" / "participants" / participant_id / "participant_export.zip"
    if not export.is_file():
        raise ValueError("participant export missing")
    with zipfile.ZipFile(export) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("export contains duplicate paths")
        required = {
            "README.md", "ratings.csv", "photo_metadata.csv", "knowledge.jsonl",
            "run_manifest.json", "analysis_environment.json",
            "qa_replay_participant.html", "qa_replay_researcher.html",
        }
        session_names = [name for name in names if name.startswith("sessions/") and name.endswith(".jsonl")]
        if not required.issubset(names) or len(session_names) != 1:
            raise ValueError("export must contain the required files and exactly one free session")
        manifest = json.loads(archive.read("manifest.json"))
        state = _state(participant_id, data_root)
        if manifest.get("participant_id") != participant_id or manifest.get("run_ids") != [state.get("run_id")]:
            raise ValueError("export participant/run mismatch")
        listed = {item["path"] for item in manifest["files"]}
        if listed != set(names) - {"manifest.json"}:
            raise ValueError("export manifest file list mismatch")
        events = [json.loads(line) for line in archive.read(session_names[0]).decode("utf-8").splitlines() if line.strip()]
        created = next((event for event in events if event.get("type") == "session_created"), {})
        ended = [event for event in events if event.get("type") == "session_ended"]
        if created.get("phase") != "free" or created.get("participant_id") != participant_id or created.get("run_id") != state.get("run_id"):
            raise ValueError("export session metadata mismatch")
        if not ended or ended[-1].get("by") != "participant":
            raise ValueError("free session was not ended by participant")
        expected_session = state.get("free_session_id")
        if expected_session and session_names[0] != f"sessions/{expected_session}.jsonl":
            raise ValueError("export session does not match workflow")
        for item in manifest["files"]:
            payload = archive.read(item["path"])
            if hashlib.sha256(payload).hexdigest() != item["sha256"]:
                raise ValueError(f"export hash mismatch: {item['path']}")
            if len(payload) != item["bytes"]:
                raise ValueError(f"export size mismatch: {item['path']}")
        names = archive.namelist()
        if any(name.endswith((".db", ".env")) for name in names):
            raise ValueError("export contains forbidden files")
    _mark(participant_id, data_root, "EXPORT", export=str(export), files=len(manifest["files"]))
    return {"export": str(export), "files": len(manifest["files"]), "sha256": _sha256(export)}


def _pid_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def cleanup(participant_id: str, *, data_root: Path = DATA_ROOT, dry_run: bool = True, confirmed: bool = False) -> dict:
    state = _state(participant_id, data_root)
    base = _base(participant_id, data_root)
    ownership = _load_json(base / "install_manifest.json")
    if not ownership or ownership.get("created_by_workflow") is not True:
        raise ValueError("workflow ownership manifest missing")
    paths = [Path(path) for path in ownership.get("owned_paths", [])]
    root = data_root.expanduser().resolve()
    if any(not path.resolve().is_relative_to(root) for path in paths):
        raise ValueError("owned path escapes data root")
    paths = [path for path in paths if path.exists()]
    if dry_run:
        return {"paths": [str(path) for path in paths], "server_pid": state.get("server_pid"), "dry_run": True}
    if not confirmed or state.get("current_state") != "EXPORT":
        raise ValueError("verified export and researcher confirmation required")
    if state.get("server_pid") and _pid_running(state["server_pid"]):
        raise ValueError("stop the workflow server before cleanup")
    if state.get("server_pid"):
        state["server_pid"] = None
        _save_state(participant_id, data_root, state)
    for path in paths:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    return {"removed": [str(path) for path in paths]}


def _probe_credentials() -> dict:
    try:
        QwenEngine(model_name=topic_text_model(), max_retries=0).generate("只回复OK", temperature=0)
    except Exception as exc:
        raise RuntimeError(f"DashScope preflight failed ({type(exc).__name__})") from None
    try:
        base = os.getenv("ANTHROPIC_BASE_URL", "https://api.deepseek.com/anthropic").rstrip("/")
        request = urllib.request.Request(
            base + "/v1/messages",
            data=json.dumps({"model": os.getenv("ANTHROPIC_MODEL", "deepseek-v4-pro"), "max_tokens": 1, "messages": [{"role": "user", "content": "OK"}]}).encode(),
            headers={"Content-Type": "application/json", "x-api-key": os.environ["ANTHROPIC_AUTH_TOKEN"], "anthropic-version": "2023-06-01"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            response.read(1024)
    except Exception as exc:
        raise RuntimeError(f"DeepSeek preflight failed ({type(exc).__name__})") from None
    try:
        query = urllib.parse.urlencode({"key": os.environ["AMAP_WEB_KEY"], "location": "116.397,39.909", "output": "JSON"})
        with urllib.request.urlopen("https://restapi.amap.com/v3/geocode/regeo?" + query, timeout=15) as response:
            payload = json.loads(response.read().decode())
        if str(payload.get("status")) != "1":
            raise ValueError("AMap status")
    except Exception as exc:
        raise RuntimeError(f"AMap preflight failed ({type(exc).__name__})") from None
    return {"dashscope": "ok", "deepseek": "ok", "amap": "ok"}


def doctor(participant_id: str, *, data_root: Path = DATA_ROOT, probe: bool = True) -> dict:
    missing = [name for name in ("DASHSCOPE_API_KEY", "ANTHROPIC_AUTH_TOKEN", "AMAP_WEB_KEY") if not os.getenv(name)]
    if missing:
        raise ValueError("missing keys: " + ", ".join(missing))
    if sys.version_info < (3, 12):
        raise ValueError("Python 3.12+ required")
    truthy = {"1", "true", "yes", "on"}
    if os.getenv("MGX_SKIP_EMBEDDING", "").lower() in truthy or os.getenv("NO_METADATA", "").lower() in truthy:
        raise ValueError("MGX_SKIP_EMBEDDING and NO_METADATA must be 0")
    cli_path = os.getenv("MGX_CLAUDE_CLI") or shutil.which("claude")
    if not cli_path or not Path(cli_path).is_file() or not os.access(cli_path, os.X_OK):
        raise ValueError("executable claude CLI required")
    expected_commit = os.getenv("MGX_FROZEN_COMMIT")
    if expected_commit:
        actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[2], text=True).strip()
        if actual != expected_commit:
            raise ValueError(f"frozen commit mismatch: {actual}")
    probes = _probe_credentials() if probe else {"skipped": True}
    result = {"participant_id": participant_id, "python": sys.version.split()[0], "platform": sys.platform, "claude_cli": cli_path, "services": probes, "ready": True}
    _mark(participant_id, data_root, "INIT", doctor=result)
    return result
