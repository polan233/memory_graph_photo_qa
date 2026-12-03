"""Append-only per-run stage timings in reports/timings.json."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from mgx.config import DATA_ROOT
from mgx.photo_io.manifest import run_dir

PHASE_ORDER = (
    "ingest",
    "face_detect",
    "vlm_semantics",
    "build_graph",
    "knowledge_mining",
    "omniquery_baseline",
    "ask_index",
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _perf() -> float:
    return time.perf_counter()


def timings_path(run_id: str, *, data_root: Path | None = None) -> Path:
    return run_dir(run_id, data_root=data_root or DATA_ROOT) / "reports" / "timings.json"


def load_timings(run_id: str, *, data_root: Path | None = None) -> list[dict]:
    path = timings_path(run_id, data_root=data_root)
    if not path.is_file():
        return []
    return list(json.loads(path.read_text(encoding="utf-8"))["records"])


def photo_count_from_result(result: Any) -> int | None:
    if not isinstance(result, dict):
        return None
    for key in ("photo_count", "node_count"):
        value = result.get(key)
        if type(value) is int:
            return value
    return None


def append_timing(
    run_id: str,
    *,
    phase: str,
    started_at: str,
    ended_at: str,
    duration_s: float,
    result: str,
    error: str | None,
    photo_count: int | None,
    data_root: Path | None = None,
) -> dict[str, Any]:
    if result not in ("ok", "error"):
        raise ValueError(f"Unknown timing result: {result}")
    record = {
        "phase": phase,
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_s": duration_s,
        "result": result,
        "error": error,
        "photo_count": photo_count,
    }
    path = timings_path(run_id, data_root=data_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    records = load_timings(run_id, data_root=data_root)
    records.append(record)
    text = json.dumps({"records": records}, ensure_ascii=False, indent=2)
    tmp = path.parent / "timings.json.tmp"
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return record


def run_timed(
    run_id: str,
    phase: str,
    fn: Callable[[], Any],
    *,
    data_root: Path | None = None,
) -> Any:
    started = _now()
    t0 = _perf()
    try:
        result = fn()
    except Exception as exc:
        _finish(run_id, phase, started, t0, "error", str(exc), None, data_root=data_root)
        raise
    _finish(
        run_id,
        phase,
        started,
        t0,
        "ok",
        None,
        photo_count_from_result(result),
        data_root=data_root,
    )
    return result


def _finish(
    run_id: str,
    phase: str,
    started: datetime,
    t0: float,
    result: str,
    error: str | None,
    photo_count: int | None,
    *,
    data_root: Path | None,
) -> None:
    append_timing(
        run_id,
        phase=phase,
        started_at=started.isoformat(),
        ended_at=_now().isoformat(),
        duration_s=round(_perf() - t0, 3),
        result=result,
        error=error,
        photo_count=photo_count,
        data_root=data_root,
    )


def latest_records(records: list[dict]) -> list[dict]:
    latest: dict[str, dict] = {}
    extra: list[str] = []
    for record in records:
        phase = record["phase"]
        if phase not in latest and phase not in PHASE_ORDER:
            extra.append(phase)
        latest[phase] = record
    names = [name for name in PHASE_ORDER if name in latest]
    names.extend(extra)
    return [latest[name] for name in names]


def format_report(records: list[dict]) -> str:
    chosen = latest_records(records)
    if not chosen:
        return "no timings\n"
    lines = ["phase\tresult\tduration_s\tphoto_count\terror"]
    total = 0.0
    for record in chosen:
        total += float(record["duration_s"])
        photos = "" if record.get("photo_count") is None else str(record["photo_count"])
        error = record.get("error") or ""
        lines.append(
            f"{record['phase']}\t{record['result']}\t{float(record['duration_s']):.3f}\t{photos}\t{error}"
        )
    lines.append(f"total\t\t{total:.3f}\t\t")
    return "\n".join(lines) + "\n"
