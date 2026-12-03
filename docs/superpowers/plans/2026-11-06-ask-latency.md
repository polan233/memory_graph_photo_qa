# Ask 时延优化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 Ask 检索向量从每次提问解析 JSON 改成按库文件缓存的 float32 矩阵，并让地点域复用已经算好的查询向量。

**Architecture:** `mgx/ask/matrix_cache.py` 负责进程内和 `ask_matrices/*.npz` 两级缓存。`graph_unit_vectors`、`baseline_field_vectors`、知识向量都走它。图谱地点域先做地名匹配，没有命中再用缓存矩阵和 `qvec`。

**Tech Stack:** Python 3.12，numpy，SQLite，pytest。测试命令用 `/opt/homebrew/Caskroom/miniconda/base/envs/remiassist/bin/python -m pytest`。

## Global Constraints

- 拆解默认 `qwen3.6-flash`（`MGX_ASK_PLAN_MODEL`），回答默认 `qwen3.8-flash`（`MGX_ASK_ANSWER_MODEL`），两处 `enable_thinking=False`
- `answer_question` 不读取、不发送照片图像
- 不修改 `mgx.retrieve.nl._addr_hits`
- 不修改边权、交叉选片、`MGX_ASK_KNOWLEDGE_LIMIT` 默认 8、`MGX_ASK_KNOWLEDGE_MIN_SCORE` 默认 0.55、`search_knowledge` 的 `min_score` 默认 0.0
- 分数绝对差不超过 `1e-4`。同分键的顺序不要求一致
- 不新增 try/except
- 提交只包含该任务列出的文件。工作区里其他已修改文件不要加入提交
- 测试在 `/Users/polan/memory_graph_experiment` 运行

---

### Task 1: 提交已经落地的快速回答路径

**Files:**
- Modify: `mgx/llm.py`
- Modify: `mgx/ask/plan.py`
- Modify: `mgx/ask/answer.py`
- Modify: `tests/test_ask_plan.py`
- Modify: `tests/test_ask_answer.py`
- Modify: `tests/test_llm_backoff.py`
- Modify: `.claude/wikis/local-memory_graph_experiment/systems/photo-qa.md`
- Modify: `.claude/wikis/local-memory_graph_experiment/traces/ask-question.md`

**Interfaces:**
- Consumes: 工作区里已经写好的上述文件
- Produces: 这些行为被提交，后续任务不要改回去

- [ ] **Step 1: 确认现有测试已经覆盖行为**

不要改这些文件的逻辑。运行：

```bash
/opt/homebrew/Caskroom/miniconda/base/envs/remiassist/bin/python -m pytest tests/test_ask_plan.py tests/test_ask_answer.py tests/test_llm_backoff.py -q --tb=short
```

Expected: PASS

- [ ] **Step 2: 只提交列出的文件**

```bash
git add mgx/llm.py mgx/ask/plan.py mgx/ask/answer.py tests/test_ask_plan.py tests/test_ask_answer.py tests/test_llm_backoff.py .claude/wikis/local-memory_graph_experiment/systems/photo-qa.md .claude/wikis/local-memory_graph_experiment/traces/ask-question.md
git commit -m "$(cat <<'EOF'
feat(ask): answer from photo text with thinking off

Use a small planner and qwen3.8-flash for answers, both with thinking disabled, so Ask no longer waits on vision tokens.

EOF
)"
git status --short
```

Expected: 上述文件不再出现在未提交列表。其他已修改文件仍保持未提交。

---

### Task 2: 矩阵缓存

