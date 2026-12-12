"""Researcher-assigned display names for runs, stored as a small JSON mapping."""

from __future__ import annotations

import json
from pathlib import Path


def _path(data_root: Path) -> Path:
    return Path(data_root) / "run_labels.json"


def load_labels(data_root: Path) -> dict[str, str]:
    path = _path(data_root)
    if not path.is_file():
        return {}
    return {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if isinstance(k, str) and isinstance(v, str)}


def set_label(run_id: str, label: str, data_root: Path) -> dict[str, str]:
    labels = load_labels(data_root)
    label = label.strip()
    if label:
        labels[run_id] = label
    else:
        labels.pop(run_id, None)
    path = _path(data_root)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(labels, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return labels
