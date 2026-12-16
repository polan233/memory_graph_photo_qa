"""Per-run ask log (ask_log.jsonl) and panel slot assignment."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

LOG_NAME = "ask_log.jsonl"


def assign_slots(query_id: str) -> dict[str, str]:
    """Which method fills which panel; fixed until the blind scoring UI randomizes it per query."""
    return {"left": "graph", "right": "baseline"}


def log_record(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "query_id": result["query_id"],
        "created_at": result["created_at"],
        "question": result["question"],
        "plan": result["plan"],
        "plan_ms": result["plan_ms"],
        "slots": {p["slot"]: p["method"] for p in result["panels"]},
        "panels": {
            p["method"]: {
                "photos": [{"photo_id": x["photo_id"], "expanded": x["expanded"]} for x in p["photos"]],
                "knowledge_ids": [k["id"] for k in p["knowledge"]],
                "answer": p["answer"],
                "cited_photo_ids": p["cited_photo_ids"],
                "cited_knowledge_ids": p["cited_knowledge_ids"],
                "domain_hits": p["domain_hits"],
                "candidate_photo_count": p.get("candidate_photo_count", len(p["photos"])),
                "prompt_batch_count": p.get("prompt_batch_count", 0),
                "prompt_batches": p.get("prompt_batches", []),
                "answer_batch_concurrency": p.get("answer_batch_concurrency", 1),
                "timings": p["timings"],
                "error": p["error"],
            }
            for p in result["panels"]
        },
    }


def append_log(run_path: Path, record: dict[str, Any]) -> None:
    with open(run_path / LOG_NAME, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