**Files:**
- Create: `mgx/ask/matrix_cache.py`
- Test: `tests/test_ask_matrix_cache.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `clear_matrix_cache() -> None`
  - `cached_matrix(conn, name: str, loader) -> tuple[list, numpy.ndarray]`
  - `loader()` 返回 `(keys, matrix)`。`keys` 是 JSON 可编码的列表。`matrix` 是 float 数组

- [ ] **Step 1: 写失败测试**

创建 `tests/test_ask_matrix_cache.py`：

```python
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
```

- [ ] **Step 2: 运行测试确认失败**

```bash
/opt/homebrew/Caskroom/miniconda/base/envs/remiassist/bin/python -m pytest tests/test_ask_matrix_cache.py -q --tb=short
```

Expected: FAIL，`mgx.ask.matrix_cache` 无法导入

- [ ] **Step 3: 写实现**

创建 `mgx/ask/matrix_cache.py`：

```python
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
```

- [ ] **Step 4: 测试通过**

```bash
/opt/homebrew/Caskroom/miniconda/base/envs/remiassist/bin/python -m pytest tests/test_ask_matrix_cache.py -q --tb=short
```

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add mgx/ask/matrix_cache.py tests/test_ask_matrix_cache.py
git commit -m "$(cat <<'EOF'
feat(ask): cache normalized retrieval matrices

EOF
)"
```

---

### Task 3: 三处向量读取走缓存

**Files:**
- Modify: `mgx/ask/index.py`
- Test: `tests/test_ask_index.py`

**Interfaces:**
- Consumes: `cached_matrix`、`clear_matrix_cache`
- Produces:
  - `graph_unit_vectors(conn, kinds, *, model=TEXT_EMBED_MODEL) -> tuple[list[int], ndarray]`
  - `baseline_field_vectors(conn, fields, *, model=TEXT_EMBED_MODEL) -> tuple[list[int], ndarray]`
  - `knowledge_matrix(conn, knowledge_types, *, model=TEXT_EMBED_MODEL) -> tuple[list, ndarray]`
  - `search_knowledge` 继续接受 `min_score: float = 0.0`，先 `top_scores` 再按 `min_score` 过滤

- [ ] **Step 1: 写失败测试**

在 `tests/test_ask_index.py` 末尾追加：

```python
def test_graph_unit_vectors_second_read_skips_json(ask_run, monkeypatch):
    from mgx.ask.index import ensure_ask_index, graph_unit_vectors
    from mgx.ask.matrix_cache import clear_matrix_cache

    run_id, root = ask_run
    ensure_ask_index(run_id, data_root=root)
    conn = connect_graph_db(_dbs(run_id, root)[0])
    kinds = [("ai_semantic", "event"), ("alias", "event")]
    first_keys, first_matrix = graph_unit_vectors(conn, kinds)
    clear_matrix_cache()

    def boom(*args, **kwargs):
        raise AssertionError("json parse")

    monkeypatch.setattr("mgx.ask.index.json.loads", boom)
    keys, matrix = graph_unit_vectors(conn, kinds)
    assert list(keys) == list(first_keys)
    assert matrix.shape == first_matrix.shape
    conn.close()
```

- [ ] **Step 2: 运行确认失败**

```bash
/opt/homebrew/Caskroom/miniconda/base/envs/remiassist/bin/python -m pytest tests/test_ask_index.py::test_graph_unit_vectors_second_read_skips_json -q --tb=short
```

Expected: FAIL，第二次读取仍解析 JSON，触发 `json parse`

- [ ] **Step 3: 改 `mgx/ask/index.py`**

文件顶部增加：

```python
from mgx.ask.matrix_cache import cached_matrix
```

把 `graph_unit_vectors` 的函数体改成：

```python
def graph_unit_vectors(
    conn: sqlite3.Connection, kinds: Sequence[tuple[str, str | None]], *, model: str = TEXT_EMBED_MODEL
) -> tuple[list[int], np.ndarray]:
    name = "units-" + model + "-" + ",".join(f"{unit}|{kind or '-'}" for unit, kind in kinds)

    def load():
        clauses, params = [], []
        for unit_type, alias_kind in kinds:
            clauses.append("(u.unit_type=? AND u.alias_kind=?)" if alias_kind else "u.unit_type=?")
            params += [unit_type, alias_kind] if alias_kind else [unit_type]
        rows = conn.execute(
            "SELECT u.photo_id, e.embedding_json FROM context_text_units u "
            "JOIN context_text_embeddings e ON e.text_hash=u.text_hash AND e.model=? "
            f"WHERE u.photo_id IS NOT NULL AND ({' OR '.join(clauses)})",
            [model, *params],
        ).fetchall()
        return _matrix([(int(r[0]), r[1]) for r in rows])

    return cached_matrix(conn, name, load)
```

