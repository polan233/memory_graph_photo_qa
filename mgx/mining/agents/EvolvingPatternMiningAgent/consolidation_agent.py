"""Consolidation Agent — 读取所有 evolving_pattern，LLM 去重并输出全局叙事。"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from typing import Any

from claude_agent_sdk import (
    AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient,
    TextBlock, ToolResultBlock, ToolUseBlock, UserMessage,
    tool, create_sdk_mcp_server,
)
from mgx.graph.schema import connect_graph_db
from mgx.mining.agents.options import participant_claude_options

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
    return s[:n] + "…" if len(s) > n else s


# ── MCP tools for consolidation ──

def list_all_patterns(conn, args):
    """List all evolving_pattern records from akb_knowledge."""
    rows = conn.execute(
        "SELECT id, title, summary, knowledge_json, confidence, created_at "
        "FROM akb_knowledge WHERE knowledge_type='pattern' AND json_extract(knowledge_json, '$.source')='evolving' "
        "ORDER BY created_at"
    ).fetchall()
    patterns = []
    for r in rows:
        kj = json.loads(r["knowledge_json"]) if r["knowledge_json"] else {}
        patterns.append({
            "id": r["id"],
            "title": r["title"],
            "summary": r["summary"],
            "confidence": r["confidence"],
            "change_dim": kj.get("change_dim", ""),
            "before": kj.get("before", {}),
            "after": kj.get("after", {}),
            "key_shift": kj.get("key_shift", ""),
            "source_segments": kj.get("source_segments", []),
        })
    return {"total": len(patterns), "patterns": patterns}


def delete_pattern(conn, args):
    """Delete a pattern by id. Use when merging duplicates."""
    pattern_id = args["id"]
    conn.execute("DELETE FROM akb_knowledge WHERE id=?", (pattern_id,))
    conn.commit()
    return {"deleted": True, "id": pattern_id}


def build_consolidation_mcp_server(graph_db_path: str):
    def _connect():
        conn = connect_graph_db(graph_db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _make_tool(name, description, param_schema, impl_fn):
        async def wrapper(args):
            conn = _connect()
            try:
                result = impl_fn(conn, args)
                return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
            finally:
                conn.close()
        return tool(name, description, param_schema)(wrapper)

    t1 = _make_tool("list_all_patterns", "列出所有 evolving_pattern 记录。", {}, list_all_patterns)
    t2 = _make_tool("delete_pattern", "删除一条 pattern（用于合并重复）。param: id。", {"id": str}, delete_pattern)
    return create_sdk_mcp_server(name="consolidation", version="0.1.0", tools=[t1, t2])


# ── Consolidation prompt ──

CONSOLIDATION_PROMPT = """
## 任务：去重 + 合并演化规律

你收到一批由 sweep 批次探索产生的 evolving patterns。可能存在重复：相同时间段、相同方向的变化，由不同批次重复发现。

### 步骤

1. **调用 list_all_patterns()** 获取所有 pattern
2. **逐对比对**：识别重复 pattern。判断标准：
   - 时间段重叠 >70%（如 "暑假→复旦开会" 与 "去年暑假→复旦开会"）
   - **等价别名**：如果 title 中的语义别名不同但时间范围重叠 >70%，视为重复（如 "暑假→复旦开会时" 与 "2025年暑假→复旦开会时" 时间重叠 >70% → 保留一条）
   - 且 change_dim 相同（都是 lifestyle 或都是 activity）
   - 且 key_shift 方向一致
3. **保留 confidence 最高的一条**，删除其他：
   - 调 delete_pattern(id) 删除被合并的 pattern
   - **不要删除保留的那条**
4. **检查遗漏**：合并后 ≥ 3 个不同粒度（跨年/中段/短段/长段）？覆盖 ≥ 3 个 change_dim？
   如果不是 → 标注原因（如"该粒度无显著变化"）
5. **输出最终总结**：列出所有保留的 pattern（title + 一句话）+ 按时间线排列的全局叙事

### 输出格式

最终输出：
```
## 去重后演化规律（N 条）

| # | 标题 | 变化维度 | 置信度 |
|---|------|----------|--------|
| 1 | ... | ... | ... |

## 全局叙事
（按时间线排列所有 pattern，产出连贯故事）
```
"""


class ConsolidationAgent:
    """Read evolving_patterns, LLM dedup, produce final narrative."""

    def __init__(self, graph_db_path: str, verbose: bool = True):
        self._graph_db_path = graph_db_path
        self._verbose = verbose

    def run(self) -> dict[str, Any]:
        return asyncio.run(self._run_async())

    async def _run_async(self):
        if self._verbose:
            print(f"{DIM}═══ Consolidation start ═══{RESET}", flush=True)

        server = build_consolidation_mcp_server(self._graph_db_path)
        allowed = ["mcp__consolidation__list_all_patterns", "mcp__consolidation__delete_pattern"]

        options = participant_claude_options(
            system_prompt=CONSOLIDATION_PROMPT,
            mcp_servers={"consolidation": server},
            allowed_tools=allowed,
            disallowed_tools=list(_DISABLED_BUILTINS),
            strict_mcp_config=True,
            permission_mode="dontAsk",
            max_turns=80,
        )

        turn_count = 0
        deleted_count = 0
        pending_name = ""

        async with ClaudeSDKClient(options=options) as client:
            await client.query("开始去重演化规律。先调 list_all_patterns 查看所有 pattern。")

            async for message in client.receive_response():
                if isinstance(message, AssistantMessage):
                    turn_count += 1
                    for block in message.content:
                        if isinstance(block, TextBlock) and block.text:
                            if self._verbose:
                                print(block.text, end="", flush=True)
                        elif isinstance(block, ToolUseBlock):
                            pending_name = block.name
                            if "delete_pattern" in block.name:
                                deleted_count += 1
                            if self._verbose:
                                inp = block.input if isinstance(block.input, dict) else {}
                                print(f"\n{CYAN}[tc]{RESET} {YELLOW}{block.name}{RESET}({json.dumps(inp, ensure_ascii=False)})", flush=True)
                elif isinstance(message, UserMessage):
                    for block in message.content:
                        if isinstance(block, ToolResultBlock) and self._verbose:
                            text_parts = []
                            for cb in block.content:
                                if hasattr(cb, "text"):
                                    text_parts.append(cb.text)
                            result_text = "".join(text_parts)
                            lines = result_text.strip().split("\n")
                            preview = lines[0] if lines else result_text
                            if preview.strip():
                                print(f"{DIM}[result]{RESET} {GREEN}{pending_name}{RESET} → {_truncate(preview, 150)}", flush=True)

        # Count remaining
        conn = connect_graph_db(self._graph_db_path)
        conn.row_factory = sqlite3.Row
        try:
            remaining = conn.execute(
                "SELECT COUNT(*) FROM akb_knowledge WHERE knowledge_type='pattern' AND json_extract(knowledge_json, '$.source')='evolving'"
            ).fetchone()[0]
        finally:
            conn.close()

        return {"turns": turn_count, "deleted": deleted_count, "remaining": remaining}
