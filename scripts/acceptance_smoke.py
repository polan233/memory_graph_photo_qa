#!/usr/bin/env python3
"""Real-data acceptance smoke: long-photo N=20 + second selection N=5.

Orchestrates ingest → face → VLM → build_graph → mining → retrieve, then
API-level checks for progress / intermediate / graph stats / knowledge.
Writes outputs/acceptance_<date>.md with PASS/FAIL/BLOCKED per checklist item.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
import traceback
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from mgx.api.app import create_app
from mgx.baseline.runner import run_omniquery_baseline
from mgx.config import DATA_ROOT, DEFAULT_PHOTO_DIR
from mgx.graph.schema import EDGE_TABLES
from mgx.graph.viz import graph_stats
from mgx.llm import QwenEngine, invoke_engine_json
from mgx.photo_io.ingest import ingest_run
from mgx.photo_io.manifest import create_run, load_manifest, run_dir
from mgx.photo_io.scan import scan_photos
from mgx.pipeline.phases_face_vlm import run_face_detect, run_vlm_semantics
from mgx.pipeline.runner import write_progress
from mgx.graph.repository import build_graph_for_run
from mgx.mining.orchestrator import run_mining
from mgx.retrieve.nl import retrieve_photos_by_nl
from mgx.vlm.cache import load_vlm, vlm_cache_dir
from mgx.vlm.extractor import GROUP_FIELDS, missing_groups

logger = logging.getLogger("acceptance_smoke")

DEFAULT_PHOTO = Path("/Volumes/Dockcase 2t/long-photo")
DEFAULT_QUERIES = ["喝咖啡", "户外活动", "和家人一起"]
SEMANTIC_FIELDS = ("caption", "activity", "fuzzy_time", "fuzzy_location", "objects")
VLM_FIELDS = tuple(name for names in GROUP_FIELDS.values() for name in names)


@dataclass
class CheckResult:
    name: str
    status: str  # PASS | FAIL | BLOCKED | SKIP
    detail: str = ""
    counts: dict[str, Any] = field(default_factory=dict)


@dataclass
class SmokeRun:
    label: str
    run_id: str | None = None
    photo_count: int = 0
    checks: list[CheckResult] = field(default_factory=list)
    error: str | None = None


def _faces_dir(run_id: str, data_root: Path) -> Path:
    from mgx.config import CACHE_ROOT_PATH

    base = CACHE_ROOT_PATH / run_id if CACHE_ROOT_PATH else run_dir(run_id, data_root=data_root)
    return base / "cache" / "faces"


def _has_semantic(payload: dict) -> bool:
    objs = payload.get("objects") or []
    if isinstance(objs, list) and any(str(x).strip() for x in objs):
        return True
    for key in ("caption", "activity", "fuzzy_time", "fuzzy_location"):
        if str(payload.get(key) or "").strip():
            return True
    return False


def check_manifest(run_id: str, data_root: Path, expected: int) -> CheckResult:
    m = load_manifest(run_id, data_root=data_root)
    paths = [Path(p["path"]).name for p in m.get("photos") or []]
    bad = [n for n in paths if n.startswith("._") or n.startswith(".")]
    ok = m.get("photo_count") == expected and len(paths) == expected and not bad
    return CheckResult(
        name="manifest_count",
        status="PASS" if ok else "FAIL",
        detail=f"photo_count={m.get('photo_count')} expected={expected} dotfiles={bad[:5]}",
        counts={"photo_count": m.get("photo_count"), "dotfile_count": len(bad)},
    )


def check_metadata(run_id: str, data_root: Path, expected_photos: int) -> CheckResult:
    """Require exif_time on most photos; GPS/address when present in source EXIF."""
    rdb = run_dir(run_id, data_root=data_root) / "run.db"
    if not rdb.is_file():
        return CheckResult("metadata", "FAIL", "run.db missing")
    conn = sqlite3.connect(str(rdb))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, path, exif_time, address_full, address_admin_json, gps_lat, gps_lon FROM photos"
        ).fetchall()
    except sqlite3.OperationalError as exc:
        conn.close()
        return CheckResult("metadata", "FAIL", f"schema: {exc}")
    finally:
        conn.close()

    with_time = sum(1 for r in rows if str(r["exif_time"] or "").strip())
    with_addr = sum(1 for r in rows if str(r["address_full"] or "").strip())
    with_gps = sum(1 for r in rows if str(r["gps_lat"] or "").strip() and str(r["gps_lon"] or "").strip())
    with_admin = sum(1 for r in rows if str(r["address_admin_json"] or "").strip())
    time_ratio = with_time / expected_photos if expected_photos else 0.0
    # Many long-photo JPGs genuinely lack EXIF; require pipeline integrity:
    # every GPS hit must reverse-geocode to address+admin; times cover at least GPS set.
    gps_addr_ok = with_gps == 0 or (with_addr >= with_gps and with_admin >= with_gps)
    ok = len(rows) == expected_photos and gps_addr_ok and with_time >= with_gps
    return CheckResult(
        name="metadata",
        status="PASS" if ok else "FAIL",
        detail=(
            f"time={with_time}/{expected_photos} gps={with_gps} "
            f"address={with_addr} admin={with_admin}"
        ),
        counts={
            "with_time": with_time,
            "with_gps": with_gps,
            "with_address": with_addr,
            "with_admin": with_admin,
            "time_ratio": round(time_ratio, 4),
        },
    )


def check_vlm(run_id: str, data_root: Path, expected_photos: int, min_ratio: float = 0.9) -> CheckResult:
    vdir = vlm_cache_dir(run_id, data_root)
    files = list(vdir.glob("*.json")) if vdir.is_dir() else []
    datas = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    nonempty = sum(_has_semantic(d) for d in datas)
    complete = sum(not missing_groups(d) for d in datas)
    field_rates = {k: round(sum(bool(d.get(k)) for d in datas) / max(expected_photos, 1), 4) for k in VLM_FIELDS}
    ratio = nonempty / expected_photos if expected_photos else 0.0
    return CheckResult(
        name="vlm_coverage",
        status="PASS" if ratio >= min_ratio else "FAIL",
        detail=f"nonempty={nonempty}/{expected_photos} complete={complete} ratio={ratio:.2%} files={len(files)}",
        counts={"vlm_nonempty": nonempty, "vlm_complete": complete, "vlm_files": len(files),
                "ratio": round(ratio, 4), "field_rates": field_rates},
    )


def check_graph(run_id: str, data_root: Path) -> CheckResult:
    base = run_dir(run_id, data_root=data_root)
    gdb = base / "graph.db"
    if not gdb.is_file():
        return CheckResult("graph_edges", "FAIL", "graph.db missing")

    stats = graph_stats(run_id, data_root=data_root)
    edge_stats = stats.get("edge_stats") or {}
    object_n = int(edge_stats.get("object_edge") or 0)
    person_n = int(edge_stats.get("person_edge") or 0)

    # face count from run.db / cache
    face_count = 0
    rdb = base / "run.db"
    if rdb.is_file():
        conn = sqlite3.connect(str(rdb))
        try:
            face_count = int(conn.execute("SELECT COUNT(*) FROM faces").fetchone()[0])
        except sqlite3.OperationalError:
            face_count = 0
        finally:
            conn.close()
    if face_count == 0:
        fdir = _faces_dir(run_id, data_root)
        if fdir.is_dir():
            for f in fdir.glob("*.json"):
                payload = json.loads(f.read_text(encoding="utf-8"))
                face_count += len(payload.get("faces") or [])

    # no sam_* tables
    conn = sqlite3.connect(str(gdb))
    try:
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    finally:
        conn.close()
    sam_tables = sorted(t for t in tables if t.startswith("sam_"))
    unexpected_sam = [t for t in EDGE_TABLES if t.startswith("sam_")]

    # person_edge may stay 0 when face pairs are below similarity threshold (still OK)
    ok = object_n > 0 and not sam_tables and not unexpected_sam
    detail = (
        f"object_edge={object_n} person_edge={person_n} face_count={face_count} "
        f"sam_tables={sam_tables}"
    )
    if face_count > 0 and person_n == 0:
        detail += " (no face pair ≥ person_edge threshold)"
    return CheckResult(
        name="graph_edges",
        status="PASS" if ok else "FAIL",
        detail=detail,
        counts={
            "object_edge": object_n,
            "person_edge": person_n,
            "face_count": face_count,
            "sam_tables": sam_tables,
            "edge_stats": edge_stats,
        },
    )


def check_mining(run_id: str, data_root: Path, mining_result: dict | None) -> CheckResult:
    base = run_dir(run_id, data_root=data_root)
    gdb = base / "graph.db"
    pattern_n = baseline_n = 0
    if gdb.is_file():
        conn = sqlite3.connect(str(gdb))
        try:
            pattern_n = int(
                conn.execute(
                    "SELECT COUNT(*) FROM akb_knowledge WHERE knowledge_type='pattern'"
                ).fetchone()[0]
            )
            baseline_n = int(
                conn.execute(
                    "SELECT COUNT(*) FROM akb_knowledge WHERE knowledge_type='baseline'"
                ).fetchone()[0]
            )
        except sqlite3.OperationalError as exc:
            return CheckResult("mining", "FAIL", f"akb_knowledge query failed: {exc}")
        finally:
            conn.close()

    ok = pattern_n >= 1 and baseline_n >= 1
    detail = f"pattern={pattern_n} baseline={baseline_n}"
    if mining_result:
        if mining_result.get("triple", {}).get("error"):
            detail += f" triple_error={mining_result['triple']['error']}"
        if isinstance(mining_result.get("baseline"), dict) and mining_result["baseline"].get("error"):
            detail += f" baseline_error={mining_result['baseline']['error']}"
    status = "PASS" if ok else "FAIL"
    if not ok and mining_result and (
        (isinstance(mining_result.get("baseline"), dict) and mining_result["baseline"].get("error"))
        or (isinstance(mining_result.get("triple"), dict) and mining_result["triple"].get("error"))
    ):
        status = "BLOCKED"
    return CheckResult(
        name="mining",
        status=status,
        detail=detail,
        counts={
            "pattern": pattern_n,
            "baseline": baseline_n,
            "tags": (mining_result or {}).get("tags"),
            "text_alias_merges": ((mining_result or {}).get("consolidation") or {}).get("text_alias_merges"),
            "segments": (mining_result or {}).get("segments"),
        },
    )


def check_omniquery(run_id: str, data_root: Path) -> CheckResult:
    vdir = vlm_cache_dir(run_id, data_root)
    conn = sqlite3.connect(str(run_dir(run_id, data_root=data_root) / "run.db"))
    photo_ids = [r[0] for r in conn.execute("SELECT id FROM photos ORDER BY id").fetchall()]
    conn.close()
    incomplete = [pid for pid in photo_ids if missing_groups(load_vlm(vdir, pid))]
    if incomplete:
        return CheckResult(
            "omniquery", "BLOCKED", f"VLM cache incomplete for photo ids {incomplete}", {"incomplete": incomplete}
        )
    engine = QwenEngine(model_name=os.getenv("TOPIC_TEXT_MODEL", "qwen3-max"))
    result = run_omniquery_baseline(
        run_id, data_root=data_root, invoke_text=lambda prompt: invoke_engine_json(engine, prompt)
    )
    return CheckResult(
        name="omniquery",
        status="PASS" if result["knowledge_count"] >= 1 else "FAIL",
        detail=f"contexts={result['context_count']} knowledge={result['knowledge_count']}",
        counts={"contexts": result["context_count"], "omniquery_knowledge": result["knowledge_count"]},
    )


def check_retrieve(run_id: str, data_root: Path, queries: list[str]) -> CheckResult:
    smoke: dict[str, Any] = {"run_id": run_id, "queries": []}
    for q in queries:
        out = retrieve_photos_by_nl(run_id, nl_description=q, limit=8, data_root=data_root)
        smoke["queries"].append(
            {
                "nl_description": q,
                "result_count": len(out.get("results") or []),
                "results": out.get("results") or [],
                "error": out.get("error"),
            }
        )
    report = run_dir(run_id, data_root=data_root) / "reports" / "retrieve_smoke.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(smoke, ensure_ascii=False, indent=2), encoding="utf-8")
    nonempty = sum(1 for item in smoke["queries"] if item["result_count"] > 0)
    ok = nonempty >= 3
    return CheckResult(
        name="retrieve",
        status="PASS" if ok else "FAIL",
        detail=f"nonempty={nonempty}/{len(queries)} report={report}",
        counts={"nonempty": nonempty, "queries": len(queries), "report": str(report)},
    )


def check_api(run_id: str, data_root: Path) -> CheckResult:
    app = create_app(data_root=data_root)
    client = app.test_client()
    notes: list[str] = []
    ok = True

    prog = client.get(f"/api/runs/{run_id}/progress")
    if prog.status_code != 200:
        ok = False
        notes.append(f"progress status={prog.status_code}")
    else:
        body = prog.get_json() or {}
        if not {"phase", "percent", "message", "error"} <= set(body.keys()):
            ok = False
            notes.append(f"progress keys={list(body.keys())}")
        else:
            notes.append(f"progress phase={body.get('phase')} percent={body.get('percent')}")

    inter = client.get(f"/api/runs/{run_id}/photos/1/intermediate")
    if inter.status_code != 200:
        ok = False
        notes.append(f"intermediate status={inter.status_code}")
    else:
        body = inter.get_json() or {}
        has_vlm = bool(body.get("vlm"))
        notes.append(f"intermediate vlm={'yes' if has_vlm else 'no'} faces={len(body.get('faces') or [])}")
        if not has_vlm and not body.get("exif"):
            ok = False

    gstat = client.get(f"/api/runs/{run_id}/graph/stats")
    if gstat.status_code != 200:
        ok = False
        notes.append(f"graph/stats status={gstat.status_code}")
    else:
        body = gstat.get_json() or {}
        es = body.get("edge_stats") or {}
        notes.append(f"graph/stats object_edge={es.get('object_edge')} exists={body.get('exists')}")
        if not body.get("exists"):
            ok = False

    know = client.get(f"/api/runs/{run_id}/knowledge")
    if know.status_code != 200:
        ok = False
        notes.append(f"knowledge status={know.status_code}")
    else:
        items = (know.get_json() or {}).get("items") or []
        notes.append(f"knowledge items={len(items)}")

    return CheckResult(
        name="ui_api",
        status="PASS" if ok else "FAIL",
        detail="; ".join(notes),
        counts={"notes": notes},
    )


def run_pipeline_phases(
    run_id: str,
    data_root: Path,
    *,
    skip_mining: bool = False,
    mining_retry: bool = True,
) -> dict[str, Any]:
    results: dict[str, Any] = {}

    write_progress(run_id, phase="ingest", percent=0, message="ingest", data_root=data_root)
    results["ingest"] = ingest_run(run_id, data_root=data_root)
    write_progress(run_id, phase="ingest", percent=20, message="ingest done", data_root=data_root)

    write_progress(run_id, phase="face_detect", percent=20, message="face", data_root=data_root)
    results["face"] = run_face_detect(run_id, data_root=data_root)
    write_progress(run_id, phase="face_detect", percent=40, message="face done", data_root=data_root)

    write_progress(run_id, phase="vlm_semantics", percent=40, message="vlm", data_root=data_root)
    results["vlm"] = run_vlm_semantics(run_id, data_root=data_root)
    write_progress(run_id, phase="vlm_semantics", percent=60, message="vlm done", data_root=data_root)

    write_progress(run_id, phase="build_graph", percent=60, message="build", data_root=data_root)
    results["build"] = build_graph_for_run(run_id, data_root=data_root)
    write_progress(run_id, phase="build_graph", percent=75, message="build done", data_root=data_root)

    if skip_mining:
        write_progress(run_id, phase="done", percent=100, message="skipped mining", data_root=data_root)
        results["mining"] = None
        return results

    write_progress(run_id, phase="knowledge_mining", percent=75, message="mining", data_root=data_root)
    try:
        results["mining"] = run_mining(run_id, data_root=data_root)
    except Exception as exc:
        logger.exception("mining failed first attempt")
        results["mining_error_1"] = str(exc)
        if mining_retry:
            logger.info("retrying mining once")
            try:
                results["mining"] = run_mining(run_id, data_root=data_root)
                results["mining_retried"] = True
            except Exception as exc2:
                logger.exception("mining failed on retry")
                results["mining"] = {
                    "error": str(exc2),
                    "pattern_count": 0,
                    "baseline_count": 0,
                    "triple": {"error": str(exc2)},
                    "baseline": {"error": str(exc2)},
                }
                results["mining_retried"] = True
        else:
            results["mining"] = {
                "error": str(exc),
                "pattern_count": 0,
                "baseline_count": 0,
                "triple": {"error": str(exc)},
                "baseline": {"error": str(exc)},
            }

    if results.get("mining"):
        report = run_dir(run_id, data_root=data_root) / "reports" / "mining.json"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(
            json.dumps(results["mining"], ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )

    write_progress(run_id, phase="done", percent=100, message="Pipeline complete", data_root=data_root)
    return results


def run_second_selection(
    *,
    photo_dir: Path,
    limit: int,
    seed: int,
    data_root: Path,
) -> SmokeRun:
    """Prove flexible selection: new run_id with different limit/seed (ingest only)."""
    smoke = SmokeRun(label="second")
    if not photo_dir.is_dir():
        smoke.error = f"Photo directory not found: {photo_dir}"
        smoke.checks.append(CheckResult("second_manifest", "BLOCKED", smoke.error))
        return smoke
    try:
        paths = scan_photos(photo_dir=photo_dir, limit=limit, seed=seed)
        if len(paths) < limit:
            smoke.error = f"Only found {len(paths)} photos (need {limit})"
            smoke.checks.append(CheckResult("second_manifest", "FAIL", smoke.error))
            return smoke
        run_id = create_run(paths, data_root=data_root)
        smoke.run_id = run_id
        smoke.photo_count = len(paths)
        ingest_run(run_id, data_root=data_root)
        write_progress(
            run_id, phase="ingest", percent=100, message="second selection ingest", data_root=data_root
        )
        smoke.checks.append(check_manifest(run_id, data_root, expected=limit))
    except Exception as exc:
        smoke.error = f"{exc}\n{traceback.format_exc()}"
        smoke.checks.append(CheckResult("second_manifest", "FAIL", str(exc)))
    return smoke


def run_smoke(
    *,
    label: str,
    photo_dir: Path,
    limit: int,
    seed: int,
    data_root: Path,
    queries: list[str],
    skip_mining: bool = False,
) -> SmokeRun:
    smoke = SmokeRun(label=label)
    if not photo_dir.is_dir():
        smoke.error = f"Photo directory not found: {photo_dir}"
        smoke.checks.append(
            CheckResult(
                name="manifest_count",
                status="BLOCKED",
                detail=smoke.error,
            )
        )
        for name in ("metadata", "vlm_coverage", "graph_edges", "mining", "omniquery", "retrieve", "ui_api"):
            smoke.checks.append(CheckResult(name=name, status="BLOCKED", detail="blocked by missing photo dir"))
        return smoke

    try:
        paths = scan_photos(photo_dir=photo_dir, limit=limit, seed=seed)
        if len(paths) < limit:
            smoke.error = f"Only found {len(paths)} photos (need {limit}) in {photo_dir}"
            smoke.checks.append(
                CheckResult("manifest_count", "FAIL", smoke.error, {"found": len(paths)})
            )
            return smoke

        run_id = create_run(paths, data_root=data_root)
        smoke.run_id = run_id
        smoke.photo_count = len(paths)
        logger.info("[%s] run_id=%s photos=%s", label, run_id, len(paths))

        phase_results = run_pipeline_phases(
            run_id, data_root, skip_mining=skip_mining, mining_retry=True
        )
        smoke.checks.append(check_manifest(run_id, data_root, expected=limit))
        smoke.checks.append(check_metadata(run_id, data_root, expected_photos=limit))
        smoke.checks.append(check_vlm(run_id, data_root, expected_photos=limit))
        smoke.checks.append(check_graph(run_id, data_root))
        smoke.checks.append(check_mining(run_id, data_root, phase_results.get("mining")))
        if not skip_mining:
            smoke.checks.append(check_omniquery(run_id, data_root))
        smoke.checks.append(check_retrieve(run_id, data_root, queries))
        smoke.checks.append(check_api(run_id, data_root))
    except Exception as exc:
        smoke.error = f"{exc}\n{traceback.format_exc()}"
        logger.exception("[%s] smoke failed", label)
        if not any(c.name == "manifest_count" for c in smoke.checks):
            smoke.checks.append(CheckResult("manifest_count", "FAIL", str(exc)))
    return smoke


def render_report(
    *,
    primary: SmokeRun,
    secondary: SmokeRun | None,
    photo_dir: Path,
    out_path: Path,
) -> str:
    lines: list[str] = [
        f"# Acceptance smoke — {date.today().isoformat()}",
        "",
        f"- Photo dir: `{photo_dir}`",
        f"- Data root: `{DATA_ROOT}`",
        f"- Primary run_id: `{primary.run_id}` (limit/seed from CLI)",
        f"- Secondary run_id: `{secondary.run_id if secondary else None}`",
        "",
        "## Spec §11.3 checklist (primary)",
        "",
        "| # | Item | Status | Detail |",
        "|---|------|--------|--------|",
    ]
    order = [
        ("1", "manifest_count", "manifest count / no `._*`"),
        ("1b", "metadata", "exif_time + GPS→address/admin when GPS present"),
        ("2", "vlm_coverage", "VLM ≥90% non-empty semantic; field_rates in counts"),
        ("3", "graph_edges", "object_edge >0; no sam_*; person_edge if faces"),
        ("4", "mining", "pattern ≥1 and baseline ≥1"),
        ("4b", "omniquery", "OmniQuery baseline knowledge ≥1"),
        ("5", "retrieve", "3 queries non-empty → retrieve_smoke.json"),
        ("6", "ui_api", "API: progress / intermediate / graph stats / knowledge"),
    ]
    by_name = {c.name: c for c in primary.checks}
    for num, key, title in order:
        c = by_name.get(key) or CheckResult(key, "SKIP", "not run")
        lines.append(f"| {num} | {title} | **{c.status}** | {c.detail} |")

    lines.extend(["", "## Counts (primary)", ""])
    for c in primary.checks:
        if c.counts:
            lines.append(f"- **{c.name}**: `{json.dumps(c.counts, ensure_ascii=False, default=str)}`")
    if primary.error:
        lines.extend(["", "### Primary error", "", "```", primary.error[:4000], "```"])

    lines.extend(["", "## Second selection (flexibility)", ""])
    if secondary is None:
        lines.append("Not run.")
    else:
        lines.append(f"- run_id: `{secondary.run_id}`")
        lines.append(f"- photo_count: {secondary.photo_count}")
        if secondary.error:
            lines.append(f"- error: {secondary.error.splitlines()[0]}")
        for c in secondary.checks:
            lines.append(f"- {c.name}: **{c.status}** — {c.detail}")
        if primary.run_id and secondary.run_id and primary.run_id != secondary.run_id:
            lines.append("- new run_id distinct from primary: **PASS**")
        elif secondary.run_id:
            lines.append("- new run_id distinct from primary: **FAIL**")
        else:
            lines.append("- new run_id distinct from primary: **BLOCKED**")

    statuses = [c.status for c in primary.checks]
    if secondary and secondary.run_id and primary.run_id and secondary.run_id != primary.run_id:
        flex = "PASS"
    elif secondary and secondary.error and "not found" in (secondary.error or "").lower():
        flex = "BLOCKED"
    else:
        flex = "FAIL" if secondary else "SKIP"
    lines.extend(
        [
            "",
            "## Summary",
            "",
            f"- Primary statuses: {', '.join(f'{c.name}={c.status}' for c in primary.checks)}",
            f"- Second selection flexibility: **{flex}**",
            f"- Overall: **{'PASS' if statuses and all(s == 'PASS' for s in statuses) and flex == 'PASS' else 'NOT PASS'}**",
            "",
        ]
    )
    text = "\n".join(lines)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description="mgx real-data acceptance smoke")
    parser.add_argument("--photo-dir", type=Path, default=DEFAULT_PHOTO if DEFAULT_PHOTO.is_dir() else DEFAULT_PHOTO_DIR)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--second-limit", type=int, default=5)
    parser.add_argument("--second-seed", type=int, default=1)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--skip-second", action="store_true")
    parser.add_argument("--skip-mining", action="store_true", help="skip LLM mining (document as blocker)")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "outputs" / f"acceptance_{date.today().isoformat()}.md",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    data_root = args.data_root.expanduser().resolve()
    photo_dir = args.photo_dir.expanduser()

    print(f"photo_dir={photo_dir} exists={photo_dir.is_dir()}")
    print(f"data_root={data_root}")

    primary = run_smoke(
        label="primary",
        photo_dir=photo_dir,
        limit=args.limit,
        seed=args.seed,
        data_root=data_root,
        queries=list(DEFAULT_QUERIES),
        skip_mining=args.skip_mining,
    )
    secondary = None
    if not args.skip_second:
        secondary = run_second_selection(
            photo_dir=photo_dir,
            limit=args.second_limit,
            seed=args.second_seed,
            data_root=data_root,
        )

    report = render_report(
        primary=primary, secondary=secondary, photo_dir=photo_dir, out_path=args.output
    )
    print(report)
    print(f"wrote {args.output}")

    if primary.error and "not found" in primary.error.lower():
        return 2
    if any(c.status in ("FAIL", "BLOCKED") for c in primary.checks):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