`baseline_field_vectors` 同样包一层：

```python
def baseline_field_vectors(
    conn: sqlite3.Connection, fields: Sequence[str], *, model: str = TEXT_EMBED_MODEL
) -> tuple[list[int], np.ndarray]:
    name = "fields-" + model + "-" + ",".join(fields)

    def load():
        rows = conn.execute(
            f"SELECT photo_id, embedding_json FROM photo_field_embeddings WHERE model=? AND field IN ({_marks(fields)})",
            [model, *fields],
        ).fetchall()
        return _matrix([(int(r[0]), r[1]) for r in rows])

    return cached_matrix(conn, name, load)
```

在 `search_knowledge` 前面增加，并让 `search_knowledge` 使用它。保留 `min_score` 过滤：

```python
def knowledge_matrix(
    conn: sqlite3.Connection, knowledge_types: Sequence[str], *, model: str = TEXT_EMBED_MODEL
) -> tuple[list, np.ndarray]:
    name = "knowledge-" + model + "-" + ",".join(knowledge_types)

    def load():
        rows = conn.execute(
            "SELECT k.id, e.embedding_json FROM akb_knowledge k "
            "JOIN knowledge_embeddings e ON e.knowledge_id=k.id AND e.model=? "
            f"WHERE k.knowledge_type IN ({_marks(knowledge_types)})",
            [model, *knowledge_types],
        ).fetchall()
        return _matrix([(str(r[0]), r[1]) for r in rows])

    return cached_matrix(conn, name, load)


def search_knowledge(
    conn: sqlite3.Connection, knowledge_types: Sequence[str], query_vecs: list[list[float]], limit: int,
    *, min_score: float = 0.0, model: str = TEXT_EMBED_MODEL,
) -> list[dict]:
    scores = top_scores(*knowledge_matrix(conn, knowledge_types, model=model), query_vecs, limit)
    scores = {kid: score for kid, score in scores.items() if score >= min_score}
    if not scores:
        return []
    meta = {str(r[0]): r for r in conn.execute(
        f"SELECT id, knowledge_type, title, summary, knowledge_json FROM akb_knowledge WHERE id IN ({_marks(list(scores))})",
        list(scores),
    )}
    return [
        {
            "id": kid,
            "knowledge_type": meta[kid][1],
            "title": meta[kid][2],
            "summary": meta[kid][3],
            "source": json.loads(meta[kid][4] or "{}").get("source"),
            "score": round(score, 4),
        }
        for kid, score in scores.items()
    ]
```

- [ ] **Step 4: 测试通过**

```bash
/opt/homebrew/Caskroom/miniconda/base/envs/remiassist/bin/python -m pytest tests/test_ask_index.py tests/test_ask_graph.py tests/test_ask_baseline.py -q --tb=short
```

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add mgx/ask/index.py tests/test_ask_index.py
git commit -m "$(cat <<'EOF'
feat(ask): reuse cached matrices for retrieval

EOF
)"
```

---

### Task 4: 地点域不再二次嵌入

**Files:**
- Modify: `mgx/ask/graph_retrieve.py`
- Test: `tests/test_ask_graph.py`

**Interfaces:**
- Consumes: `graph_unit_vectors`、`top_scores`、`mgx.retrieve.nl._place_match`
- Produces: `location_hits(conn, address: str, vec: list[float]) -> dict[int, float]`
- `graph_domains` 的 location 调用 `location_hits(conn, texts[0], qvec[texts[0]])`，不再调用 `_addr_hits`

- [ ] **Step 1: 写失败测试**

在 `tests/test_ask_graph.py` 末尾追加：

```python
def test_location_domain_does_not_embed_again(ask_run, ask_embed):
    from mgx.ask.graph_retrieve import graph_domains

    path, plan, qvec = _setup(ask_run, {"main_query": "照片", "fields": {"location": "上海"}})
    before = len(ask_embed)
    hits = graph_domains(connect_graph_db(path), plan, qvec)
    assert len(ask_embed) == before
    assert set(hits["location"]) == {1, 4}
    assert hits["location"][1] == 1.0

    path, plan, qvec = _setup(ask_run, {"main_query": "照片", "fields": {"location": "京都"}})
    before = len(ask_embed)
    hits = graph_domains(connect_graph_db(path), plan, qvec)
    assert len(ask_embed) == before
    assert hits["location"]
