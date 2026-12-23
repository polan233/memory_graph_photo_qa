"""Build the minimal analysis and replay export for one participant."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from mgx.baseline.memories import sort_memories
from mgx.baseline.windows import iter_windows
from mgx.photo_io.manifest import run_dir
from mgx.study import qa_replay, store
from mgx.study.export import rating_rows, ratings_csv
from mgx.study.rq3 import _INFO_SQL, _memory, _window_params, load_segments


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _csv_bytes(columns: list[str], rows: list[dict]) -> bytes:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8-sig")


def _baseline_layout(path: Path) -> tuple[dict[int, int], dict[int, int], dict[int, str | None]]:
    conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        size, step, _ = _window_params(conn)
        rows = [dict(row) for row in conn.execute(_INFO_SQL)]
    finally:
        conn.close()
    ordered = sort_memories([_memory(row) for row in rows])
    source_order = {int(item["memory_id"]): index for index, item in enumerate(ordered)}
    exif_times = {int(item["memory_id"]): item.get("time") for item in ordered}
    windows = {}
    for window_index, (_, window) in enumerate(iter_windows(ordered, size, step)):
        for item in window:
            windows[int(item["memory_id"])] = window_index
    return windows, source_order, exif_times


def _photo_metadata(run_id: str, data_root: Path) -> list[dict]:
    base = run_dir(run_id, data_root=data_root)
    segments = load_segments(base / "graph.db")
    windows, source_order, exif_times = _baseline_layout(base / "baseline.db")
    rows = []
    for photo_id in sorted(source_order):
        rows.append({
            "run_id": run_id,
            "photo_id": photo_id,
            "exif_time": exif_times[photo_id] or "",
            "auto_segment": segments.get(photo_id, ""),
            "baseline_window": windows.get(photo_id, ""),
            "source_order": source_order[photo_id],
        })
    return rows


def _knowledge(run_id: str, data_root: Path) -> list[dict]:
    rows = []
    for source, dbname, accepted in (
        ("graph_baseline", "graph.db", {"baseline"}),
        ("pattern", "graph.db", {"pattern"}),
        ("omniquery", "baseline.db", {"omniquery"}),
    ):
        path = run_dir(run_id, data_root=data_root) / dbname
        conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
        try:
            records = conn.execute(
                "SELECT id, knowledge_type, title, summary, knowledge_json FROM akb_knowledge ORDER BY id"
            )
            for knowledge_id, knowledge_type, title, summary, raw_json in records:
                if knowledge_type not in accepted:
                    continue
                original = json.loads(raw_json or "{}")
                rows.append({
                    "run_id": run_id,
                    "source": source,
                    "knowledge_id": knowledge_id,
                    "knowledge_type": knowledge_type,
                    "subtype": original.get("source") or original.get("stage") or "",
                    "title": title or "",
                    "summary": summary or "",
                    "knowledge_json": original,
                })
        finally:
            conn.close()
    return rows


def _environment(states: list[dict], run_ids: list[str]) -> bytes:
    sessions = {}
    for state in states:
        events = store.read_events(state["session_id"], data_root=state["data_root"])
        created = next(event for event in events if event["type"] == "session_created")
        sessions[state["session_id"]] = created.get("environment") or {}
    return _json_bytes({
        "schema_version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "run_ids": run_ids,
        "sessions": sessions,
    })


def _readme(participant_id: str, run_ids: list[str], session_count: int) -> bytes:
    return f"""# 参与者数据导出最小集

- participant_id：{participant_id}
- run_ids：{', '.join(run_ids)}
- session 数：{session_count}
- schema_version：1

本包包含原始 session、评分、照片时段/滑窗、未编码知识、run/分析环境、两种离线回放和校验信息。
不包含题型标签、开放编码本、抽象层级、分析报告、知识评分、完整数据库、向量矩阵或原图。

`sessions/` 和 `ratings.csv` 用于 RQ1/RQ2；`photo_metadata.csv` 用于 RQ3 时段分析；`knowledge.jsonl` 用于 RQ4 后续开放编码。开放编码与统计报告属于后续处理，不在本包中。
""".encode("utf-8")


def _portable_manifest(manifest: dict) -> dict:
    photos = [
        {**entry, "path": f"photos/{entry['id']}"}
        for entry in manifest.get("photos", [])
    ]
    return {**manifest, "photos": photos}


def build_participant_export(
    participant_id: str,
    *,
    data_root: Path,
    exclude_session_ids: set[str] | None = None,
) -> Path:
    excluded = exclude_session_ids or set()
    states = [
        state
        for state in qa_replay.load_states(participant_id, data_root=data_root)
        if state["session_id"] not in excluded
    ]
    if not states:
        raise FileNotFoundError(f"没有参与者 {participant_id} 的 session")
    for state in states:
        state["data_root"] = data_root
    run_ids = sorted({state["run_id"] for state in states})
    out = data_root / "study_exports" / "participants" / participant_id / "participant_export.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_suffix(".tmp")
    files: dict[str, bytes] = {}
    for state in states:
        sid = state["session_id"]
        files[f"sessions/{sid}.jsonl"] = store.session_path(sid, data_root).read_bytes()
    rows = []
    for state in states:
        rows.extend(rating_rows(store.read_events(state["session_id"], data_root=data_root)))
    files["ratings.csv"] = ratings_csv(rows)
    photo_rows = []
    knowledge_rows = []
    run_manifests = {}
    for run_id in run_ids:
        photo_rows.extend(_photo_metadata(run_id, data_root))
        knowledge_rows.extend(_knowledge(run_id, data_root))
        manifest_path = run_dir(run_id, data_root=data_root) / "run_manifest.json"
        run_manifests[run_id] = _portable_manifest(_read_json(manifest_path))
    columns = ["run_id", "photo_id", "exif_time", "auto_segment", "baseline_window", "source_order"]
    files["photo_metadata.csv"] = _csv_bytes(columns, photo_rows)
    files["knowledge.jsonl"] = "".join(
        json.dumps(row, ensure_ascii=False) + "\n" for row in knowledge_rows
    ).encode("utf-8")
    files["run_manifest.json"] = _json_bytes(run_manifests)
    files["analysis_environment.json"] = _environment(states, run_ids)
    for mode in ("participant", "researcher"):
        files[f"qa_replay_{mode}.html"] = qa_replay.render_replay_html(
            participant_id,
            mode=mode,
            data_root=data_root,
            include_practice=True,
            states=states,
        ).encode("utf-8")
    files["README.md"] = _readme(participant_id, run_ids, len(states))
    manifest = {
        "schema_version": 1,
        "participant_id": participant_id,
        "session_ids": sorted(state["session_id"] for state in states),
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "run_ids": run_ids,
        "files": [
            {
                "path": name,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "bytes": len(payload),
            }
            for name, payload in sorted(files.items())
        ],
    }
    files["manifest.json"] = _json_bytes(manifest)
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, payload in sorted(files.items()):
            zf.writestr(name, payload)
    temp.replace(out)
    return out
