"""Study session ratings CSV and multi-session zip export."""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

from mgx.study import knowledge_export, knowledge_store, outcome, store

COLUMNS = [
    "session_id",
    "participant_id",
    "run_id",
    "phase",
    "turn",
    "question",
    "query_id",
    "status",
    "skip_reason",
    "left_method",
    "graph_upa",
    "graph_upc",
    "baseline_upa",
    "baseline_upc",
    "preference",
    "rule_outcome",
    "graph_failed",
    "baseline_failed",
    "comment",
    "asked_at",
    "submitted_at",
    "rate_ms",
]


def _method_scores(slots: dict, ratings: dict) -> tuple[dict, dict]:
    graph = baseline = None
    for slot in ("left", "right"):
        method = slots[slot]
        scores = ratings[slot]
        if method == "graph":
            graph = scores
        else:
            baseline = scores
    return graph, baseline


def _preference_method(slots: dict, preference: str) -> str:
    if preference == "tie":
        return "tie"
    return slots[preference]


def _empty_scores() -> dict:
    return {
        "graph_upa": "",
        "graph_upc": "",
        "baseline_upa": "",
        "baseline_upc": "",
        "preference": "",
        "rule_outcome": "",
        "rate_ms": "",
        "comment": "",
    }


def _turn_row(state: dict, turn: dict) -> dict:
    shown = turn["answer_shown"]
    slots = shown["slots"]
    methods = shown["methods"]
    row = {
        "session_id": state["session_id"],
        "participant_id": state["participant_id"],
        "run_id": state["run_id"],
        "phase": state["phase"],
        "turn": turn["turn"],
        "question": turn["question"],
        "query_id": shown["query_id"],
        "status": turn["status"],
        "skip_reason": "",
        "left_method": slots["left"],
        "graph_failed": methods["graph"]["error"] is not None,
        "baseline_failed": methods["baseline"]["error"] is not None,
        "asked_at": turn["asked_at"],
        "submitted_at": turn["submitted_at"],
    }
    if turn["status"] == "skipped":
        row["skip_reason"] = turn["skip"]["reason"]
        row.update(_empty_scores())
        return row
    ratings = turn["ratings"]
    graph, baseline = _method_scores(slots, ratings)
    row.update(
        {
            "graph_upa": graph["upa"],
            "graph_upc": graph["upc"],
            "baseline_upa": baseline["upa"],
            "baseline_upc": baseline["upc"],
            "preference": _preference_method(slots, ratings["preference"]),
            "rule_outcome": outcome.rule_outcome(graph, baseline),
            "comment": ratings["comment"],
            "rate_ms": turn["rate_ms"],
        }
    )
    return row


def rating_rows(events: list[dict]) -> list[dict]:
    state = store.fold(events)
    rows = [
        _turn_row(state, turn)
        for turn in state["turns"]
        if turn["status"] in ("submitted", "skipped")
    ]
    rows.sort(key=lambda row: row["turn"])
    return rows


def _csv_cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def ratings_csv(rows: list[dict]) -> bytes:
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({col: _csv_cell(row.get(col)) for col in COLUMNS})
    return buf.getvalue().encode("utf-8")


def export_zip(data_root: Path) -> bytes:
    all_rows: list[dict] = []
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for session_id in store.list_session_ids(data_root):
            path = store.session_path(session_id, data_root)
            zf.writestr(f"sessions/{session_id}.jsonl", path.read_bytes())
            all_rows.extend(rating_rows(store.read_events(session_id, data_root=data_root)))
        all_rows.sort(key=lambda row: (row["session_id"], row["turn"]))
        zf.writestr("ratings.csv", ratings_csv(all_rows))
        for session_id in knowledge_store.list_session_ids(data_root):
            path = knowledge_store.session_path(session_id, data_root)
            zf.writestr(f"knowledge/{session_id}.jsonl", path.read_bytes())
        zf.writestr(
            "knowledge_ratings.csv",
            knowledge_export.ratings_csv(knowledge_export.all_rows(data_root)),
        )
    return out.getvalue()
