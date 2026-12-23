import os

from claude_agent_sdk import ClaudeAgentOptions


def participant_claude_options(**kwargs):
    if os.getenv("MGX_PARTICIPANT_LOCAL") != "1":
        return ClaudeAgentOptions(**kwargs)
    kwargs.setdefault("setting_sources", [])
    kwargs.setdefault("skills", [])
    env = dict(kwargs.get("env") or {})
    config_dir = os.getenv("CLAUDE_CONFIG_DIR")
    if config_dir:
        env["CLAUDE_CONFIG_DIR"] = config_dir
    kwargs["env"] = env
    cli_path = os.getenv("MGX_CLAUDE_CLI")
    if cli_path:
        kwargs["cli_path"] = cli_path
    return ClaudeAgentOptions(**kwargs)
