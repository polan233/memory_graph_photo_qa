"""Sweep runner — 将高 divergence 段对分批探索，涵盖语义+绝对时间片段。"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from typing import Any

from claude_agent_sdk import (
    AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient,
    TextBlock, ToolResultBlock, ToolUseBlock, UserMessage,
)
from mgx.mining.agents.options import participant_claude_options
from mgx.mining.agents.EvolvingPatternMiningAgent.prompts import EVOLVING_PATTERN_MINING_SYSTEM_PROMPT
from mgx.mining.knowledge.plain_text import PARTICIPANT_TEXT_RULE
from mgx.mining.agents.EvolvingPatternMiningAgent.tools import (
    TOOL_NAMES, build_evolving_pattern_mcp_server, suggest_exploration_plan,
)
from mgx.graph.schema import connect_graph_db

_DISABLED_BUILTINS = [
    "Bash", "Read", "Write", "Edit", "Glob", "Grep",
    "WebFetch", "WebSearch", "Task", "TodoWrite", "NotebookEdit",
]

RESET = "\033[0m"
CYAN = "\033[36m"
GREEN = "\033[32m"
DIM = "\033[2m"
YELLOW = "\033[33m"


def _truncate(s: str, n: int = 120) -> str:
    s = s.strip()
    return s[:n] + "..." if len(s) > n else s


def _pair_label(p: dict) -> tuple[str, str]:
    """兼容 alias_a/alias_b 和 label_a/label_b 两种格式"""
    a = p.get("alias_a") or p.get("label_a", "?")
    b = p.get("alias_b") or p.get("label_b", "?")
    return a, b


def _pair_line(p: dict) -> str:
    a, b = _pair_label(p)
    return f"  - {a} ({p.get('a_duration','?')}, {p.get('a_range','?')}) -> {b} ({p.get('b_duration','?')}, {p.get('b_range','?')}) divergence={p.get('divergence_hint','?')}"


def _pair_names(pairs: list) -> str:
    return ', '.join(_pair_label(p)[0] + '->' + _pair_label(p)[1] for p in pairs[:3])


def batch_focus(cn_label: str, pair_list: str, pair_count: int) -> str:
    return f"""

## This batch: {cn_label} segment comparison

Only explore these {pair_count} segment pairs, ignore others:

{pair_list}

For each pair: call compare_segments(A, B, "location_alias") + compare_segments(A, B, "ai_event") + compare_segments(A, B, "fuzzy_time").
If any single dimension shows >50% change, or >=2 dimensions each show >30% change -> output_evolving_pattern.
If no significant change -> mark "no change" and continue.
Before each output, self-check: every percentage in summary must come from THIS window pair's compare_segments results (never reuse numbers from other windows); any "合计" figure must equal the sum of the listed items, otherwise drop the 合计.
After all {pair_count} pairs explored, provide self-checklist and stop.

