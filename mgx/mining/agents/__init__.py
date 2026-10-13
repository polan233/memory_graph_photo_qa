"""Pattern mining agents (claude-agent-sdk for Stable/Contextual/Evolving, DashScope for per-seed)."""

from pathlib import Path

from dotenv import load_dotenv

# claude-agent-sdk spawns the CLI with os.environ; repo .env ANTHROPIC_* must win over the shell.
load_dotenv(Path(__file__).resolve().parents[3] / ".env", override=True)
