"""Environment and path configuration."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

DATA_ROOT = Path(os.getenv("MGX_DATA_ROOT", "data")).expanduser().resolve()
DEFAULT_PHOTO_DIR = Path(
    os.getenv("MGX_DEFAULT_PHOTO_DIR", "/Volumes/Dockcase 2t/long-photo")
).expanduser()
CACHE_ROOT = os.getenv("MGX_CACHE_ROOT", "").strip()
CACHE_ROOT_PATH = Path(CACHE_ROOT).expanduser().resolve() if CACHE_ROOT else None


def runs_root(data_root: Path | None = None) -> Path:
    root = (data_root or DATA_ROOT).expanduser().resolve()
    return root / "runs"
