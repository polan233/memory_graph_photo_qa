import sqlite3

import numpy as np
import pytest

from mgx.ask.matrix_cache import cached_matrix, clear_matrix_cache


def _db(tmp_path):
    path = tmp_path / "graph.db"
    sqlite3.connect(path).close()
    return sqlite3.connect(path)


def test_cached_matrix_uses_disk_after_memory_clear(tmp_path):
    conn = _db(tmp_path)
    calls = {"n": 0}

    def load():
        calls["n"] += 1
        return [1, "k"], np.ones((2, 2), dtype=np.float32)

    keys, matrix = cached_matrix(conn, "units", load)
    assert calls["n"] == 1
    assert keys == [1, "k"]
    assert matrix.shape == (2, 2)
    clear_matrix_cache()
    keys2, matrix2 = cached_matrix(conn, "units", load)
    assert calls["n"] == 1
    assert keys2 == [1, "k"]
    assert matrix2.shape == (2, 2)
    conn.close()


def test_cached_matrix_reloads_when_db_file_changes(tmp_path):
    path = tmp_path / "graph.db"
    sqlite3.connect(path).close()
    conn = sqlite3.connect(path)
    calls = {"n": 0}

    def load():
        calls["n"] += 1
        return [calls["n"]], np.zeros((1, 1), dtype=np.float32)

    cached_matrix(conn, "units", load)
    path.write_bytes(path.read_bytes() + b" ")
    clear_matrix_cache()
    keys, _ = cached_matrix(conn, "units", load)
    assert calls["n"] == 2
    assert keys == [2]
    conn.close()


def test_memory_connection_loads_every_time():
    conn = sqlite3.connect(":memory:")
    calls = {"n": 0}

    def load():
        calls["n"] += 1
        return [], np.zeros((0, 0), dtype=np.float32)

    cached_matrix(conn, "units", load)
    cached_matrix(conn, "units", load)
    assert calls["n"] == 2
    conn.close()
