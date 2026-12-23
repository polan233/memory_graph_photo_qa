"""Phase 2: Claude-Agent-SDK synthesis agent — 去重合并 + 交叉验证 + 正式输出。"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from mgx.mining.agents.options import participant_claude_options
from mgx.mining.agents.ContextualPatternMiningAgent.prompts import CONTEXTUAL_SYNTHESIS_SYSTEM_PROMPT
from mgx.mining.agents.ContextualPatternMiningAgent.tools import build_contextual_synthesis_mcp_server

_DISABLED_BUILTINS = [
    "Bash", "Read", "Write", "Edit", "Glob", "Grep",
    "WebFetch", "WebSearch", "Task", "TodoWrite", "NotebookEdit",
]

RESET = "\033[0m"
CYAN = "\033[36m"
YELLOW = "\033[33m"
GREEN = "\033[32m"
DIM = "\033[2m"

TOOL_NAMES = ["get_raw_findings", "cross_analyze", "output_contextual_pattern"]


class ContextualSynthesisAgent:
    def __init__(self, graph_db_path: str, raw_findings: list, verbose: bool = True):
        self._graph_db_path = graph_db_path
        self._raw_findings = raw_findings
        self._verbose = verbose

    def run(self) -> dict[str, Any]:
        return asyncio.run(self._run_async())

    def _truncate(self, s: str, n: int = 120) -> str:
        s = s.strip()
        if len(s) <= n:
            return s
        return s[:n] + "…"

    async def _run_async(self) -> dict[str, Any]:
        server = build_contextual_synthesis_mcp_server(self._raw_findings, self._graph_db_path)
        allowed = [f"mcp__contextual_synthesis__{name}" for name in TOOL_NAMES]

        options = participant_claude_options(
            system_prompt=CONTEXTUAL_SYNTHESIS_SYSTEM_PROMPT,
            mcp_servers={"contextual_synthesis": server},
            allowed_tools=allowed,
            disallowed_tools=list(_DISABLED_BUILTINS),
            strict_mcp_config=True,
            permission_mode="dontAsk",
            max_turns=200,
        )

        turn_count = 0
        tool_call_count = 0
        pattern_count = 0
        pending_tool_name = ""

        async with ClaudeSDKClient(options=options) as client:
            if self._verbose:
                print(f"{DIM}═══ Synthesis Agent start ═══{RESET}", flush=True)
                print(f"{DIM}   Raw findings: {len(self._raw_findings)} seeds{RESET}", flush=True)
                print(f"{DIM}   Graph DB: {self._graph_db_path}{RESET}", flush=True)
                print(f"{DIM}   Connecting to LLM...{RESET}", flush=True)

            query = f"开始合成 {len(self._raw_findings)} 个 seed 的 raw findings，去重合并后输出 contextual patterns。"
            await client.query(query)

            async for message in client.receive_response():
                if isinstance(message, AssistantMessage):
                    turn_count += 1
                    for block in message.content:
                        if isinstance(block, TextBlock) and block.text:
                            print(block.text, end="", flush=True)
                        elif isinstance(block, ToolUseBlock):
                            tool_call_count += 1
                            pending_tool_name = block.name
                            if "output_contextual_pattern" in block.name:
                                pattern_count += 1
                            if self._verbose:
                                inp = block.input if isinstance(block.input, dict) else {}
                                args_str = json.dumps(inp, ensure_ascii=False)
                                print(f"\n{CYAN}[tool_call #{tool_call_count}]{RESET} {YELLOW}{block.name}{RESET}({self._truncate(args_str)})", flush=True)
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
                            if len(lines) > 1:
                                preview += f" ... ({len(lines)} lines)"
                            print(f"{DIM}[result  #{tool_call_count}]{RESET} {GREEN}{pending_tool_name}{RESET} → {self._truncate(preview, 200)}", flush=True)

        return {"turns": turn_count, "tool_calls": tool_call_count, "patterns_output": pattern_count}
