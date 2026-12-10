from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mgx.mining.agents.ContextualPatternMiningAgent.per_seed_agent import run_per_seed_phase
from mgx.mining.agents.ContextualPatternMiningAgent.synthesis_agent import ContextualSynthesisAgent
from mgx.mining.agents.EvolvingPatternMiningAgent.consolidation_agent import ConsolidationAgent as EvoConsolidationAgent
from mgx.mining.agents.EvolvingPatternMiningAgent.sweep_runner import run_sweep
from mgx.mining.agents.PatternConsolidationAgent.agent import PatternConsolidationAgent
from mgx.mining.agents.StablePatternMiningAgent.stable_pattern_mining_agent import StablePatternMiningAgent
from mgx.mining.knowledge.plain_text import rewrite_pattern_text

logger = logging.getLogger(__name__)


def _write_report_json(graph_db_path: str, name: str, data) -> None:
    reports = Path(graph_db_path).parent / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    tmp = reports / f".{name}.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(reports / name)


def _collect_patterns(graph_conn: sqlite3.Connection, *, since: str) -> list[dict[str, Any]]:
    """读取本轮 agent 写入的 patterns（created_at 不早于 since，ISO 格式字符串比较）。"""
    rows = graph_conn.execute(
        "SELECT title, summary, knowledge_json, confidence FROM akb_knowledge "
        "WHERE knowledge_type='pattern' AND created_at >= ?",
        (since,),
    ).fetchall()
    return [
        {
            "title": r[0],
            "summary": r[1],
            "knowledge_json": __import__("json").loads(r[2]) if isinstance(r[2], str) else r[2],
            "confidence": float(r[3]) if r[3] is not None else 0.5,
        }
        for r in rows
    ]


def run_triple_pattern_mining(graph_db_path: str) -> dict[str, Any]:
    mining_started = datetime.now(timezone.utc).isoformat()
    results = {"stable": None, "contextual": None, "evolving": None}
    new_patterns: list[dict[str, Any]] = []

    # 1. Stable
    try:
        results["stable"] = StablePatternMiningAgent(graph_db_path, verbose=False).run()
    except Exception:
        logger.exception("stable pattern mining failed")

    # 2. Contextual
    try:
        import asyncio

        raw_findings = asyncio.run(run_per_seed_phase(graph_db_path, max_concurrency=5, verbose=False))
        _write_report_json(graph_db_path, "contextual_raw_findings.json", {
            "seeds_with_findings": len(raw_findings),
            "total_findings": sum(len(r.get("findings", [])) for r in raw_findings),
            "findings": raw_findings,
        })
        results["contextual"] = ContextualSynthesisAgent(graph_db_path, raw_findings, verbose=False).run()
    except Exception:
        logger.exception("contextual pattern mining failed")

    # 3. Evolving
    try:
        import asyncio

        asyncio.run(run_sweep(graph_db_path, min_photos=3, max_pairs_per_batch=20, verbose=False))
        EvoConsolidationAgent(graph_db_path, verbose=False).run()
        results["evolving"] = {"patterns_output": "sweep_complete"}
    except Exception:
        logger.exception("evolving pattern mining failed")

    # 4. Consolidation
    try:
        from mgx.graph.schema import connect_graph_db

        with connect_graph_db(graph_db_path) as graph_conn:
            graph_conn.row_factory = sqlite3.Row
            new_patterns = _collect_patterns(graph_conn, since=mining_started)
            cons = PatternConsolidationAgent(graph_db_path)
            stats = cons.merge(new_patterns)
    except Exception:
        logger.exception("pattern consolidation failed")
        stats = {"merged": 0, "new": 0, "superseded": 0, "kept": 0}

    plain = rewrite_pattern_text(graph_db_path)
    return {"results": results, "consolidation": stats, "plain_text": plain}