```

- [ ] **Step 2: 运行确认失败**

```bash
/opt/homebrew/Caskroom/miniconda/base/envs/remiassist/bin/python -m pytest tests/test_ask_graph.py::test_location_domain_does_not_embed_again -q --tb=short
```

Expected: FAIL。当前 location 会调用 `embed_texts`，`ask_embed` 的长度增加。

- [ ] **Step 3: 实现**

`mgx/ask/graph_retrieve.py`：

- import 从 `from mgx.retrieve.nl import _addr_hits, _time_struct_hits` 改为 `from mgx.retrieve.nl import _place_match, _time_struct_hits`
- 增加：

```python
_ADDRESS_KINDS = [("address", None), ("alias", "location")]


def location_hits(conn: sqlite3.Connection, address: str, vec: list[float]) -> dict[int, float]:
    text = (address or "").strip()
    if not text:
        return {}
    lexical = {
        int(pid)
        for pid, unit in conn.execute(
            "SELECT photo_id, text FROM context_text_units WHERE photo_id IS NOT NULL AND unit_type = 'address'"
        )
        if _place_match(text, unit)
    }
    if lexical:
        return {pid: 1.0 for pid in lexical}
    keys, matrix = graph_unit_vectors(conn, _ADDRESS_KINDS)
    return top_scores(keys, matrix, [vec], DOMAIN_LIMIT)
```

- `graph_domains` 里 location 分支改为 `hits[domain] = location_hits(conn, texts[0], qvec[texts[0]])`

- [ ] **Step 4: 测试通过**

```bash
/opt/homebrew/Caskroom/miniconda/base/envs/remiassist/bin/python -m pytest tests/test_ask_graph.py tests/test_retrieve_unit.py -q --tb=short
```

Expected: PASS。`_addr_hits` 的原测试仍通过。

- [ ] **Step 5: 提交**

```bash
git add mgx/ask/graph_retrieve.py tests/test_ask_graph.py
git commit -m "$(cat <<'EOF'
feat(ask): resolve places without a second embedding

EOF
)"
```

---

### Task 5: 建索引时预热矩阵

**Files:**
- Create: `mgx/ask/warm.py`
- Modify: `scripts/build_ask_index.py`
- Modify: `.claude/wikis/local-memory_graph_experiment/systems/photo-qa.md`
- Test: `tests/test_ask_index.py`

**Interfaces:**
- Consumes: `graph_unit_vectors`、`baseline_field_vectors`、`knowledge_matrix`、`_UNIT_KINDS`、`_ADDRESS_KINDS`、`baseline_retrieve._FIELDS`
- Produces: `warm_ask_matrices(run_id: str, *, data_root: Path) -> dict[str, int]`。键是存在的库名 `graph` 和 `baseline`，值是预热的矩阵个数

- [ ] **Step 1: 写失败测试**

在 `tests/test_ask_index.py` 末尾追加：

```python
def test_warm_ask_matrices_writes_npz(ask_run):
    from mgx.ask.index import ensure_ask_index
    from mgx.ask.warm import warm_ask_matrices

    run_id, root = ask_run
    ensure_ask_index(run_id, data_root=root)
    stats = warm_ask_matrices(run_id, data_root=root)
    assert stats["graph"] >= 1
    assert stats["baseline"] >= 1
    files = list((run_dir(run_id, data_root=root) / "ask_matrices").glob("*.npz"))
    assert files
