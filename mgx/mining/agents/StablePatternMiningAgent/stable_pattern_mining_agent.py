from __future__ import annotations

import asyncio
import json
import os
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
from mgx.mining.agents.StablePatternMiningAgent.prompts import STABLE_PATTERN_MINING_SYSTEM_PROMPT
from mgx.mining.agents.StablePatternMiningAgent.tools import TOOL_NAMES, build_stable_pattern_mcp_server

_DISABLED_BUILTINS = [
    "Bash", "Read", "Write", "Edit", "Glob", "Grep",
    "WebFetch", "WebSearch", "Task", "TodoWrite", "NotebookEdit",
]

RESET = "\033[0m"
CYAN = "\033[36m"
YELLOW = "\033[33m"
GREEN = "\033[32m"
DIM = "\033[2m"


class StablePatternMiningAgent:
    """Stable Pattern Mining Agent."""

    def __init__(self, graph_db_path: str, verbose: bool = True):
        self._graph_db_path = graph_db_path
        self._verbose = verbose

    def run(self) -> dict[str, Any]:
        return asyncio.run(self._run_async())

    def _truncate(self, s: str, n: int = 120) -> str:
        s = s.strip()
        if len(s) <= n:
            return s
        return s[:n] + "…"

    async def _run_async(self) -> dict[str, Any]:
        if self._verbose:
            model = os.getenv("ANTHROPIC_MODEL", "unknown")
            base = os.getenv("ANTHROPIC_BASE_URL", "unknown")
            token_set = bool(os.getenv("ANTHROPIC_AUTH_TOKEN"))
            print(f"{DIM}═══ Agent start ═══{RESET}", flush=True)
            print(f"{DIM}   Graph DB: {self._graph_db_path}{RESET}", flush=True)
            print(f"{DIM}   LLM: {model} @ {base} (token={'OK' if token_set else 'MISSING'}){RESET}", flush=True)
            print(f"{DIM}   Building MCP server...{RESET}", flush=True)

        server = build_stable_pattern_mcp_server(self._graph_db_path)
        allowed = [f"mcp__stable_pattern_mining__{name}" for name in TOOL_NAMES]

        if self._verbose:
            print(f"{DIM}   Creating ClaudeAgentOptions...{RESET}", flush=True)

        options = participant_claude_options(
            system_prompt=STABLE_PATTERN_MINING_SYSTEM_PROMPT,
            mcp_servers={"stable_pattern_mining": server},
            allowed_tools=allowed,
            disallowed_tools=list(_DISABLED_BUILTINS),
            strict_mcp_config=True,
            permission_mode="dontAsk",
            max_turns=120,
        )

        turn_count = 0
        tool_call_count = 0
        pattern_count = 0
        pending_tool_name = ""

        if self._verbose:
            print(f"{DIM}   Opening ClaudeSDKClient...{RESET}", flush=True)

        async with ClaudeSDKClient(options=options) as client:
            if self._verbose:
                print(f"{DIM}   Sending query...{RESET}", flush=True)
            await client.query("开始探索用户的照片图谱，发现稳定规律。")

            async for message in client.receive_response():
                if isinstance(message, AssistantMessage):
                    turn_count += 1
                    for block in message.content:
                        if isinstance(block, TextBlock) and block.text:
                            print(block.text, end="", flush=True)
                        elif isinstance(block, ToolUseBlock):
                            tool_call_count += 1
                            pending_tool_name = block.name
                            if "output_stable_pattern" in block.name:
                                pattern_count += 1
                            if self._verbose:
                                inp = block.input if isinstance(block.input, dict) else {}
                                args_str = json.dumps(inp, ensure_ascii=False)
                                print(f"\n{CYAN}[tool_call #{tool_call_count}]{RESET} {YELLOW}{block.name}{RESET}({self._truncate(args_str)})", flush=True)
                elif isinstance(message, UserMessage):
                    for block in message.content:
                        if isinstance(block, ToolResultBlock) and self._verbose:
                            content = block.content
                            if isinstance(content, str):
                                result_text = content
                            elif isinstance(content, list):
                                result_text = json.dumps(content, ensure_ascii=False)
                            else:
                                result_text = str(content) if content else "(empty)"
                            lines = result_text.strip().split("\n")
                            preview = lines[0] if lines else result_text
                            if len(lines) > 1:
                                preview += f" ... ({len(lines)} lines)"
                            tid = getattr(block, 'tool_use_id', '?')
                            print(f"{DIM}[result #{tool_call_count}]{RESET} {GREEN}{pending_tool_name}{RESET}({self._truncate(tid, 20)}) → {self._truncate(preview, 300)}", flush=True)

        return {"turns": turn_count, "tool_calls": tool_call_count, "patterns_output": pattern_count}

