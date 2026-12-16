"""Ask one question against both memory methods and log the side-by-side result."""

from __future__ import annotations

import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from mgx.ask.answer import Generate, answer_question
from mgx.ask.baseline_retrieve import baseline_evidence
from mgx.ask.graph_retrieve import graph_evidence
from mgx.ask.index import embed_unique, ensure_ask_index
from mgx.ask.log import append_log, assign_slots, log_record
from mgx.ask.plan import album_capture_range, make_plan_call, query_texts
from mgx.concurrency import thread_map
from mgx.config import DATA_ROOT, public_path
from mgx.photo_io.manifest import run_dir


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def _env_float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def retrieval_params() -> dict[str, Any]:
    return {
        "photo_batch_size": _env_int(
            "MGX_ASK_PHOTO_BATCH_SIZE", _env_int("MGX_ASK_PHOTO_LIMIT", 96)
        ),
        "knowledge_limit": _env_int("MGX_ASK_KNOWLEDGE_LIMIT", 8),
        "expand_limit": _env_int("MGX_ASK_EXPAND_LIMIT", 4),
        "knowledge_min_score": _env_float("MGX_ASK_KNOWLEDGE_MIN_SCORE", 0.55),
    }


def _retrieve(method: str, db_path: Path, plan: dict, qvec: dict) -> dict[str, Any]:
    params = retrieval_params()
    if method == "graph":
        return graph_evidence(
            db_path, plan, qvec, photo_limit=params["photo_batch_size"],
            expand_limit=params["expand_limit"], knowledge_limit=params["knowledge_limit"],
            knowledge_min_score=params["knowledge_min_score"],
        )
    return baseline_evidence(
        db_path, plan, qvec, photo_limit=params["photo_batch_size"], knowledge_limit=params["knowledge_limit"],
        knowledge_min_score=params["knowledge_min_score"],
    )


_DB_NAMES = {"graph": "graph.db", "baseline": "baseline.db"}


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _panel(method: str, run_id: str, rdir: Path, question: str, plan: dict, qvec: dict, generate: Optional[Generate]) -> dict:
    out: dict[str, Any] = {
        "method": method, "answer": "", "photos": [], "knowledge": [], "cited_photo_ids": [],
        "cited_knowledge_ids": [], "domain_hits": {}, "timings": {}, "error": None,
    }
    db_path = rdir / _DB_NAMES[method]
    if not db_path.is_file():
        out["error"] = f"{db_path.name} not found"
        return out
    try:
        start = time.perf_counter()
        out.update(_retrieve(method, db_path, plan, qvec))
        out["timings"]["retrieve_ms"] = _ms(start)
        for photo in out["photos"]:
            photo["url"] = public_path(f"/media/{run_id}/photo/{photo['photo_id']}")
        start = time.perf_counter()
        out.update(answer_question(
            question, out, generate=generate, batch_size=retrieval_params()["photo_batch_size"],
        ))
        out["timings"]["answer_ms"] = _ms(start)
    except Exception as exc:  # a failing panel must not blank the other one
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def ask(
    run_id: str,
    question: str,
    *,
    data_root: Path | None = None,
    plan_invoke: Optional[Callable[[str], Any]] = None,
    generate: Optional[Generate] = None,
    slots: dict[str, str] | None = None,
) -> dict[str, Any]:
    root = Path(data_root or DATA_ROOT).expanduser().resolve()
    rdir = run_dir(run_id, data_root=root)
    query_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    start = time.perf_counter()
    album_range = album_capture_range(rdir / "run.db")
    plan, plan_call = make_plan_call(question, album_range=album_range, invoke=plan_invoke)
    plan_ms = _ms(start)
    ensure_ask_index(run_id, data_root=root)
    qvec = embed_unique(query_texts(plan))
    slots = slots or assign_slots(query_id)
    panels = thread_map(
        lambda method: _panel(method, run_id, rdir, question, plan, qvec, generate), list(slots.values()), workers=2
    )
    result = {
        "query_id": query_id,
        "created_at": created_at,
        "question": question,
        "plan": plan,
        "plan_ms": plan_ms,
        "plan_call": plan_call,
        "panels": [{"slot": slot, **panel} for slot, panel in zip(slots, panels)],
    }
    append_log(rdir, log_record(result))
    return result
