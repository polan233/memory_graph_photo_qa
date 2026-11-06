"""Normalized embedding matrices for ask retrieval."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Callable

import numpy as np

_MEMORY: dict[tuple, tuple[list, np.ndarray]] = {}


def clear_matrix_cache() -> None:
    _MEMORY.clear()


def _db_file(conn: sqlite3.Connection) -> Path | None:
    row = conn.execute("PRAGMA database_list").fetchone()
    file = row[2] if row and len(row) > 2 else ""
    if not file:
        return None
    path = Path(file)
    return path if path.is_file() else None


def _stamp(path: Path) -> tuple[str, int, int]:
    stat = path.stat()
    return (str(path.resolve()), stat.st_mtime_ns, stat.st_size)


def _npz_path(db: Path, name: str) -> Path:
    digest = hashlib.sha1(name.encode()).hexdigest()[:12]
    return db.parent / "ask_matrices" / f"{db.stem}-{digest}.npz"


def _read(path: Path):
    if not path.is_file():
        return None
    with np.load(path, allow_pickle=False) as data:
        keys = json.loads(str(data["keys_json"]))
        matrix = np.asarray(data["matrix"], dtype=np.float32)
        return keys, matrix, int(data["mtime"]), int(data["size"])


def _write(path: Path, keys: list, matrix: np.ndarray, mtime: int, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp.npz")
    np.savez(
        tmp,
        keys_json=np.array(json.dumps(keys)),
        matrix=np.asarray(matrix, dtype=np.float32),
        mtime=np.int64(mtime),
        size=np.int64(size),
    )
    tmp.replace(path)


def cached_matrix(
    conn: sqlite3.Connection, name: str, loader: Callable[[], tuple[list, np.ndarray]]
) -> tuple[list, np.ndarray]:
    db = _db_file(conn)
    if db is None:
        return loader()
    stamp = (*_stamp(db), name)
    hit = _MEMORY.get(stamp)
    if hit is not None:
        return hit
    loaded = _read(_npz_path(db, name))
    if loaded is not None and (loaded[2], loaded[3]) == (stamp[1], stamp[2]):
        keys, matrix = loaded[0], loaded[1]
    else:
        keys, matrix = loader()
        matrix = np.asarray(matrix, dtype=np.float32)
        _write(_npz_path(db, name), keys, matrix, stamp[1], stamp[2])
    _MEMORY[stamp] = (keys, matrix)
    return keys, matrix
