#!/usr/bin/env python3
"""Start the mgx experiment Flask server."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.api.app import create_app
from mgx.config import DATA_ROOT


def main() -> int:
    parser = argparse.ArgumentParser(description="Run mgx experiment web UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5050)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    app = create_app(data_root=args.data_root)
    print(f"mgx UI http://{args.host}:{args.port}/  data_root={args.data_root}")
    app.run(host=args.host, port=args.port, debug=args.debug, threaded=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