```

- [ ] **Step 2: 运行确认失败**

```bash
/opt/homebrew/Caskroom/miniconda/base/envs/remiassist/bin/python -m pytest tests/test_ask_index.py::test_warm_ask_matrices_writes_npz -q --tb=short
```

Expected: FAIL，`mgx.ask.warm` 无法导入

- [ ] **Step 3: 实现**

创建 `mgx/ask/warm.py`：

```python
"""Build the ask matrix cache for one run."""

from __future__ import annotations

from pathlib import Path

from mgx.baseline.store import connect_baseline_db
from mgx.graph.schema import connect_graph_db
from mgx.photo_io.manifest import run_dir


def warm_ask_matrices(run_id: str, *, data_root: Path) -> dict[str, int]:
    from mgx.ask.baseline_retrieve import _FIELDS
    from mgx.ask.graph_retrieve import _ADDRESS_KINDS, _UNIT_KINDS
    from mgx.ask.index import (
        BASELINE_KNOWLEDGE_TYPES,
        GRAPH_KNOWLEDGE_TYPES,
        baseline_field_vectors,
        graph_unit_vectors,
        knowledge_matrix,
    )

    rdir = run_dir(run_id, data_root=data_root)
    stats: dict[str, int] = {}
    if (rdir / "graph.db").is_file():
        conn = connect_graph_db(rdir / "graph.db")
        try:
            kinds = []
            for item in list(_UNIT_KINDS.values()) + [_ADDRESS_KINDS]:
                key = tuple(item)
                if key not in kinds:
                    kinds.append(key)
                    graph_unit_vectors(conn, item)
            knowledge_matrix(conn, GRAPH_KNOWLEDGE_TYPES)
        finally:
            conn.close()
        stats["graph"] = len(kinds) + 1
    if (rdir / "baseline.db").is_file():
        conn = connect_baseline_db(rdir / "baseline.db")
        try:
            fields = []
            for item in _FIELDS.values():
                key = tuple(item)
                if key not in fields:
                    fields.append(key)
                    baseline_field_vectors(conn, item)
            knowledge_matrix(conn, BASELINE_KNOWLEDGE_TYPES)
        finally:
            conn.close()
        stats["baseline"] = len(fields) + 1
    return stats
```

`scripts/build_ask_index.py` 改成：

```python
from mgx.ask.index import ensure_ask_index
from mgx.ask.warm import warm_ask_matrices
from mgx.config import DATA_ROOT


def main() -> int:
    parser = argparse.ArgumentParser(description="Build ask retrieval embeddings for an mgx run")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    args = parser.parse_args()
    root = args.data_root.expanduser().resolve()
    stats = ensure_ask_index(args.run_id, data_root=root)
    warmed = warm_ask_matrices(args.run_id, data_root=root)
    parts = [f"{k}={v}" for k, v in stats.items()]
    parts += [f"warm_{k}={v}" for k, v in warmed.items()]
    print(" ".join(parts) or "no graph.db or baseline.db")
    return 0
```

`.claude/wikis/local-memory_graph_experiment/systems/photo-qa.md` 的检索存储一节加一句：提问读取的向量矩阵缓存在 run 目录的 `ask_matrices/`，由 `scripts/build_ask_index.py` 预热；库文件的 mtime 或大小变化后重新构建。

- [ ] **Step 4: 测试通过**

```bash
/opt/homebrew/Caskroom/miniconda/base/envs/remiassist/bin/python -m pytest tests/test_ask_index.py tests/test_ask_graph.py tests/test_ask_baseline.py tests/test_ask_matrix_cache.py -q --tb=short
```

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add mgx/ask/warm.py scripts/build_ask_index.py tests/test_ask_index.py .claude/wikis/local-memory_graph_experiment/systems/photo-qa.md
git commit -m "$(cat <<'EOF'
feat(ask): warm retrieval matrices when building the index

EOF
)"
```
