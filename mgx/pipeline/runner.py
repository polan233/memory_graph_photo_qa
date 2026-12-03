"""Run pipeline phases in a background thread; write progress.json."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable

from mgx.config import DATA_ROOT
from mgx.graph.repository import build_graph_for_run
from mgx.mining.orchestrator import run_mining
from mgx.photo_io.ingest import ingest_run
from mgx.photo_io.manifest import run_dir
from mgx.pipeline.phases_face_vlm import run_face_detect, run_vlm_semantics
from mgx.pipeline.timings import run_timed

DEFAULT_PHASES = (
    "ingest",
    "face_detect",
    "vlm_semantics",
    "build_graph",
    "knowledge_mining",
)

_lock = threading.Lock()
_active: dict[str, threading.Thread] = {}


def _phase_handlers() -> dict[str, Callable[..., dict]]:
    """Resolve handlers at call time so tests can monkeypatch module attrs."""
    return {
        "ingest": ingest_run,
        "face_detect": run_face_detect,
        "vlm_semantics": run_vlm_semantics,
        "build_graph": build_graph_for_run,
        "knowledge_mining": run_mining,
    }


def progress_path(run_id: str, *, data_root: Path | None = None) -> Path:
    return run_dir(run_id, data_root=data_root or DATA_ROOT) / "progress.json"


def _idle_progress() -> dict[str, Any]:
    return {"phase": "idle", "percent": 0, "message": "", "error": None}


def write_progress(
    run_id: str,
    *,
    phase: str,
    percent: float,
    message: str = "",
    error: str | None = None,
    data_root: Path | None = None,
) -> dict[str, Any]:
    payload = {
        "phase": phase,
        "percent": float(percent),
        "message": message or "",
        "error": error,
    }
    path = progress_path(run_id, data_root=data_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    tmp = path.parent / "progress.json.tmp"
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return payload


def read_progress(run_id: str, *, data_root: Path | None = None) -> dict[str, Any]:
    path = progress_path(run_id, data_root=data_root)
    if not path.is_file():
        return _idle_progress()
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return _idle_progress()


def _run_phases(
    run_id: str,
    phases: list[str],
    *,
    data_root: Path,
) -> None:
    total = len(phases)
    handlers = _phase_handlers()
    try:
        for i, phase in enumerate(phases):
            handler = handlers.get(phase)
            if handler is None:
                raise ValueError(f"Unknown phase: {phase}")
            write_progress(
                run_id,
                phase=phase,
                percent=round(100.0 * i / total, 1),
                message=f"Running {phase}",
                error=None,
                data_root=data_root,
            )
            run_timed(
                run_id,
                phase,
                lambda: handler(run_id, data_root=data_root),
                data_root=data_root,
            )
            write_progress(
                run_id,
                phase=phase,
                percent=round(100.0 * (i + 1) / total, 1),
                message=f"Finished {phase}",
                error=None,
                data_root=data_root,
            )
        write_progress(
            run_id,
            phase="done",
            percent=100,
            message="Pipeline complete",
            error=None,
            data_root=data_root,
        )
    except Exception as exc:
        prev = read_progress(run_id, data_root=data_root)
        write_progress(
            run_id,
            phase=prev.get("phase") or "error",
            percent=prev.get("percent") or 0,
            message=str(exc),
            error=str(exc),
            data_root=data_root,
        )
    finally:
        with _lock:
            _active.pop(run_id, None)


def start_pipeline(
    run_id: str,
    *,
    phases: list[str] | None = None,
    data_root: Path | None = None,
) -> dict[str, Any]:
    root = (data_root or DATA_ROOT).expanduser().resolve()
    selected = list(phases) if phases else list(DEFAULT_PHASES)
    handlers = _phase_handlers()
    for name in selected:
        if name not in handlers:
            raise ValueError(f"Unknown phase: {name}")

    with _lock:
        existing = _active.get(run_id)
        if existing is not None and existing.is_alive():
            return {"run_id": run_id, "status": "already_running", "phases": selected}
        write_progress(
            run_id,
            phase=selected[0],
            percent=0,
            message="Starting pipeline",
            error=None,
            data_root=root,
        )
        thread = threading.Thread(
            target=_run_phases,
            args=(run_id, selected),
            kwargs={"data_root": root},
            daemon=True,
            name=f"mgx-pipeline-{run_id[:8]}",
        )
        _active[run_id] = thread
        thread.start()

    return {"run_id": run_id, "status": "started", "phases": selected}


def is_running(run_id: str) -> bool:
    with _lock:
        t = _active.get(run_id)
        return t is not None and t.is_alive()