{PARTICIPANT_TEXT_RULE}
"""


async def _run_single_batch(
    graph_db_path: str,
    focus_prompt: str,
    query: str,
    verbose: bool,
) -> dict[str, Any]:
    server = build_evolving_pattern_mcp_server(graph_db_path)
    allowed = [f"mcp__evolving_pattern_mining__{name}" for name in TOOL_NAMES]

    options = participant_claude_options(
        system_prompt=focus_prompt,
        mcp_servers={"evolving_pattern_mining": server},
        allowed_tools=allowed,
        disallowed_tools=list(_DISABLED_BUILTINS),
        strict_mcp_config=True,
        permission_mode="dontAsk",
        max_turns=80,
    )

    turn_count = 0
    tool_call_count = 0
    pattern_count = 0
    pending_tool_name = ""

    async with ClaudeSDKClient(options=options) as client:
        await client.query(query)

        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                turn_count += 1
                for block in message.content:
                    if isinstance(block, TextBlock) and block.text:
                        if verbose:
                            print(block.text, end="", flush=True)
                    elif isinstance(block, ToolUseBlock):
                        tool_call_count += 1
                        pending_tool_name = block.name
                        if "output_evolving_pattern" in block.name:
                            pattern_count += 1
                        if verbose:
                            print(f"\n{CYAN}[tc #{tool_call_count}]{RESET} {YELLOW}{block.name}{RESET}", flush=True)
            elif isinstance(message, UserMessage):
                for block in message.content:
                    if isinstance(block, ToolResultBlock) and verbose:
                        text_parts = []
                        for cb in block.content:
                            if hasattr(cb, "text"):
                                text_parts.append(cb.text)
                        result_text = "".join(text_parts)
                        lines = result_text.strip().split("\n")
                        preview = lines[0] if lines else result_text
                        if preview.strip():
                            print(f"{DIM}[result]{RESET} {GREEN}{pending_tool_name}{RESET} -> {_truncate(preview, 150)}", flush=True)

    return {"turns": turn_count, "tool_calls": tool_call_count, "patterns_output": pattern_count}


async def run_sweep(graph_db_path: str, min_photos: int = 5, max_pairs_per_batch: int = 20, verbose: bool = True) -> dict[str, Any]:
    """Run multi-batch sweep covering alias-based + absolute time segments."""
    if verbose:
        print(f"{DIM}=== Sweep: fetching exploration plan... ==={RESET}", flush=True)

    conn = connect_graph_db(graph_db_path)
    conn.row_factory = sqlite3.Row
    try:
        plan = suggest_exploration_plan(conn, {"min_photos": min_photos})
    finally:
        conn.close()

    # --- alias-based batches (by duration bucket) ---
    same_point     = plan.get("same_point", [])[:max_pairs_per_batch]
    same_short     = plan.get("same_short", [])[:max_pairs_per_batch]
    same_medium    = plan.get("same_medium", [])[:max_pairs_per_batch]
    same_long      = plan.get("same_long", [])[:max_pairs_per_batch]
    same_extended  = plan.get("same_extended", [])[:max_pairs_per_batch]

    # Merge: same_point+same_short → short_range, medium alone, same_long+same_extended → long_range
    short_combined = (same_point + same_short)
    short_combined.sort(key=lambda p: -p.get("divergence_hint", 0))
    long_combined  = (same_long + same_extended)
    long_combined.sort(key=lambda p: -p.get("divergence_hint", 0))

    alias_batches = []
    if same_medium:
        alias_batches.append(("same_medium", same_medium, "same_medium"))
    if short_combined:
        alias_batches.append(("short_range", short_combined[:max_pairs_per_batch], "short_range"))
    if long_combined:
        alias_batches.append(("long_range", long_combined[:max_pairs_per_batch], "long_range"))

    # --- absolute time batches ---
    abs_year        = plan.get("absolute_year", [])[:max_pairs_per_batch]
    abs_month_cross = plan.get("absolute_month_cross_year", [])[:max_pairs_per_batch]
    abs_season_cross = plan.get("absolute_season_cross_year", [])[:max_pairs_per_batch]
    adjacent        = plan.get("adjacent_months", [])[:max_pairs_per_batch]
    half            = plan.get("half_year", [])[:max_pairs_per_batch]
    multi_2m        = plan.get("multi_month_2m", [])[:max_pairs_per_batch]
    multi_3m        = plan.get("multi_month_3m", [])[:max_pairs_per_batch]

    absolute_batches = []
    if abs_year:
        absolute_batches.append(("absolute_year", abs_year, "absolute_year"))
    if abs_month_cross or abs_season_cross:
        combined_cross = (abs_month_cross + abs_season_cross)
        combined_cross.sort(key=lambda p: -p.get("divergence_hint", 0))
        absolute_batches.append(("abs_cross", combined_cross[:max_pairs_per_batch], "abs_cross"))
    if adjacent:
        absolute_batches.append(("adjacent_months", adjacent[:max_pairs_per_batch], "adjacent_months"))
    if half or multi_2m or multi_3m:
        combined_windows = []
        for lst in [half, multi_2m, multi_3m]:
            combined_windows.extend(lst)
        combined_windows.sort(key=lambda p: -p.get("divergence_hint", 0))
        absolute_batches.append(("windows_half", combined_windows[:max_pairs_per_batch], "windows_half"))

    batches = alias_batches + absolute_batches

    per_batch = []
    total_patterns = 0

    for batch_name, pairs, cn_label in batches:
        if not pairs:
            if verbose:
                print(f"{DIM}  [{cn_label}] no pairs, skip{RESET}", flush=True)
            per_batch.append({"batch": batch_name, "pairs": 0, "patterns": 0, "status": "skipped"})
            continue

        pair_list = "\n".join(_pair_line(p) for p in pairs)

        focus_append = batch_focus(cn_label, pair_list, len(pairs))

        query = f"Explore {cn_label} level evolution. First call suggest_exploration_plan, then dive into: {_pair_names(pairs)}..."

        if verbose:
            print(f"\n{DIM}=== Batch [{cn_label}]: {len(pairs)} pairs ==={RESET}", flush=True)

        full_prompt = EVOLVING_PATTERN_MINING_SYSTEM_PROMPT + focus_append
        stats = await _run_single_batch(graph_db_path, full_prompt, query, verbose)

        per_batch.append({
            "batch": batch_name,
            "pairs": len(pairs),
            "patterns": stats["patterns_output"],
            "turns": stats["turns"],
            "tool_calls": stats["tool_calls"],
        })
        total_patterns += stats["patterns_output"]

        if verbose:
            print(f"\n{DIM}  [{cn_label}] done: {stats['patterns_output']} patterns, {stats['turns']} turns{RESET}", flush=True)

    return {"batches": len([b for b in batches if b[1]]), "total_patterns": total_patterns, "per_batch": per_batch}
