# 个人照片问答对照 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 一个问题输入，memory graph 和 OmniQuery baseline 各自检索、各自用 `qwen3.8-max` 作答，Web 上左右并排显示回答和相关照片。

**Architecture:** 新包 `mgx/ask/`。一次 LLM 调用把问题拆成主查询、改写和按信息提取字段的子查询；图谱变体只读 `graph.db`，按字段域检索、交叉选片、沿图谱边扩展；baseline 变体只读 `baseline.db`，按 `photo_info` 字段域检索、交叉选片；两边共用同一个多模态回答步骤。检索向量存进两个库里新增的表，`POST /api/runs/<run_id>/ask` 返回左右两栏并追加 `ask_log.jsonl`。

**Tech Stack:** Python 3.12（conda `remiassist`）、Flask、SQLite、numpy、Pillow、DashScope（OpenAI 兼容接口）、原生 JS。

规格：`docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md`

## Global Constraints

- Python 命令一律 `conda run -n remiassist ...`；离线单测 `MGX_SKIP_EMBEDDING=1`
- 回答与拆解模型：`MGX_ASK_MODEL`，默认取 `MGX_VLM_MODEL`，再默认 `qwen3.8-max`
- 图谱变体不读 `baseline.db`，baseline 变体不读 `graph.db`（`/media` 读 `run.db` 只为显示）
- 不改已有表的列、不改边、不改挖掘写入；只新增 `knowledge_embeddings`、`photo_field_embeddings` 两种表和 `environment`、`ocr` 两种 `unit_type`
- `retrieve_photos_by_nl` 与 Retrieve 页不改
- 老 graph.db 补写单元时绝不调用 `refresh_context_text_units_for_nodes`（会删 `alias` 标签）
- 地点只在图谱这边读统一行政区字典；baseline 只用文本
- 禁止 `from memory_agent.*`、`from src.*`、`from visualize.*`
- 不写冗余 try/except；唯一的捕获在 `service.py` 每栏入口
- 默认值：`MGX_ASK_PHOTO_LIMIT=8`、`MGX_ASK_EXPAND_LIMIT=4`、`MGX_ASK_KNOWLEDGE_LIMIT=6`、`MGX_ASK_EDGE_MIN_WEIGHT=0.8`，`address_edge` 固定 0.85，种子 5 张，每域前 30 张
- 不提交 `.env`、`*.db`、`data/runs/*/`、`outputs/` 中除 `outputs/ask_e2e_report.md` 以外的文件；工作区已有的无关改动不要一起提交（`git add` 只加本任务文件）

## File Structure

| 文件 | 职责 |
| --- | --- |
| `mgx/graph/context_units.py`（改） | `context_units_from_node` 新增 `environment`、`ocr` 单元 |
| `mgx/graph/schema.py`（改） | `_MINING_DDL` 加 `knowledge_embeddings` |
| `mgx/baseline/store.py`（改） | `BASELINE_DDL` 加 `photo_field_embeddings`、`knowledge_embeddings` |
| `mgx/ask/__init__.py` | 空包 |
| `mgx/ask/index.py` | 向量补算（去重、并发）、老图补单元、知识与 baseline 字段向量同步、矩阵检索、`ensure_ask_index` |
| `mgx/ask/plan.py` | 拆解提示词、解析与退化、`domain_queries`、`query_texts`、`ask_model` |
| `mgx/ask/select.py` | 交叉选片（包 `cross_select_photos`） |
| `mgx/ask/graph_retrieve.py` | 图谱字段域、人脸域、边扩展、图谱知识 |
| `mgx/ask/baseline_retrieve.py` | baseline 字段域、EXIF 时间域、omniquery 知识 |
| `mgx/ask/answer.py` | 图片缩放编码、回答提示词、引用解析、多模态调用 |
| `mgx/ask/log.py` | `assign_slots`、日志记录与追加 |
| `mgx/ask/service.py` | `ask()`：拆解 → 补索引 → 两栏并发 → 日志 |
| `mgx/api/app.py`（改） | `POST /api/runs/<run_id>/ask` |
| `scripts/build_ask_index.py` | 预建检索向量 |
| `web/index.html`、`web/app.js`、`web/style.css`（改） | Ask 页签 |
| `tests/conftest.py`（改） | `ask_embed`、`ask_run` fixture |
| `tests/test_ask_*.py` | 各模块单测 |

---

### Task 1: 新表与新单元类型

**Files:**
- Modify: `mgx/graph/context_units.py:27-43`
- Modify: `mgx/graph/schema.py`（`_MINING_DDL` 末尾）
- Modify: `mgx/baseline/store.py`（`BASELINE_DDL` 末尾）
- Test: `tests/test_ask_schema.py`

**Interfaces:**
- Produces: 单元 `{"unit_type": "environment"|"ocr", "alias_kind": None, "text": str, "payload": {}}`；表 `knowledge_embeddings(knowledge_id, model, text_hash, embedding_json, updated_at)`（两个库）、`photo_field_embeddings(photo_id, field, text, text_hash, model, embedding_json)`（baseline.db）

- [ ] **Step 1: Write the failing test**

`tests/test_ask_schema.py`：

```python
from mgx.baseline.store import connect_baseline_db
from mgx.graph.context_units import context_units_from_node
from mgx.graph.schema import ExplorerNode, connect_graph_db


def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_context_units_include_environment_and_ocr():
    node = ExplorerNode(1, 1, {"environment": " 室内咖啡馆 ", "text_blocks": ["星巴克", "星巴克", " ", "营业中"]})
    units = [(u["unit_type"], u["alias_kind"], u["text"]) for u in context_units_from_node(node)]
    assert ("environment", None, "室内咖啡馆") in units
    assert [t for kind, _, t in units if kind == "ocr"] == ["星巴克", "营业中"]


def test_context_units_skip_empty_environment_and_ocr():
    units = context_units_from_node(ExplorerNode(1, 1, {"environment": "", "text_blocks": []}))
    assert not [u for u in units if u["unit_type"] in ("environment", "ocr")]


def test_graph_db_has_knowledge_embeddings(tmp_path):
    assert "knowledge_embeddings" in _tables(connect_graph_db(tmp_path / "graph.db"))


def test_baseline_db_has_retrieval_tables(tmp_path):
    assert {"knowledge_embeddings", "photo_field_embeddings"} <= _tables(connect_baseline_db(tmp_path / "baseline.db"))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_schema.py -q`
Expected: 4 failed（缺 `environment` 单元、缺表）

- [ ] **Step 3: Implement**

`mgx/graph/context_units.py`，在 `context_units_from_node` 里 objects 循环之后、`admin = ...` 之前插入：

```python
    environment = str(node.payload.get("environment") or "").strip()
    if environment:
        units.append({"unit_type": "environment", "alias_kind": None, "text": environment, "payload": {}})
    for text in dict.fromkeys(str(t).strip() for t in node.payload.get("text_blocks") or []):
        if text:
            units.append({"unit_type": "ocr", "alias_kind": None, "text": text, "payload": {}})
```

同文件模块 docstring 改为 `"""Per-graph text evidence units (AI semantics, VLM objects, environment, OCR lines, admin address)."""`。

`mgx/graph/schema.py`，在 `_MINING_DDL` 字符串里 `akb_knowledge_entities` 建表语句之后、结尾 `"""` 之前追加：

```sql
CREATE TABLE IF NOT EXISTS knowledge_embeddings (
    knowledge_id TEXT NOT NULL,
    model TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (knowledge_id, model)
);
```

`mgx/baseline/store.py`，在 `BASELINE_DDL` 里 `akb_knowledge` 建表语句之后、结尾 `"""` 之前追加：

```sql
CREATE TABLE IF NOT EXISTS photo_field_embeddings (
    photo_id INTEGER NOT NULL,
    field TEXT NOT NULL,
    text TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    model TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    PRIMARY KEY (photo_id, field, text_hash, model)
);
CREATE INDEX IF NOT EXISTS idx_pfe_field ON photo_field_embeddings(field);
CREATE TABLE IF NOT EXISTS knowledge_embeddings (
    knowledge_id TEXT NOT NULL,
    model TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (knowledge_id, model)
);
```

- [ ] **Step 4: Run tests**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_schema.py tests/test_build_graph.py tests/test_retrieve_unit.py tests/test_semantic_edges.py -q`
Expected: 全部 PASS（`test_retrieve_unit.py` 的 `_address_units` 只看 `address`，不受新单元影响）

- [ ] **Step 5: Commit**

```bash
git add mgx/graph/context_units.py mgx/graph/schema.py mgx/baseline/store.py tests/test_ask_schema.py
git commit -m "feat(ask): environment/ocr text units and retrieval embedding tables"
```

---

### Task 2: 检索向量索引

**Files:**
- Create: `mgx/ask/__init__.py`（空文件）
- Create: `mgx/ask/index.py`
- Create: `scripts/build_ask_index.py`
- Modify: `tests/conftest.py`（追加 fixture）
- Test: `tests/test_ask_index.py`

**Interfaces:**
- Consumes: Task 1 的表与单元
- Produces（`mgx.ask.index`）:
  - `GRAPH_KNOWLEDGE_TYPES = ("pattern", "baseline")`、`BASELINE_KNOWLEDGE_TYPES = ("omniquery",)`
  - `embed_unique(texts: Iterable[str]) -> dict[str, list[float]]`
  - `backfill_graph_units(conn) -> int`
  - `sync_knowledge_embeddings(conn, knowledge_types: Sequence[str], *, model=TEXT_EMBED_MODEL) -> int`
  - `baseline_field_texts(row: dict) -> list[tuple[str, str]]`
  - `sync_photo_field_embeddings(conn, *, model=TEXT_EMBED_MODEL) -> int`
  - `ensure_ask_index(run_id: str, *, data_root: Path) -> dict[str, int]`
  - `top_scores(keys: list, matrix: np.ndarray, query_vecs: list[list[float]], limit: int) -> dict`（同 key 取最高分，按分数降序）
  - `graph_unit_vectors(conn, kinds: Sequence[tuple[str, str | None]]) -> tuple[list[int], np.ndarray]`（`alias_kind=None` 表示不限）
  - `baseline_field_vectors(conn, fields: Sequence[str]) -> tuple[list[int], np.ndarray]`
  - `search_knowledge(conn, knowledge_types, query_vecs, limit) -> list[dict]`，每项 `{id, knowledge_type, title, summary, source, score}`
- Produces（`tests/conftest.py`）: fixture `ask_embed`（返回 embed 调用记录列表）、`ask_run`（返回 `(run_id, data_root)`），常量 `ASK_PHOTOS`

- [ ] **Step 1: 加测试 fixture**

追加到 `tests/conftest.py`：下面的 `from ... import` 行合并进文件头的 import 区（文件头已有 `import json`、`import pytest`、`from mgx.graph.context_units import text_hash`、`from mgx.graph.schema import connect_graph_db`，同模块的合成一行），其余追加到文件末尾。

```python
from mgx.baseline.store import connect_baseline_db, insert_photo_info
from mgx.graph.context_units import refresh_context_text_units_for_nodes
from mgx.graph.schema import ExplorerNode
from mgx.photo_io.admin_schema import canonical_admin
from mgx.photo_io.manifest import create_run, run_dir

ASK_VOCAB = ("咖啡", "爬山", "海边", "聚会", "上海", "厦门", "黄山", "夜晚", "下午", "星巴克", "杯", "树", "贝壳", "蛋糕", "餐厅", "海滩", "山")
ASK_PHOTOS = {
    1: {"event": "在咖啡馆喝咖啡", "environment": "室内咖啡馆", "objects": ["咖啡杯"], "ai_time": "下午",
        "text_blocks": ["星巴克"], "city": "上海市", "province": "上海市", "date": "2024-03-01"},
    2: {"event": "爬山", "environment": "山间步道", "objects": ["树"], "ai_time": "清晨",
        "text_blocks": [], "city": "黄山市", "province": "安徽省", "date": "2023-06-15"},
    3: {"event": "海边散步", "environment": "海滩", "objects": ["贝壳"], "ai_time": "夏天傍晚",
        "text_blocks": [], "city": "厦门市", "province": "福建省", "date": "2023-07-20"},
    4: {"event": "朋友聚会", "environment": "餐厅", "objects": ["蛋糕"], "ai_time": "夜晚",
        "text_blocks": [], "city": "上海市", "province": "上海市", "date": "2024-03-01"},
}
# address_edge stored target→source on purpose: expansion must read both directions.
ASK_EDGES = [("address_edge", 4, 1, 0.9), ("ai_event_edge", 2, 3, 0.85), ("environment_edge", 1, 2, 0.5), ("time_day_edge", 1, 4, 1.0)]
ASK_GRAPH_KNOWLEDGE = [
    ("k_pat", "pattern", "常去上海咖啡馆", "用户经常在上海的咖啡馆喝咖啡"),
    ("k_win", "baseline", "喜欢爬山", "用户周末会去黄山爬山"),
    ("k_odd", "omniquery", "上海咖啡", "图谱不应读取这一条"),
]
ASK_BASELINE_KNOWLEDGE = [
    ("b_omni", "omniquery", "上海喝咖啡", "用户在上海喝咖啡"),
    ("b_odd", "pattern", "上海咖啡", "baseline 不应读取这一条"),
]


def ask_vec(text):
    return [1.0 if w in text else 0.0 for w in ASK_VOCAB] + [0.01]


@pytest.fixture
def ask_embed(monkeypatch):
    calls = []

    def fake(texts):
        calls.append(list(texts))
        return [ask_vec(t) for t in texts]

    for target in ("mgx.ask.index.embed_texts", "mgx.graph.context_units.embed_texts", "mgx.retrieve.nl.embed_texts"):
        monkeypatch.setattr(target, fake)
    return calls


def _insert_knowledge(conn, rows):
    for kid, ktype, title, summary in rows:
        conn.execute(
            "INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, created_at) VALUES (?, ?, ?, ?, '{}', 'now')",
            (kid, ktype, title, summary),
        )


@pytest.fixture
def ask_run(tmp_path, monkeypatch, ask_embed):
    from PIL import Image

    monkeypatch.setenv("MGX_SKIP_EMBEDDING", "1")
    monkeypatch.setenv("MGX_DATA_ROOT", str(tmp_path))
    paths = {}
    for pid in ASK_PHOTOS:
        paths[pid] = tmp_path / f"p{pid}.jpg"
        Image.new("RGB", (64, 48), (pid * 40, 80, 120)).save(paths[pid])
    run_id = create_run(list(paths.values()), data_root=tmp_path)
    rdir = run_dir(run_id, data_root=tmp_path)
    (rdir / "graph.db").unlink(missing_ok=True)
    graph = connect_graph_db(rdir / "graph.db")
    nodes = []
    for pid, info in ASK_PHOTOS.items():
        admin = canonical_admin(
            {"formatted_address": f"中国{info['city']}", "country": "中国", "province": info["province"], "city": info["city"]},
            "amap",
        )
        y, m, d = (int(x) for x in info["date"].split("-"))
        payload = {
            "photo_id": pid, "image_path": str(paths[pid]),
            "time": {"absolute": f"{info['date']}T10:00:00", "year": y, "month": m, "day": d},
            "location": {"full": f"中国{info['city']}", "admin": admin},
            "ai_event": info["event"], "ai_time": info["ai_time"], "environment": info["environment"],
            "objects": info["objects"], "text_blocks": info["text_blocks"], "all_text": "\n".join(info["text_blocks"]),
        }
        graph.execute("INSERT INTO nodes (id, photo_id, type, payload_json) VALUES (?, ?, 'memory', ?)",
                      (pid, pid, json.dumps(payload, ensure_ascii=False)))
        nodes.append(ExplorerNode(pid, pid, payload))
    refresh_context_text_units_for_nodes(graph, nodes)
    for table, src, dst, weight in ASK_EDGES:
        graph.execute(f"INSERT INTO {table} (id, source_node_id, target_node_id, weight) VALUES (?, ?, ?, ?)",
                      (f"{table}_{src}_{dst}", src, dst, weight))
    _insert_knowledge(graph, ASK_GRAPH_KNOWLEDGE)
    graph.commit()
    graph.close()
    base = connect_baseline_db(rdir / "baseline.db")
    for pid, info in ASK_PHOTOS.items():
        insert_photo_info(base, {
            "photo_id": pid, "jpeg_path": str(paths[pid]), "exif_time": f"{info['date']}T10:00:00",
            "address_full": f"中国{info['city']}", "objects": info["objects"], "environment": info["environment"],
            "activity": info["event"], "caption": info["event"], "text_blocks": info["text_blocks"],
            "all_text": "\n".join(info["text_blocks"]), "fuzzy_time": info["ai_time"], "fuzzy_location": info["environment"],
        })
    _insert_knowledge(base, ASK_BASELINE_KNOWLEDGE)
    base.commit()
    base.close()
    return run_id, tmp_path
```

- [ ] **Step 2: Write the failing tests**

`tests/test_ask_index.py`：

```python
import pytest

from mgx.baseline.store import connect_baseline_db
from mgx.graph.schema import connect_graph_db
from mgx.photo_io.manifest import run_dir


def _dbs(run_id, root):
    rdir = run_dir(run_id, data_root=root)
    return rdir / "graph.db", rdir / "baseline.db"


def _count(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()[0]


def test_embed_unique_dedupes_and_batches(ask_embed):
    from mgx.ask.index import embed_unique

    out = embed_unique(["咖啡"] * 3 + [f"t{i}" for i in range(12)] + [""])
    assert set(out) == {"咖啡", *(f"t{i}" for i in range(12))}
    assert sorted(len(c) for c in ask_embed) == [3, 10]


def test_backfill_inserts_missing_units_and_keeps_alias(ask_run):
    from mgx.ask.index import backfill_graph_units

    run_id, root = ask_run
    conn = connect_graph_db(_dbs(run_id, root)[0])
    conn.execute("DELETE FROM context_text_units WHERE unit_type IN ('environment', 'ocr')")
    conn.execute("INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at)"
                 " VALUES (1, 1, 'alias', 'event', '喝咖啡', 'h', '{}', 'now')")
    assert backfill_graph_units(conn) == 5
    assert _count(conn, "SELECT COUNT(*) FROM context_text_units WHERE unit_type='alias'") == 1
    assert _count(conn, "SELECT COUNT(*) FROM context_text_units WHERE unit_type='environment'") == 4
    assert backfill_graph_units(conn) == 0


def test_backfill_keeps_retrieve_photos_by_nl_results(ask_run):
    from mgx.ask.index import backfill_graph_units
    from mgx.retrieve.nl import retrieve_photos_by_nl

    run_id, root = ask_run
    graph_path = _dbs(run_id, root)[0]
    conn = connect_graph_db(graph_path)
    conn.execute("DELETE FROM context_text_units WHERE unit_type IN ('environment', 'ocr')")
    conn.commit()
    before = retrieve_photos_by_nl(run_id, nl_description="喝咖啡", address="上海", data_root=root)
    backfill_graph_units(conn)
    conn.commit()
    conn.close()
    assert retrieve_photos_by_nl(run_id, nl_description="喝咖啡", address="上海", data_root=root) == before


def test_sync_knowledge_embeddings_tracks_text_and_deletes(ask_run, ask_embed):
    from mgx.ask.index import GRAPH_KNOWLEDGE_TYPES, sync_knowledge_embeddings

    run_id, root = ask_run
    conn = connect_graph_db(_dbs(run_id, root)[0])
    assert sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES) == 2
    calls = len(ask_embed)
    assert sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES) == 0
    assert len(ask_embed) == calls
    conn.execute("UPDATE akb_knowledge SET summary='用户在上海喝拿铁' WHERE id='k_pat'")
    conn.execute("DELETE FROM akb_knowledge WHERE id='k_win'")
    assert sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES) == 1
    assert [r[0] for r in conn.execute("SELECT knowledge_id FROM knowledge_embeddings")] == ["k_pat"]


def test_sync_photo_field_embeddings_replaces_changed_field(ask_run, ask_embed):
    from mgx.ask.index import sync_photo_field_embeddings

    run_id, root = ask_run
    conn = connect_baseline_db(_dbs(run_id, root)[1])
    assert sync_photo_field_embeddings(conn) == 29
    calls = len(ask_embed)
    assert sync_photo_field_embeddings(conn) == 0
    assert len(ask_embed) == calls
    conn.execute("UPDATE photo_info SET caption='山顶日出' WHERE photo_id=2")
    assert sync_photo_field_embeddings(conn) == 1
    assert [r[0] for r in conn.execute("SELECT text FROM photo_field_embeddings WHERE photo_id=2 AND field='caption'")] == ["山顶日出"]
    assert _count(conn, "SELECT COUNT(*) FROM photo_field_embeddings") == 29


def test_search_knowledge_filters_types(ask_run):
    from mgx.ask.index import BASELINE_KNOWLEDGE_TYPES, GRAPH_KNOWLEDGE_TYPES, embed_unique, ensure_ask_index, search_knowledge

    run_id, root = ask_run
    ensure_ask_index(run_id, data_root=root)
    graph_path, baseline_path = _dbs(run_id, root)
    query = embed_unique(["上海咖啡"])["上海咖啡"]
    graph = search_knowledge(connect_graph_db(graph_path), GRAPH_KNOWLEDGE_TYPES, [query], 6)
    assert [k["id"] for k in graph] == ["k_pat", "k_win"]
    assert graph[0]["score"] == pytest.approx(1.0, abs=1e-3)
    base = search_knowledge(connect_baseline_db(baseline_path), BASELINE_KNOWLEDGE_TYPES, [query], 6)
    assert [k["id"] for k in base] == ["b_omni"]


def test_top_scores_takes_max_over_queries_and_keys():
    import numpy as np

    from mgx.ask.index import top_scores

    keys = [1, 1, 2]
    matrix = np.asarray([[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]], dtype=np.float32)
    assert top_scores(keys, matrix, [[1.0, 0.0], [0.0, 1.0]], 5) == {1: pytest.approx(1.0), 2: pytest.approx(0.8)}
    assert top_scores(keys, matrix, [[1.0, 0.0]], 1) == {1: pytest.approx(1.0)}
    assert top_scores([], matrix, [[1.0, 0.0]], 5) == {}


def test_ensure_ask_index_skips_missing_baseline(ask_run):
    from mgx.ask.index import ensure_ask_index

    run_id, root = ask_run
    _dbs(run_id, root)[1].unlink()
    stats = ensure_ask_index(run_id, data_root=root)
    assert set(stats) == {"graph_units", "graph_unit_embeddings", "graph_knowledge"}
    assert stats["graph_knowledge"] == 2
```

29 的来历：每张照片 `caption`、`activity`、`environment`、`fuzzy_time`、`fuzzy_location`、`address_full` 6 行加 1 个物体，共 7 行 × 4 = 28，加照片 1 的 1 行 OCR。

- [ ] **Step 3: Run tests to verify they fail**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_index.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'mgx.ask'`

- [ ] **Step 4: Implement `mgx/ask/index.py`**

先建空文件 `mgx/ask/__init__.py`。

```python
"""Retrieval embedding tables for the ask flow: backfill and cosine search over graph.db and baseline.db."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np

from mgx.baseline.store import connect_baseline_db
from mgx.concurrency import thread_map
from mgx.graph.common import TEXT_EMBED_MODEL, embed_texts
from mgx.graph.context_units import context_units_from_node, ensure_context_text_embeddings, text_hash
from mgx.graph.schema import ExplorerNode, connect_graph_db
from mgx.photo_io.manifest import run_dir

GRAPH_KNOWLEDGE_TYPES = ("pattern", "baseline")
BASELINE_KNOWLEDGE_TYPES = ("omniquery",)
_BACKFILL_UNIT_TYPES = ("environment", "ocr")
_EMBED_BATCH = 10
_BASELINE_TEXT_FIELDS = ("caption", "activity", "environment", "fuzzy_time", "fuzzy_location", "address_full")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _marks(items: Sequence[Any]) -> str:
    return ",".join("?" * len(items))


def embed_unique(texts: Iterable[str]) -> dict[str, list[float]]:
    """One embedding per distinct non-empty text; batches of 10 submitted concurrently."""
    unique = list(dict.fromkeys(t for t in texts if t))
    batches = [unique[i : i + _EMBED_BATCH] for i in range(0, len(unique), _EMBED_BATCH)]
    vectors = [v for batch in thread_map(embed_texts, batches) for v in batch]
    return {t: [float(x) for x in v] for t, v in zip(unique, vectors)}


def backfill_graph_units(conn: sqlite3.Connection) -> int:
    """Insert environment/ocr units for nodes that lack them; never deletes units (mining alias tags live there)."""
    present = {
        (int(r[0]), str(r[1]))
        for r in conn.execute(
            f"SELECT DISTINCT node_id, unit_type FROM context_text_units WHERE unit_type IN ({_marks(_BACKFILL_UNIT_TYPES)})",
            _BACKFILL_UNIT_TYPES,
        )
    }
    now = _now()
    rows = []
    for r in conn.execute("SELECT id, photo_id, payload_json FROM nodes WHERE type='memory'").fetchall():
        node = ExplorerNode(int(r[0]), r[1], json.loads(r[2] or "{}"))
        for u in context_units_from_node(node):
            if u["unit_type"] in _BACKFILL_UNIT_TYPES and (node.node_id, u["unit_type"]) not in present:
                rows.append((node.node_id, node.photo_id, u["unit_type"], None, u["text"], text_hash(u["text"]), "{}", now))
    conn.executemany(
        "INSERT INTO context_text_units (node_id, photo_id, unit_type, alias_kind, text, text_hash, payload_json, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    return len(rows)


def sync_knowledge_embeddings(
    conn: sqlite3.Connection, knowledge_types: Sequence[str], *, model: str = TEXT_EMBED_MODEL
) -> int:
    """Embed `title + "\\n" + summary` per knowledge row; re-embed when the text hash changes, drop rows of deleted knowledge."""
    rows = conn.execute(
        f"SELECT id, title, summary FROM akb_knowledge WHERE knowledge_type IN ({_marks(knowledge_types)})",
        list(knowledge_types),
    ).fetchall()
    wanted = {str(r[0]): f"{r[1] or ''}\n{r[2] or ''}".strip() for r in rows}
    have = {str(r[0]): str(r[1]) for r in conn.execute(
        "SELECT knowledge_id, text_hash FROM knowledge_embeddings WHERE model=?", (model,)
    )}
    conn.executemany(
        "DELETE FROM knowledge_embeddings WHERE knowledge_id=? AND model=?",
        [(kid, model) for kid in have if kid not in wanted],
    )
    pending = {kid: text for kid, text in wanted.items() if text and have.get(kid) != text_hash(text)}
    vectors = embed_unique(pending.values())
    now = _now()
    conn.executemany(
        "INSERT OR REPLACE INTO knowledge_embeddings (knowledge_id, model, text_hash, embedding_json, updated_at)"
        " VALUES (?, ?, ?, ?, ?)",
        [(kid, model, text_hash(text), json.dumps(vectors[text]), now) for kid, text in pending.items()],
    )
    return len(pending)


def _json_list(value: Any) -> list[str]:
    items = json.loads(value) if isinstance(value, str) and value else value or []
    return [s for s in (str(x).strip() for x in items) if s]


def baseline_field_texts(row: dict) -> list[tuple[str, str]]:
    pairs = [(f, str(row.get(f) or "").strip()) for f in _BASELINE_TEXT_FIELDS]
    pairs += [("object", t) for t in _json_list(row.get("objects"))]
    pairs += [("ocr", t) for t in _json_list(row.get("text_blocks"))]
    return list(dict.fromkeys((f, t) for f, t in pairs if t))


def sync_photo_field_embeddings(conn: sqlite3.Connection, *, model: str = TEXT_EMBED_MODEL) -> int:
    """Keep one row per (photo, field, text) of photo_info; rows whose text changed are replaced."""
    cols = ("photo_id", *_BASELINE_TEXT_FIELDS, "objects", "text_blocks")
    wanted: dict[tuple[int, str, str], str] = {}
    for r in conn.execute(f"SELECT {', '.join(cols)} FROM photo_info").fetchall():
        row = dict(zip(cols, r))
        for field, text in baseline_field_texts(row):
            wanted[(int(row["photo_id"]), field, text_hash(text))] = text
    have = {(int(r[0]), str(r[1]), str(r[2])) for r in conn.execute(
        "SELECT photo_id, field, text_hash FROM photo_field_embeddings WHERE model=?", (model,)
    )}
    conn.executemany(
        "DELETE FROM photo_field_embeddings WHERE photo_id=? AND field=? AND text_hash=? AND model=?",
        [(*key, model) for key in have - wanted.keys()],
    )
    missing = {key: text for key, text in wanted.items() if key not in have}
    if not missing:
        return 0
    known = dict(conn.execute(
        "SELECT text_hash, embedding_json FROM photo_field_embeddings WHERE model=? GROUP BY text_hash", (model,)
    ).fetchall())
    vectors = embed_unique(text for (_, _, h), text in missing.items() if h not in known)
    conn.executemany(
        "INSERT INTO photo_field_embeddings (photo_id, field, text, text_hash, model, embedding_json) VALUES (?, ?, ?, ?, ?, ?)",
        [(pid, field, text, h, model, known.get(h) or json.dumps(vectors[text])) for (pid, field, h), text in missing.items()],
    )
    return len(missing)


def ensure_ask_index(run_id: str, *, data_root: Path) -> dict[str, int]:
    """Backfill every retrieval embedding the ask flow reads; missing databases are skipped."""
    rdir = run_dir(run_id, data_root=data_root)
    stats: dict[str, int] = {}
    if (rdir / "graph.db").is_file():
        conn = connect_graph_db(rdir / "graph.db")
        try:
            stats["graph_units"] = backfill_graph_units(conn)
            stats["graph_unit_embeddings"] = ensure_context_text_embeddings(conn)["embedded"]
            stats["graph_knowledge"] = sync_knowledge_embeddings(conn, GRAPH_KNOWLEDGE_TYPES)
            conn.commit()
        finally:
            conn.close()
    if (rdir / "baseline.db").is_file():
        conn = connect_baseline_db(rdir / "baseline.db")
        try:
            stats["baseline_fields"] = sync_photo_field_embeddings(conn)
            stats["baseline_knowledge"] = sync_knowledge_embeddings(conn, BASELINE_KNOWLEDGE_TYPES)
            conn.commit()
        finally:
            conn.close()
    return stats


def _matrix(rows: list[tuple[Any, str]]) -> tuple[list, np.ndarray]:
    if not rows:
        return [], np.zeros((0, 0), dtype=np.float32)
    matrix = np.asarray([json.loads(emb) for _, emb in rows], dtype=np.float32)
    matrix /= np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-12)
    return [key for key, _ in rows], matrix


def top_scores(keys: list, matrix: np.ndarray, query_vecs: list[list[float]], limit: int) -> dict:
    """Max cosine over the query vectors per key (keys may repeat), best `limit` keys in score order."""
    if not keys or not query_vecs:
        return {}
    queries = np.asarray(query_vecs, dtype=np.float32)
    queries /= np.maximum(np.linalg.norm(queries, axis=1, keepdims=True), 1e-12)
    best: dict = {}
    for key, score in zip(keys, (matrix @ queries.T).max(axis=1).tolist()):
        if score > best.get(key, -2.0):
            best[key] = score
    ranked = sorted(best, key=best.__getitem__, reverse=True)[: int(limit)]
    return {key: float(best[key]) for key in ranked}


def graph_unit_vectors(
    conn: sqlite3.Connection, kinds: Sequence[tuple[str, str | None]], *, model: str = TEXT_EMBED_MODEL
) -> tuple[list[int], np.ndarray]:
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


def baseline_field_vectors(
    conn: sqlite3.Connection, fields: Sequence[str], *, model: str = TEXT_EMBED_MODEL
) -> tuple[list[int], np.ndarray]:
    rows = conn.execute(
        f"SELECT photo_id, embedding_json FROM photo_field_embeddings WHERE model=? AND field IN ({_marks(fields)})",
        [model, *fields],
    ).fetchall()
    return _matrix([(int(r[0]), r[1]) for r in rows])


def search_knowledge(
    conn: sqlite3.Connection, knowledge_types: Sequence[str], query_vecs: list[list[float]], limit: int,
    *, model: str = TEXT_EMBED_MODEL,
) -> list[dict]:
    rows = conn.execute(
        "SELECT k.id, e.embedding_json FROM akb_knowledge k "
        "JOIN knowledge_embeddings e ON e.knowledge_id=k.id AND e.model=? "
        f"WHERE k.knowledge_type IN ({_marks(knowledge_types)})",
        [model, *knowledge_types],
    ).fetchall()
    scores = top_scores(*_matrix([(str(r[0]), r[1]) for r in rows]), query_vecs, limit)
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

- [ ] **Step 5: Run tests**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_index.py -q`
Expected: 8 passed

- [ ] **Step 6: 预建脚本**

`scripts/build_ask_index.py`：

```python
#!/usr/bin/env python3
"""CLI: backfill the ask retrieval embeddings (graph.db and baseline.db) for a run."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mgx.ask.index import ensure_ask_index
from mgx.config import DATA_ROOT


def main() -> int:
    parser = argparse.ArgumentParser(description="Build ask retrieval embeddings for an mgx run")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    args = parser.parse_args()
    stats = ensure_ask_index(args.run_id, data_root=args.data_root.expanduser().resolve())
    print(" ".join(f"{k}={v}" for k, v in stats.items()) or "no graph.db or baseline.db")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

Run: `conda run -n remiassist python scripts/build_ask_index.py --help`
Expected: 打印 usage，退出码 0

- [ ] **Step 7: Commit**

```bash
git add mgx/ask/__init__.py mgx/ask/index.py scripts/build_ask_index.py tests/conftest.py tests/test_ask_index.py
git commit -m "feat(ask): retrieval embedding index for graph.db and baseline.db"
```

---

### Task 3: 查询拆解与交叉选片

**Files:**
- Create: `mgx/ask/plan.py`
- Create: `mgx/ask/select.py`
- Test: `tests/test_ask_plan.py`

**Interfaces:**
- Produces（`mgx.ask.plan`）:
  - `ask_model() -> str`
  - `FIELD_KEYS = ("event", "environment", "fuzzy_time", "location", "text")`
  - `parse_plan(raw: Any, question: str) -> dict`，键：`main_query: str`、`paraphrases: list[str]`、`fields: {event, environment, fuzzy_time, location, text: str; objects: list[str]}`、`time_range: {"start","end"} | None`、`people: list[str]`、`plan_fallback: bool`
  - `make_plan(question: str, *, invoke: Callable[[str], Any] | None = None) -> dict`
  - `domain_queries(plan) -> dict[str, list[str]]`（键 `main` 必有，其余仅非空字段）
  - `query_texts(plan) -> list[str]`（去重）
- Produces（`mgx.ask.select`）: `select_photos(domain_hits: dict[str, dict[int, float]], *, limit: int) -> list[dict]`，每项 `{photo_id, matched_domains, expanded: False, via: []}`

- [ ] **Step 1: Write the failing tests**

`tests/test_ask_plan.py`：

```python
import pytest

from mgx.ask.plan import domain_queries, make_plan, parse_plan, query_texts
from mgx.ask.select import select_photos

FULL = {
    "main_query": "在上海喝咖啡的照片",
    "paraphrases": ["上海咖啡馆", "在上海喝咖啡的照片", " ", "上海 喝咖啡"],
    "fields": {"event": "喝咖啡", "environment": "", "objects": ["咖啡杯", "咖啡杯", ""], "fuzzy_time": "下午",
               "location": "上海", "text": None},
    "time_range": {"start": "2024-03-01", "end": "2024-03-31"},
    "people": ["人物#1", ""],
}


def test_parse_plan_normalizes_fields():
    plan = parse_plan(FULL, "我在上海喝过咖啡吗")
    assert plan["main_query"] == "在上海喝咖啡的照片"
    assert plan["paraphrases"] == ["上海咖啡馆", "上海 喝咖啡"]
    assert plan["fields"] == {"event": "喝咖啡", "environment": "", "fuzzy_time": "下午", "location": "上海",
                              "text": "", "objects": ["咖啡杯"]}
    assert plan["time_range"] == {"start": "2024-03-01", "end": "2024-03-31"}
    assert plan["people"] == ["人物#1"]
    assert plan["plan_fallback"] is False


@pytest.mark.parametrize("time_range", [
    {"start": "2024-03", "end": "2024-03-31"},
    {"start": "2024-04-01", "end": "2024-03-01"},
    "2024",
    None,
])
def test_parse_plan_drops_invalid_time_range(time_range):
    assert parse_plan({**FULL, "time_range": time_range}, "q")["time_range"] is None


def test_parse_plan_fallback_uses_question():
    plan = parse_plan(None, " 我去过海边吗 ")
    assert plan["main_query"] == "我去过海边吗"
    assert plan["plan_fallback"] is True
    assert domain_queries(plan) == {"main": ["我去过海边吗"]}


def test_make_plan_sends_question_and_today():
    prompts = []
    plan = make_plan("我去过海边吗", invoke=lambda p: prompts.append(p) or FULL)
    assert "问题：我去过海边吗" in prompts[0]
    assert "今天是 20" in prompts[0]
    assert plan["main_query"] == "在上海喝咖啡的照片"


def test_domain_queries_and_query_texts():
    plan = parse_plan(FULL, "q")
    assert domain_queries(plan) == {
        "main": ["在上海喝咖啡的照片", "上海咖啡馆", "上海 喝咖啡"],
        "event": ["喝咖啡"], "fuzzy_time": ["下午"], "location": ["上海"], "objects": ["咖啡杯"],
    }
    assert query_texts(plan) == ["在上海喝咖啡的照片", "上海咖啡馆", "上海 喝咖啡", "喝咖啡", "下午", "上海", "咖啡杯"]


def test_select_photos_cross_domains():
    hits = {"main": {1: 0.9, 2: 0.5}, "location": {3: 1.0, 2: 1.0}, "objects": {3: 0.8}}
    photos = select_photos(hits, limit=2)
    assert [p["photo_id"] for p in photos] == [2, 3]
    assert photos[1] == {"photo_id": 3, "matched_domains": {"location": 1.0, "objects": 0.8}, "expanded": False, "via": []}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_plan.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'mgx.ask.plan'`

- [ ] **Step 3: Implement `mgx/ask/plan.py`**

```python
"""Query decomposition and retrieval augmentation shared by both ask methods (one LLM call)."""

from __future__ import annotations

import os
import re
from datetime import date
from typing import Any, Callable, Optional

from mgx.llm import QwenEngine, invoke_json_with_backoff

FIELD_KEYS = ("event", "environment", "fuzzy_time", "location", "text")
MAX_PARAPHRASES = 3
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PLAN_PROMPT = """你是个人照片检索的查询拆解器。用户用自然语言询问自己拍过的照片。请把问题拆成检索用的结构化查询，只输出一个 JSON 对象，格式如下：
{"main_query": "...", "paraphrases": ["...", "..."], "fields": {"event": "", "environment": "", "objects": [], "fuzzy_time": "", "location": "", "text": ""}, "time_range": null, "people": []}

字段说明：
- main_query：把问题改写成一条完整、具体、适合匹配照片描述的检索句。
- paraphrases：2-3 条与 main_query 意思相同但用词不同的检索句。
- fields.event：照片里的活动或事件，如「喝咖啡」「爬山」。
- fields.environment：场景或环境，如「海边」「室内餐厅」。
- fields.objects：照片里可能出现的物体名词列表。
- fields.fuzzy_time：模糊时段，如「夏天」「晚上」「春节」。
- fields.location：地名，如「上海」「京都」。
- fields.text：照片里可能出现的文字，如招牌、票据、屏幕上的字。
- time_range：问题给出明确或可换算的日期范围时填 {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}，否则为 null。今天是 {today}。
- people：问题里提到的人名列表。

问题没有提到的字段留空字符串或空列表，不要猜测。

问题：{question}
"""


def ask_model() -> str:
    return os.getenv("MGX_ASK_MODEL") or os.getenv("MGX_VLM_MODEL", "qwen3.8-max")


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _texts(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(t for t in map(_text, value) if t))


def _time_range(raw: Any) -> dict[str, str] | None:
    if not isinstance(raw, dict):
        return None
    start, end = _text(raw.get("start")), _text(raw.get("end"))
    if not (_DATE_RE.match(start) and _DATE_RE.match(end)) or start > end:
        return None
    return {"start": start, "end": end}


def parse_plan(raw: Any, question: str) -> dict[str, Any]:
    """Normalized plan; a non-dict reply falls back to the question as the only query."""
    data = raw if isinstance(raw, dict) else {}
    main = _text(data.get("main_query")) or question.strip()
    fields_raw = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    fields: dict[str, Any] = {key: _text(fields_raw.get(key)) for key in FIELD_KEYS}
    fields["objects"] = _texts(fields_raw.get("objects"))
    return {
        "main_query": main,
        "paraphrases": [p for p in _texts(data.get("paraphrases")) if p != main][:MAX_PARAPHRASES],
        "fields": fields,
        "time_range": _time_range(data.get("time_range")),
        "people": _texts(data.get("people")),
        "plan_fallback": not isinstance(raw, dict),
    }


def make_plan(question: str, *, invoke: Optional[Callable[[str], Any]] = None) -> dict[str, Any]:
    prompt = PLAN_PROMPT.replace("{today}", date.today().isoformat()).replace("{question}", question.strip())
    call = invoke or (lambda p: invoke_json_with_backoff(QwenEngine(model_name=ask_model()), p))
    return parse_plan(call(prompt), question)


def domain_queries(plan: dict[str, Any]) -> dict[str, list[str]]:
    queries = {"main": [plan["main_query"], *plan["paraphrases"]]}
    for key in FIELD_KEYS:
        if plan["fields"][key]:
            queries[key] = [plan["fields"][key]]
    if plan["fields"]["objects"]:
        queries["objects"] = list(plan["fields"]["objects"])
    return queries


def query_texts(plan: dict[str, Any]) -> list[str]:
    return list(dict.fromkeys(t for texts in domain_queries(plan).values() for t in texts))
```

注意 `test_domain_queries_and_query_texts` 期望 `objects` 排在 `location` 后面：`domain_queries` 先按 `FIELD_KEYS` 顺序放字符串字段，最后放 `objects`。

- [ ] **Step 4: Implement `mgx/ask/select.py`**

```python
"""Cross-domain photo selection shared by both ask methods."""

from __future__ import annotations

from mgx.retrieve.nl import cross_select_photos


def select_photos(domain_hits: dict[str, dict[int, float]], *, limit: int) -> list[dict]:
    """`main` photos plus photos hit by at least two other domains, ranked by hit count then main score."""
    return [
        {
            "photo_id": pid,
            "matched_domains": {d: round(h[pid], 4) for d, h in domain_hits.items() if pid in h},
            "expanded": False,
            "via": [],
        }
        for pid in cross_select_photos(domain_hits, nl_key="main", limit=limit)
    ]
```

- [ ] **Step 5: Run tests**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_plan.py tests/test_cross_select.py -q`
Expected: 全部 PASS

- [ ] **Step 6: Commit**

```bash
git add mgx/ask/plan.py mgx/ask/select.py tests/test_ask_plan.py
git commit -m "feat(ask): query decomposition and cross-domain photo selection"
```

---

### Task 4: 图谱证据（字段域 + 边扩展 + 知识）

**Files:**
- Create: `mgx/ask/graph_retrieve.py`
- Test: `tests/test_ask_graph.py`

**Interfaces:**
- Consumes: `graph_unit_vectors`、`top_scores`、`search_knowledge`、`GRAPH_KNOWLEDGE_TYPES`（Task 2）；`domain_queries`（Task 3）；`select_photos`（Task 3）；`mgx.retrieve.nl._addr_hits(conn, text)`、`_time_struct_hits(conn, time_range)`；`mgx.mining.labels.photo_persons(conn) -> dict[int, list[str]]`
- Produces（`mgx.ask.graph_retrieve`）:
  - `people_hits(conn, names: list[str]) -> dict[int, float]`
  - `graph_domains(conn, plan, qvec: dict[str, list[float]]) -> dict[str, dict[int, float]]`
  - `expand_by_edges(conn, seeds: list[int], *, domains: Iterable[str], exclude: set[int], allowed: set[int] | None, limit: int) -> list[dict]`，每项 `{photo_id, matched_domains: {}, expanded: True, expand_score, via: [{edge, from_photo_id, weight}]}`
  - `graph_evidence(db_path: Path, plan, qvec, *, photo_limit: int, expand_limit: int, knowledge_limit: int) -> dict`，键 `photos`（每项额外带 `image_path`、`time`、`location`、`text`）、`knowledge`、`domain_hits: {domain: 命中数}`

- [ ] **Step 1: Write the failing tests**

`tests/test_ask_graph.py`：

```python
import pytest

from mgx.ask.index import embed_unique, ensure_ask_index
from mgx.ask.plan import parse_plan, query_texts
from mgx.graph.schema import connect_graph_db
from mgx.photo_io.manifest import run_dir


def _setup(ask_run, raw):
    run_id, root = ask_run
    ensure_ask_index(run_id, data_root=root)
    plan = parse_plan(raw, "q")
    return run_dir(run_id, data_root=root) / "graph.db", plan, embed_unique(query_texts(plan))


def _evidence(path, plan, qvec, photo_limit=1):
    from mgx.ask.graph_retrieve import graph_evidence

    return graph_evidence(path, plan, qvec, photo_limit=photo_limit, expand_limit=4, knowledge_limit=6)


def test_graph_evidence_selects_expands_by_address_and_finds_knowledge(ask_run):
    path, plan, qvec = _setup(ask_run, {"main_query": "在上海喝咖啡", "fields": {"event": "喝咖啡", "location": "上海"}})
    out = _evidence(path, plan, qvec)
    assert [(p["photo_id"], p["expanded"]) for p in out["photos"]] == [(1, False), (4, True)]
    assert out["photos"][1]["via"] == [{"edge": "address_edge", "from_photo_id": 1, "weight": 0.9}]
    assert out["photos"][0]["text"] == "在咖啡馆喝咖啡"
    assert out["photos"][0]["image_path"].endswith("p1.jpg")
    assert out["photos"][0]["time"] == "2024-03-01T10:00:00"
    assert [k["id"] for k in out["knowledge"]] == ["k_pat", "k_win"]
    assert set(out["domain_hits"]) == {"main", "event", "location"}


def test_time_range_limits_expansion(ask_run):
    raw = {"main_query": "喝咖啡", "time_range": {"start": "2024-03-01", "end": "2024-03-01"}}
    path, plan, qvec = _setup(ask_run, raw)
    out = _evidence(path, plan, qvec)
    assert [p["photo_id"] for p in out["photos"]] == [1, 4]
    assert out["photos"][1]["via"] == [{"edge": "time_day_edge", "from_photo_id": 1, "weight": 1.0}]

    path, plan, qvec = _setup(ask_run, {**raw, "time_range": {"start": "2024-02-01", "end": "2024-02-28"}})
    assert not [p for p in _evidence(path, plan, qvec)["photos"] if p["expanded"]]


def test_semantic_edge_threshold_is_configurable(ask_run, monkeypatch):
    path, plan, qvec = _setup(ask_run, {"main_query": "咖啡", "fields": {"environment": "室内咖啡馆"}})
    assert [p["photo_id"] for p in _evidence(path, plan, qvec)["photos"]] == [1]
    monkeypatch.setenv("MGX_ASK_EDGE_MIN_WEIGHT", "0.4")
    out = _evidence(path, plan, qvec)
    assert [(p["photo_id"], p["via"][0]["edge"] if p["via"] else None) for p in out["photos"]] == [
        (1, None), (2, "environment_edge"),
    ]


def test_field_domains_hit_matching_photo(ask_run):
    from mgx.ask.graph_retrieve import graph_domains

    path, plan, qvec = _setup(ask_run, {"main_query": "照片", "fields": {"objects": ["杯"], "text": "星巴克", "fuzzy_time": "下午"}})
    hits = graph_domains(connect_graph_db(path), plan, qvec)
    for domain in ("objects", "text", "fuzzy_time"):
        assert max(hits[domain], key=hits[domain].get) == 1


def test_people_hits_match_face_cluster_names(tagged_graph):
    from mgx.ask.graph_retrieve import people_hits

    assert people_hits(tagged_graph, ["人物 #1"]) == {1: 1.0, 2: 1.0}
    assert people_hits(tagged_graph, ["小王"]) == {}


def test_person_edge_pairs_take_max_weight(ask_run):
    from mgx.ask.graph_retrieve import expand_by_edges

    path, _, _ = _setup(ask_run, {"main_query": "q"})
    conn = connect_graph_db(path)
    for i, w in enumerate((0.85, 0.95)):
        conn.execute("INSERT INTO person_edge (id, source_node_id, target_node_id, source_face_id, target_face_id, weight)"
                     " VALUES (?, 1, 3, ?, ?, ?)", (f"pe{i}", f"a{i}", f"b{i}", w))
    out = expand_by_edges(conn, [1], domains=["people"], exclude={1}, allowed=None, limit=4)
    assert out == [{"photo_id": 3, "matched_domains": {}, "expanded": True, "expand_score": 0.95,
                    "via": [{"edge": "person_edge", "from_photo_id": 1, "weight": 0.95}]}]
```

`tagged_graph` 是 `tests/conftest.py` 里已有的 fixture（人物#1 ↔ 照片 1、2）。

- [ ] **Step 2: Run tests to verify they fail**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_graph.py -q`
Expected: FAIL，`ModuleNotFoundError: No module named 'mgx.ask.graph_retrieve'`

- [ ] **Step 3: Implement `mgx/ask/graph_retrieve.py`**

```python
"""Memory-graph evidence for one question: per-field domains over graph.db, cross selection, edge expansion, knowledge."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from mgx.ask.index import GRAPH_KNOWLEDGE_TYPES, graph_unit_vectors, search_knowledge, top_scores
from mgx.ask.plan import domain_queries
from mgx.ask.select import select_photos
from mgx.graph.schema import NODE_TYPE_MEMORY, connect_graph_db
from mgx.mining.labels import photo_persons
from mgx.retrieve.nl import _addr_hits, _time_struct_hits

DOMAIN_LIMIT = 30
SEED_COUNT = 5
ADDRESS_EDGE_MIN_WEIGHT = 0.85

_EVENT_UNITS = [("ai_semantic", "event"), ("alias", "event")]
_UNIT_KINDS = {
    "main": _EVENT_UNITS,
    "event": _EVENT_UNITS,
    "environment": [("environment", None)],
    "objects": [("object", None)],
    "fuzzy_time": [("ai_semantic", "time"), ("alias", "time")],
    "text": [("ocr", None)],
}
_DOMAIN_EDGES = {
    "location": "address_edge",
    "main": "ai_event_edge",
    "event": "ai_event_edge",
    "environment": "environment_edge",
    "objects": "object_edge",
    "fuzzy_time": "ai_time_edge",
    "time_range": "time_day_edge",
    "people": "person_edge",
}


def _edge_min_weight(table: str) -> float:
    if table == "address_edge":
        return ADDRESS_EDGE_MIN_WEIGHT
    return float(os.getenv("MGX_ASK_EDGE_MIN_WEIGHT", "0.8"))


def _squash(text: str) -> str:
    return "".join(str(text).split())


def people_hits(conn: sqlite3.Connection, names: list[str]) -> dict[int, float]:
    wanted = {_squash(n) for n in names}
    return {pid: 1.0 for pid, labels in photo_persons(conn).items() if wanted & {_squash(label) for label in labels}}


def graph_domains(conn: sqlite3.Connection, plan: dict[str, Any], qvec: dict[str, list[float]]) -> dict[str, dict[int, float]]:
    hits: dict[str, dict[int, float]] = {}
    for domain, texts in domain_queries(plan).items():
        if domain == "location":
            hits[domain] = _addr_hits(conn, texts[0])
        else:
            keys, matrix = graph_unit_vectors(conn, _UNIT_KINDS[domain])
            hits[domain] = top_scores(keys, matrix, [qvec[t] for t in texts], DOMAIN_LIMIT)
    if plan["time_range"]:
        hits["time_range"] = _time_struct_hits(conn, plan["time_range"])
    if plan["people"]:
        hits["people"] = people_hits(conn, plan["people"])
    return hits


def expand_by_edges(
    conn: sqlite3.Connection,
    seeds: list[int],
    *,
    domains: Iterable[str],
    exclude: set[int],
    allowed: set[int] | None,
    limit: int,
) -> list[dict]:
    """Neighbours of the seed photos along the edge tables of the active domains; score = sum of per-(edge, seed) max weight."""
    rows = conn.execute("SELECT id, photo_id FROM nodes WHERE type=? AND photo_id IS NOT NULL", (NODE_TYPE_MEMORY,)).fetchall()
    node_of = {int(r[1]): int(r[0]) for r in rows}
    photo_of = {int(r[0]): int(r[1]) for r in rows}
    seed_nodes = {node_of[p]: p for p in seeds if p in node_of}
    if not seed_nodes or limit <= 0:
        return []
    marks = ",".join("?" * len(seed_nodes))
    best: dict[tuple[str, int, int], float] = {}
    for table in sorted({_DOMAIN_EDGES[d] for d in domains if d in _DOMAIN_EDGES}):
        edges = conn.execute(
            f"SELECT source_node_id, target_node_id, weight FROM {table} "
            f"WHERE weight >= ? AND (source_node_id IN ({marks}) OR target_node_id IN ({marks}))",
            [_edge_min_weight(table), *seed_nodes, *seed_nodes],
        ).fetchall()
        for src, dst, weight in edges:
            for a, b in ((int(src), int(dst)), (int(dst), int(src))):
                neighbor = photo_of.get(b)
                if a not in seed_nodes or neighbor is None or neighbor in exclude:
                    continue
                if allowed is not None and neighbor not in allowed:
                    continue
                key = (table, seed_nodes[a], neighbor)
                best[key] = max(best.get(key, 0.0), float(weight))
    scores: dict[int, float] = {}
    via: dict[int, list[dict]] = {}
    for (table, seed, neighbor), weight in best.items():
        scores[neighbor] = scores.get(neighbor, 0.0) + weight
        via.setdefault(neighbor, []).append({"edge": table, "from_photo_id": seed, "weight": round(weight, 4)})
    ranked = sorted(scores, key=scores.__getitem__, reverse=True)[:limit]
    return [
        {
            "photo_id": pid,
            "matched_domains": {},
            "expanded": True,
            "expand_score": round(scores[pid], 4),
            "via": sorted(via[pid], key=lambda v: -v["weight"]),
        }
        for pid in ranked
    ]


def _photo_details(conn: sqlite3.Connection, photo_ids: list[int]) -> dict[int, dict]:
    if not photo_ids:
        return {}
    rows = conn.execute(
        f"SELECT photo_id, payload_json FROM nodes WHERE type=? AND photo_id IN ({','.join('?' * len(photo_ids))})",
        [NODE_TYPE_MEMORY, *photo_ids],
    ).fetchall()
    out = {}
    for r in rows:
        payload = json.loads(r[1] or "{}")
        out[int(r[0])] = {
            "image_path": payload.get("image_path") or "",
            "time": (payload.get("time") or {}).get("absolute") or "",
            "location": (payload.get("location") or {}).get("full") or "",
            "text": payload.get("ai_event") or "",
        }
    return out


def graph_evidence(
    db_path: Path,
    plan: dict[str, Any],
    qvec: dict[str, list[float]],
    *,
    photo_limit: int,
    expand_limit: int,
    knowledge_limit: int,
) -> dict[str, Any]:
    conn = connect_graph_db(db_path)
    try:
        hits = graph_domains(conn, plan, qvec)
        photos = select_photos(hits, limit=photo_limit)
        selected = [p["photo_id"] for p in photos]
        allowed = set(hits["time_range"]) if plan["time_range"] else None
        photos += expand_by_edges(
            conn, selected[:SEED_COUNT], domains=hits.keys(), exclude=set(selected), allowed=allowed, limit=expand_limit
        )
        details = _photo_details(conn, [p["photo_id"] for p in photos])
        photos = [{**p, **details.get(p["photo_id"], {})} for p in photos]
        main_vecs = [qvec[t] for t in domain_queries(plan)["main"]]
        knowledge = search_knowledge(conn, GRAPH_KNOWLEDGE_TYPES, main_vecs, knowledge_limit)
    finally:
        conn.close()
    return {"photos": photos, "knowledge": knowledge, "domain_hits": {d: len(h) for d, h in hits.items()}}
```

- [ ] **Step 4: Run tests**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_graph.py -q`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add mgx/ask/graph_retrieve.py tests/test_ask_graph.py
git commit -m "feat(ask): memory graph evidence with field domains and edge expansion"
```

---

### Task 5: Baseline 证据

**Files:**
- Create: `mgx/ask/baseline_retrieve.py`
- Test: `tests/test_ask_baseline.py`

**Interfaces:**
- Consumes: `baseline_field_vectors`、`top_scores`、`search_knowledge`、`BASELINE_KNOWLEDGE_TYPES`（Task 2）；`domain_queries`、`select_photos`（Task 3）
- Produces（`mgx.ask.baseline_retrieve`）:
  - `exif_range_hits(conn, time_range: dict) -> dict[int, float]`
  - `baseline_domains(conn, plan, qvec) -> dict[str, dict[int, float]]`
  - `baseline_evidence(db_path: Path, plan, qvec, *, photo_limit: int, knowledge_limit: int) -> dict`，键同 `graph_evidence`，照片都不带扩展

- [ ] **Step 1: Write the failing tests**

`tests/test_ask_baseline.py`：

```python
from mgx.ask.index import embed_unique, ensure_ask_index
from mgx.ask.plan import parse_plan, query_texts
from mgx.baseline.store import connect_baseline_db
from mgx.photo_io.manifest import run_dir

PLAN = {"main_query": "在上海喝咖啡", "fields": {"event": "喝咖啡", "location": "上海"}}


def _setup(ask_run, raw=PLAN):
    run_id, root = ask_run
    ensure_ask_index(run_id, data_root=root)
    plan = parse_plan(raw, "q")
    return run_dir(run_id, data_root=root) / "baseline.db", plan, embed_unique(query_texts(plan))


def test_baseline_evidence_uses_only_baseline_db(ask_run):
    from mgx.ask.baseline_retrieve import baseline_evidence

    path, plan, qvec = _setup(ask_run)
    (path.parent / "graph.db").unlink()
    out = baseline_evidence(path, plan, qvec, photo_limit=1, knowledge_limit=6)
    assert [(p["photo_id"], p["expanded"]) for p in out["photos"]] == [(1, False)]
    assert out["photos"][0]["text"] == "在咖啡馆喝咖啡"
    assert out["photos"][0]["location"] == "中国上海市"
    assert out["photos"][0]["image_path"].endswith("p1.jpg")
    assert [k["id"] for k in out["knowledge"]] == ["b_omni"]
    assert set(out["domain_hits"]) == {"main", "event", "location"}


def test_location_domain_reads_address_text(ask_run):
    from mgx.ask.baseline_retrieve import baseline_domains

    path, plan, qvec = _setup(ask_run)
    hits = baseline_domains(connect_baseline_db(path), plan, qvec)["location"]
    assert set(sorted(hits, key=hits.get, reverse=True)[:2]) == {1, 4}


def test_exif_range_hits(ask_run):
    from mgx.ask.baseline_retrieve import exif_range_hits

    path, _, _ = _setup(ask_run)
    conn = connect_baseline_db(path)
    assert exif_range_hits(conn, {"start": "2024-03-01", "end": "2024-03-01"}) == {1: 1.0, 4: 1.0}
    assert exif_range_hits(conn, {"start": "2023-01-01", "end": "2023-12-31"}) == {2: 1.0, 3: 1.0}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_baseline.py -q`
Expected: FAIL，`ModuleNotFoundError`

- [ ] **Step 3: Implement `mgx/ask/baseline_retrieve.py`**

```python
"""OmniQuery-baseline evidence for one question: per-field domains over baseline.db, cross selection, omniquery knowledge."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from mgx.ask.index import BASELINE_KNOWLEDGE_TYPES, baseline_field_vectors, search_knowledge, top_scores
from mgx.ask.plan import domain_queries
from mgx.ask.select import select_photos
from mgx.baseline.store import connect_baseline_db

DOMAIN_LIMIT = 30
_FIELDS = {
    "main": ["caption"],
    "event": ["activity"],
    "environment": ["environment"],
    "objects": ["object"],
    "fuzzy_time": ["fuzzy_time"],
    "location": ["fuzzy_location", "address_full"],
    "text": ["ocr"],
}


def exif_range_hits(conn: sqlite3.Connection, time_range: dict[str, str]) -> dict[int, float]:
    start, end = time_range["start"], time_range["end"]
    return {
        int(pid): 1.0
        for pid, exif in conn.execute("SELECT photo_id, exif_time FROM photo_info")
        if exif and start <= str(exif)[:10] <= end
    }


def baseline_domains(conn: sqlite3.Connection, plan: dict[str, Any], qvec: dict[str, list[float]]) -> dict[str, dict[int, float]]:
    hits: dict[str, dict[int, float]] = {}
    for domain, texts in domain_queries(plan).items():
        keys, matrix = baseline_field_vectors(conn, _FIELDS[domain])
        hits[domain] = top_scores(keys, matrix, [qvec[t] for t in texts], DOMAIN_LIMIT)
    if plan["time_range"]:
        hits["time_range"] = exif_range_hits(conn, plan["time_range"])
    return hits


def _photo_details(conn: sqlite3.Connection, photo_ids: list[int]) -> dict[int, dict]:
    if not photo_ids:
        return {}
    rows = conn.execute(
        "SELECT photo_id, jpeg_path, exif_time, address_full, caption FROM photo_info "
        f"WHERE photo_id IN ({','.join('?' * len(photo_ids))})",
        photo_ids,
    ).fetchall()
    return {
        int(pid): {"image_path": jpeg or "", "time": exif or "", "location": address or "", "text": caption or ""}
        for pid, jpeg, exif, address, caption in rows
    }


def baseline_evidence(
    db_path: Path,
    plan: dict[str, Any],
    qvec: dict[str, list[float]],
    *,
    photo_limit: int,
    knowledge_limit: int,
) -> dict[str, Any]:
    conn = connect_baseline_db(db_path)
    try:
        hits = baseline_domains(conn, plan, qvec)
        photos = select_photos(hits, limit=photo_limit)
        details = _photo_details(conn, [p["photo_id"] for p in photos])
        photos = [{**p, **details.get(p["photo_id"], {})} for p in photos]
        main_vecs = [qvec[t] for t in domain_queries(plan)["main"]]
        knowledge = search_knowledge(conn, BASELINE_KNOWLEDGE_TYPES, main_vecs, knowledge_limit)
    finally:
        conn.close()
    return {"photos": photos, "knowledge": knowledge, "domain_hits": {d: len(h) for d, h in hits.items()}}
```

- [ ] **Step 4: Run tests**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_baseline.py -q`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add mgx/ask/baseline_retrieve.py tests/test_ask_baseline.py
git commit -m "feat(ask): OmniQuery baseline evidence over photo_info fields"
```

---

### Task 6: 共用回答

**Files:**
- Create: `mgx/ask/answer.py`
- Test: `tests/test_ask_answer.py`

**Interfaces:**
- Consumes: `ask_model`（Task 3）；`mgx.llm.QwenEngine`、`invoke_text_with_backoff(engine, prompt, *, image=...) -> str | None`
- Produces（`mgx.ask.answer`）:
  - `Generate = Callable[[str, list[str]], Optional[str]]`
  - `image_data_url(path, max_side=1024) -> str`
  - `build_prompt(question, photos, knowledge, image_flags: list[bool]) -> str`
  - `parse_citations(answer, photos, knowledge) -> tuple[list[int], list[str]]`
  - `default_generate(prompt, images) -> Optional[str]`
  - `answer_question(question, evidence: dict, *, generate: Generate | None = None) -> dict`，返回 `{answer, cited_photo_ids, cited_knowledge_ids}`；模型返回 `None` 时抛 `RuntimeError`

- [ ] **Step 1: Write the failing tests**

`tests/test_ask_answer.py`：

```python
import base64
import io

import pytest
from PIL import Image

from mgx.ask.answer import answer_question, build_prompt, image_data_url, parse_citations

PHOTOS = [
    {"photo_id": 1, "image_path": "", "time": "2024-03-01T10:00:00", "location": "中国上海市", "text": "喝咖啡"},
    {"photo_id": 4, "image_path": "", "time": "", "location": "", "text": "朋友聚会"},
]
KNOWLEDGE = [{"id": "ka", "title": "常去咖啡馆", "summary": "用户常喝咖啡"}, {"id": "kb", "title": "爱聚会", "summary": "周末聚会"}]


def test_image_data_url_shrinks_long_side(tmp_path):
    path = tmp_path / "big.png"
    Image.new("RGB", (2000, 1000), (10, 20, 30)).save(path)
    url = image_data_url(path)
    assert url.startswith("data:image/jpeg;base64,")
    img = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert img.size == (1024, 512)


def test_build_prompt_lists_photos_and_knowledge():
    prompt = build_prompt("我喝过咖啡吗", PHOTOS, KNOWLEDGE, [True, False])
    assert "[P1] 2024-03-01T10:00:00 | 中国上海市 | 喝咖啡" in prompt
    assert "[P4]（无图像） 时间未知 | 地点未知 | 朋友聚会" in prompt
    assert "[K2] 爱聚会：周末聚会" in prompt
    assert prompt.rstrip().endswith("问题：我喝过咖啡吗")


def test_build_prompt_marks_empty_evidence():
    assert build_prompt("q", [], [], []).count("（无）") == 2


def test_parse_citations_keeps_only_passed_evidence():
    assert parse_citations("见 [P1][P9][P1]，参考 [K2][K7]", PHOTOS, KNOWLEDGE) == ([1], ["kb"])


def test_answer_question_sends_existing_images(tmp_path):
    path = tmp_path / "p1.jpg"
    Image.new("RGB", (32, 32)).save(path)
    photos = [{**PHOTOS[0], "image_path": str(path)}, PHOTOS[1]]
    sent = {}

    def fake(prompt, images):
        sent.update(prompt=prompt, images=images)
        return " 喝过 [P1] [K1] "

    out = answer_question("我喝过咖啡吗", {"photos": photos, "knowledge": KNOWLEDGE}, generate=fake)
    assert out == {"answer": "喝过 [P1] [K1]", "cited_photo_ids": [1], "cited_knowledge_ids": ["ka"]}
    assert len(sent["images"]) == 1
    assert "[P4]（无图像）" in sent["prompt"]


def test_answer_question_raises_when_model_fails():
    with pytest.raises(RuntimeError, match="answer model call failed"):
        answer_question("q", {"photos": [], "knowledge": []}, generate=lambda p, i: None)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_answer.py -q`
Expected: FAIL，`ModuleNotFoundError`

- [ ] **Step 3: Implement `mgx/ask/answer.py`**

```python
"""Shared answer step: one multimodal call over a method's retrieved photos and knowledge."""

from __future__ import annotations

import base64
import io
import re
from pathlib import Path
from typing import Any, Callable, Optional

from PIL import Image, ImageOps

from mgx.ask.plan import ask_model
from mgx.llm import QwenEngine, invoke_text_with_backoff

MAX_IMAGE_SIDE = 1024
_PHOTO_REF = re.compile(r"\[P(\d+)\]")
_KNOWLEDGE_REF = re.compile(r"\[K(\d+)\]")

ANSWER_PROMPT = """你是用户的个人照片记忆助手。下面是为这个问题检索到的照片和知识。照片图像按「照片」列表的顺序附在后面；标了「无图像」的照片只有文字。

只根据这些照片和知识回答用户的问题。用 [P照片编号]、[K知识编号] 标注每个结论的依据，例如 [P12]、[K3]。证据不足时直接说不知道或无法确定，不要编造。

照片：
{photos}

知识：
{knowledge}

问题：{question}
"""

Generate = Callable[[str, list[str]], Optional[str]]


def image_data_url(path: str | Path, max_side: int = MAX_IMAGE_SIDE) -> str:
    with Image.open(path) as src:
        img = ImageOps.exif_transpose(src).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _photo_line(photo: dict[str, Any], has_image: bool) -> str:
    mark = "" if has_image else "（无图像）"
    return (
        f"[P{photo['photo_id']}]{mark} {photo.get('time') or '时间未知'} | "
        f"{photo.get('location') or '地点未知'} | {photo.get('text') or ''}"
    )


def build_prompt(question: str, photos: list[dict], knowledge: list[dict], image_flags: list[bool]) -> str:
    photo_lines = "\n".join(_photo_line(p, f) for p, f in zip(photos, image_flags)) or "（无）"
    knowledge_lines = "\n".join(f"[K{i}] {k['title']}：{k['summary']}" for i, k in enumerate(knowledge, start=1)) or "（无）"
    return (
        ANSWER_PROMPT.replace("{photos}", photo_lines)
        .replace("{knowledge}", knowledge_lines)
        .replace("{question}", question.strip())
    )


def parse_citations(answer: str, photos: list[dict], knowledge: list[dict]) -> tuple[list[int], list[str]]:
    photo_ids = {p["photo_id"] for p in photos}
    cited_photos = [pid for pid in dict.fromkeys(int(m) for m in _PHOTO_REF.findall(answer)) if pid in photo_ids]
    cited_knowledge = [
        knowledge[i - 1]["id"] for i in dict.fromkeys(int(m) for m in _KNOWLEDGE_REF.findall(answer)) if 1 <= i <= len(knowledge)
    ]
    return cited_photos, cited_knowledge


def default_generate(prompt: str, images: list[str]) -> Optional[str]:
    return invoke_text_with_backoff(QwenEngine(model_name=ask_model()), prompt, image=images or None)


def answer_question(question: str, evidence: dict[str, Any], *, generate: Optional[Generate] = None) -> dict[str, Any]:
    photos, knowledge = evidence["photos"], evidence["knowledge"]
    flags = [bool(p.get("image_path")) and Path(p["image_path"]).is_file() for p in photos]
    images = [image_data_url(p["image_path"]) for p, has_image in zip(photos, flags) if has_image]
    reply = (generate or default_generate)(build_prompt(question, photos, knowledge, flags), images)
    if reply is None:
        raise RuntimeError("answer model call failed")
    cited_photos, cited_knowledge = parse_citations(reply, photos, knowledge)
    return {"answer": reply.strip(), "cited_photo_ids": cited_photos, "cited_knowledge_ids": cited_knowledge}
```

- [ ] **Step 4: Run tests**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_answer.py -q`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add mgx/ask/answer.py tests/test_ask_answer.py
git commit -m "feat(ask): shared multimodal answer step with citations"
```

---

### Task 7: 日志与 `ask()` 编排

**Files:**
- Create: `mgx/ask/log.py`
- Create: `mgx/ask/service.py`
- Test: `tests/test_ask_service.py`

**Interfaces:**
- Consumes: Task 2–6 全部公开函数
- Produces:
  - `mgx.ask.log.assign_slots(query_id: str) -> dict[str, str]`（现固定 `{"left": "graph", "right": "baseline"}`）
  - `mgx.ask.log.log_record(result: dict) -> dict`、`append_log(run_path: Path, record: dict) -> None`
  - `mgx.ask.service.ask(run_id, question, *, data_root=None, plan_invoke=None, generate=None) -> dict`，返回 `{query_id, created_at, question, plan, plan_ms, panels: [{slot, method, answer, photos, knowledge, cited_photo_ids, cited_knowledge_ids, domain_hits, timings, error}]}`；每张照片带 `url`

- [ ] **Step 1: Write the failing tests**

`tests/test_ask_service.py`：

```python
import json

import pytest

from mgx.photo_io.manifest import run_dir

PLAN = {"main_query": "在上海喝咖啡", "paraphrases": ["上海的咖啡馆"], "fields": {"event": "喝咖啡", "location": "上海"}}


@pytest.fixture
def run(ask_run, monkeypatch):
    monkeypatch.setenv("MGX_ASK_PHOTO_LIMIT", "1")
    return ask_run


def _ask(run, **kw):
    from mgx.ask.service import ask

    run_id, root = run
    kw.setdefault("plan_invoke", lambda prompt: PLAN)
    kw.setdefault("generate", lambda prompt, images: "在上海喝过咖啡 [P1][K1]")
    return ask(run_id, "我在上海喝过咖啡吗", data_root=root, **kw)


def _log_lines(run):
    run_id, root = run
    return (run_dir(run_id, data_root=root) / "ask_log.jsonl").read_text(encoding="utf-8").splitlines()


def test_ask_returns_two_panels_and_logs(run):
    out = _ask(run)
    assert [(p["slot"], p["method"]) for p in out["panels"]] == [("left", "graph"), ("right", "baseline")]
    left, right = out["panels"]
    assert [(p["photo_id"], p["expanded"]) for p in left["photos"]] == [(1, False), (4, True)]
    assert left["photos"][0]["url"] == f"/media/{run[0]}/photo/1"
    assert left["cited_knowledge_ids"] == ["k_pat"] and right["cited_knowledge_ids"] == ["b_omni"]
    assert [p["photo_id"] for p in right["photos"]] == [1]
    assert left["error"] is None and right["error"] is None
    assert set(left["timings"]) == {"retrieve_ms", "answer_ms"}

    lines = _log_lines(run)
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["query_id"] == out["query_id"]
    assert record["slots"] == {"left": "graph", "right": "baseline"}
    assert record["panels"]["graph"]["photos"] == [{"photo_id": 1, "expanded": False}, {"photo_id": 4, "expanded": True}]
    assert record["panels"]["baseline"]["knowledge_ids"] == ["b_omni"]
    assert record["panels"]["graph"]["cited_photo_ids"] == [1]


def test_missing_baseline_db_only_breaks_right_panel(run):
    run_id, root = run
    (run_dir(run_id, data_root=root) / "baseline.db").unlink()
    left, right = _ask(run)["panels"]
    assert right["error"] == "baseline.db not found" and right["photos"] == []
    assert left["error"] is None and left["answer"]


def test_answer_failure_keeps_evidence(run):
    left, right = _ask(run, generate=lambda prompt, images: None)["panels"]
    assert left["error"] == "RuntimeError: answer model call failed"
    assert left["answer"] == "" and left["photos"]


def test_plan_fallback_still_answers(run):
    out = _ask(run, plan_invoke=lambda prompt: None)
    assert out["plan"]["plan_fallback"] is True
    assert out["plan"]["main_query"] == "我在上海喝过咖啡吗"
    assert all(p["error"] is None for p in out["panels"])
    _ask(run)
    assert len(_log_lines(run)) == 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_service.py -q`
Expected: FAIL，`ModuleNotFoundError`

- [ ] **Step 3: Implement `mgx/ask/log.py`**

```python
"""Per-run ask log (ask_log.jsonl) and panel slot assignment."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

LOG_NAME = "ask_log.jsonl"


def assign_slots(query_id: str) -> dict[str, str]:
    """Which method fills which panel; fixed until the blind scoring UI randomizes it per query."""
    return {"left": "graph", "right": "baseline"}


def log_record(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "query_id": result["query_id"],
        "created_at": result["created_at"],
        "question": result["question"],
        "plan": result["plan"],
        "plan_ms": result["plan_ms"],
        "slots": {p["slot"]: p["method"] for p in result["panels"]},
        "panels": {
            p["method"]: {
                "photos": [{"photo_id": x["photo_id"], "expanded": x["expanded"]} for x in p["photos"]],
                "knowledge_ids": [k["id"] for k in p["knowledge"]],
                "answer": p["answer"],
                "cited_photo_ids": p["cited_photo_ids"],
                "cited_knowledge_ids": p["cited_knowledge_ids"],
                "domain_hits": p["domain_hits"],
                "timings": p["timings"],
                "error": p["error"],
            }
            for p in result["panels"]
        },
    }


def append_log(run_path: Path, record: dict[str, Any]) -> None:
    with open(run_path / LOG_NAME, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
```

- [ ] **Step 4: Implement `mgx/ask/service.py`**

```python
"""Ask one question against both memory methods and log the side-by-side result."""

from __future__ import annotations

import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from mgx.ask.answer import Generate, answer_question
from mgx.ask.baseline_retrieve import baseline_evidence
from mgx.ask.graph_retrieve import graph_evidence
from mgx.ask.index import embed_unique, ensure_ask_index
from mgx.ask.log import append_log, assign_slots, log_record
from mgx.ask.plan import make_plan, query_texts
from mgx.concurrency import thread_map
from mgx.config import DATA_ROOT
from mgx.photo_io.manifest import run_dir


def _env_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def _retrieve(method: str, db_path: Path, plan: dict, qvec: dict) -> dict[str, Any]:
    photo_limit = _env_int("MGX_ASK_PHOTO_LIMIT", 8)
    knowledge_limit = _env_int("MGX_ASK_KNOWLEDGE_LIMIT", 6)
    if method == "graph":
        return graph_evidence(
            db_path, plan, qvec, photo_limit=photo_limit,
            expand_limit=_env_int("MGX_ASK_EXPAND_LIMIT", 4), knowledge_limit=knowledge_limit,
        )
    return baseline_evidence(db_path, plan, qvec, photo_limit=photo_limit, knowledge_limit=knowledge_limit)


_DB_NAMES = {"graph": "graph.db", "baseline": "baseline.db"}


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _panel(method: str, run_id: str, rdir: Path, question: str, plan: dict, qvec: dict, generate: Optional[Generate]) -> dict:
    out: dict[str, Any] = {
        "method": method, "answer": "", "photos": [], "knowledge": [], "cited_photo_ids": [],
        "cited_knowledge_ids": [], "domain_hits": {}, "timings": {}, "error": None,
    }
    db_path = rdir / _DB_NAMES[method]
    if not db_path.is_file():
        out["error"] = f"{db_path.name} not found"
        return out
    try:
        start = time.perf_counter()
        out.update(_retrieve(method, db_path, plan, qvec))
        out["timings"]["retrieve_ms"] = _ms(start)
        for photo in out["photos"]:
            photo["url"] = f"/media/{run_id}/photo/{photo['photo_id']}"
        start = time.perf_counter()
        out.update(answer_question(question, out, generate=generate))
        out["timings"]["answer_ms"] = _ms(start)
    except Exception as exc:  # a failing panel must not blank the other one
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def ask(
    run_id: str,
    question: str,
    *,
    data_root: Path | None = None,
    plan_invoke: Optional[Callable[[str], Any]] = None,
    generate: Optional[Generate] = None,
) -> dict[str, Any]:
    root = Path(data_root or DATA_ROOT).expanduser().resolve()
    rdir = run_dir(run_id, data_root=root)
    query_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    start = time.perf_counter()
    plan = make_plan(question, invoke=plan_invoke)
    plan_ms = _ms(start)
    ensure_ask_index(run_id, data_root=root)
    qvec = embed_unique(query_texts(plan))
    slots = assign_slots(query_id)
    panels = thread_map(
        lambda method: _panel(method, run_id, rdir, question, plan, qvec, generate), list(slots.values()), workers=2
    )
    result = {
        "query_id": query_id,
        "created_at": created_at,
        "question": question,
        "plan": plan,
        "plan_ms": plan_ms,
        "panels": [{"slot": slot, **panel} for slot, panel in zip(slots, panels)],
    }
    append_log(rdir, log_record(result))
    return result
```

- [ ] **Step 5: Run tests**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_service.py -q`
Expected: 4 passed

- [ ] **Step 6: Commit**

```bash
git add mgx/ask/log.py mgx/ask/service.py tests/test_ask_service.py
git commit -m "feat(ask): two-panel ask service with per-run log"
```

---

### Task 8: 接口

**Files:**
- Modify: `mgx/api/app.py`（import 区与 `api_retrieve` 之后）
- Test: `tests/test_ask_api.py`

**Interfaces:**
- Consumes: `mgx.ask.service.ask`
- Produces: `POST /api/runs/<run_id>/ask`，body `{"question": str}`；空问题 400，run 不存在 404，否则 200 返回 `ask()` 结果

- [ ] **Step 1: Write the failing tests**

`tests/test_ask_api.py`：

```python
from mgx.api.app import create_app

PLAN = {"main_query": "在上海喝咖啡", "fields": {"location": "上海"}}


def _client(root):
    app = create_app(data_root=root)
    app.config["TESTING"] = True
    return app.test_client()


def test_ask_route_validates_input(ask_run):
    run_id, root = ask_run
    client = _client(root)
    assert client.post(f"/api/runs/{run_id}/ask", json={"question": "  "}).status_code == 400
    assert client.post("/api/runs/nope/ask", json={"question": "咖啡"}).status_code == 404


def test_ask_route_returns_panels(ask_run, monkeypatch):
    run_id, root = ask_run
    monkeypatch.setattr("mgx.ask.plan.QwenEngine", lambda **kw: None)
    monkeypatch.setattr("mgx.ask.plan.invoke_json_with_backoff", lambda engine, prompt: PLAN)
    monkeypatch.setattr("mgx.ask.answer.default_generate", lambda prompt, images: "上海 [P1]")
    resp = _client(root).post(f"/api/runs/{run_id}/ask", json={"question": "我在上海喝过咖啡吗"})
    assert resp.status_code == 200
    body = resp.get_json()
    assert [p["method"] for p in body["panels"]] == ["graph", "baseline"]
    assert body["panels"][0]["answer"] == "上海 [P1]"
    assert body["panels"][1]["cited_photo_ids"] == [1]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_api.py -q`
Expected: FAIL（405 或 404，路由不存在）

- [ ] **Step 3: Implement**

`mgx/api/app.py` import 区加：

```python
from mgx.ask.service import ask
```

在 `api_retrieve` 路由函数之后加：

```python
    @app.post("/api/runs/<run_id>/ask")
    def api_ask(run_id: str):
        body = request.get_json(silent=True) or {}
        question = str(body.get("question") or "").strip()
        if not question:
            return jsonify({"error": "question is required"}), 400
        if not run_dir(run_id, data_root=_data_root()).is_dir():
            return jsonify({"error": "run not found"}), 404
        return jsonify(ask(run_id, question, data_root=_data_root()))
```

- [ ] **Step 4: Run tests**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_api.py tests/test_api_runs.py -q`
Expected: 全部 PASS

- [ ] **Step 5: Commit**

```bash
git add mgx/api/app.py tests/test_ask_api.py
git commit -m "feat(ask): POST /api/runs/<run_id>/ask"
```

---

### Task 9: Ask 页面与冒烟

**Files:**
- Modify: `web/index.html`（nav 与 `tab-retrieve` 之后）
- Modify: `web/app.js`（`btnRetrieve` 监听之后、`loadConfig()` 之前）
- Modify: `web/style.css`（末尾）

**Interfaces:**
- Consumes: Task 8 的接口返回结构

- [ ] **Step 1: HTML**

`web/index.html` nav 里 `Retrieve` 按钮后加：

```html
    <button data-tab="ask">Ask</button>
```

`tab-retrieve` section 之后加：

```html
    <section id="tab-ask" class="tab">
      <h2>Ask</h2>
      <details><summary>查询拆解</summary><pre id="askPlan"></pre></details>
      <div class="ask-panels">
        <article class="ask-panel" id="askLeft"></article>
        <article class="ask-panel" id="askRight"></article>
      </div>
      <form id="askForm" class="ask-bar">
        <input id="askInput" type="text" placeholder="问问你的照片，比如：我在上海喝过咖啡吗？" autocomplete="off" />
        <button id="askSend" type="submit">发送</button>
      </form>
    </section>
```

- [ ] **Step 2: JS**

`web/app.js` 在 `$("btnRetrieve").addEventListener(...)` 块之后加：

```js
  const METHOD_LABELS = { graph: "Memory graph", baseline: "OmniQuery baseline" };

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function renderPanel(target, panel) {
    target.innerHTML = "";
    target.append(el("h3", "", METHOD_LABELS[panel.method] || panel.method));
    if (panel.error) target.append(el("p", "ask-error", panel.error));
    target.append(el("div", "ask-answer", panel.answer || (panel.error ? "" : "（无回答）")));
    const cited = new Set(panel.cited_photo_ids || []);
    const grid = el("div", "grid");
    for (const p of panel.photos || []) {
      const fig = el("figure", [p.expanded ? "expanded" : "", cited.has(p.photo_id) ? "cited" : ""].join(" ").trim());
      const img = document.createElement("img");
      img.src = p.url;
      img.alt = `P${p.photo_id}`;
      img.loading = "lazy";
      const label = p.expanded
        ? `P${p.photo_id} 图谱扩展 ${(p.via || []).map((v) => `${v.edge}←P${v.from_photo_id}`).join(", ")}`
        : `P${p.photo_id} ${Object.keys(p.matched_domains || {}).join(",")}`;
      fig.append(img, el("figcaption", "", label));
      grid.append(fig);
    }
    target.append(grid);
    const citedKnowledge = new Set(panel.cited_knowledge_ids || []);
    const details = el("details", "ask-knowledge");
    details.append(el("summary", "", `知识 ${(panel.knowledge || []).length} 条`));
    const list = el("ol");
    for (const k of panel.knowledge || []) {
      list.append(el("li", citedKnowledge.has(k.id) ? "cited" : "", `[${k.knowledge_type}] ${k.title}：${k.summary} (${k.score})`));
    }
    details.append(list);
    const t = panel.timings || {};
    target.append(details, el("p", "ask-meta", `检索 ${t.retrieve_ms ?? "-"} ms · 回答 ${t.answer_ms ?? "-"} ms`));
  }

  $("askForm").addEventListener("submit", async (event) => {
    event.preventDefault();
    const runId = activeRunId();
    const question = $("askInput").value.trim();
    if (!runId || !question) return;
    $("askSend").disabled = true;
    $("askLeft").textContent = "检索中…";
    $("askRight").textContent = "检索中…";
    try {
      const data = await api(`/api/runs/${runId}/ask`, { method: "POST", body: JSON.stringify({ question }) });
      setOut($("askPlan"), data.plan);
      for (const panel of data.panels) {
        renderPanel(panel.slot === "left" ? $("askLeft") : $("askRight"), panel);
      }
    } catch (err) {
      $("askLeft").textContent = String(err);
      $("askRight").textContent = "";
    } finally {
      $("askSend").disabled = false;
    }
  });
```

- [ ] **Step 3: CSS**

`web/style.css` 末尾追加：

```css
.ask-panels {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1rem;
  align-items: start;
  padding-bottom: 5rem;
}

.ask-panel {
  background: var(--card);
  border: 1px solid var(--line);
  padding: 0.75rem 1rem;
  min-height: 12rem;
}

.ask-panel h3 { margin: 0 0 0.5rem; font-size: 1rem; }
.ask-answer { white-space: pre-wrap; line-height: 1.6; }
.ask-error { color: #9b2c2c; }
.ask-meta { color: var(--muted); font-size: 0.8rem; }
.ask-panel figure.expanded { border-style: dashed; border-color: var(--accent); }
.ask-panel figure.cited, .ask-knowledge li.cited { outline: 2px solid var(--accent); }

.ask-bar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  gap: 0.5rem;
  padding: 0.75rem 1.25rem;
  background: rgba(255, 253, 248, 0.95);
  border-top: 1px solid var(--line);
}

.ask-bar input { flex: 1; padding: 0.5rem 0.75rem; border: 1px solid var(--line); }
.ask-bar button:disabled { opacity: 0.6; cursor: wait; }
```

`.ask-bar` 在 `#tab-ask` 里面，页签未激活时整个 section `display: none`，输入条不会出现在别的页签。

- [ ] **Step 4: 冒烟（假向量 + 模型桩，用拷贝的 run，不碰真实数据）**

假向量是 64 维，真实向量 1024 维，混在同一库里矩阵会维度不一致；所以拷一个小 run 到 `/tmp` 并清空它的文本向量。

```bash
rm -rf /tmp/mgx_ask_smoke && mkdir -p /tmp/mgx_ask_smoke/runs
cp -R data/runs/d034fa41-ad3f-40b1-9330-fd998bc27fc8 /tmp/mgx_ask_smoke/runs/
sqlite3 /tmp/mgx_ask_smoke/runs/d034fa41-ad3f-40b1-9330-fd998bc27fc8/graph.db "DELETE FROM context_text_embeddings"
cat > /tmp/mgx_ask_smoke/serve.py <<'EOF'
import sys
from pathlib import Path
sys.path.insert(0, "/Users/polan/memory_graph_experiment")
import mgx.ask.answer as answer
import mgx.ask.plan as plan
from mgx.api.app import create_app

plan.QwenEngine = lambda **kw: None
plan.invoke_json_with_backoff = lambda engine, prompt: {
    "main_query": "在东京观景台看夜景", "paraphrases": ["东京高楼夜景"],
    "fields": {"event": "观光", "location": "东京", "environment": "观景台"},
}
answer.default_generate = lambda prompt, images: f"桩回答：收到 {len(images)} 张图。[P1][K1]"
create_app(data_root=Path("/tmp/mgx_ask_smoke")).run(port=5051)
EOF
MGX_SKIP_EMBEDDING=1 conda run -n remiassist python /tmp/mgx_ask_smoke/serve.py
```

（后台运行。）另开一个 shell：

```bash
curl -s -X POST http://127.0.0.1:5051/api/runs/d034fa41-ad3f-40b1-9330-fd998bc27fc8/ask \
  -H 'Content-Type: application/json' -d '{"question":"我在东京看过夜景吗"}' | python -m json.tool | head -60
```

Expected: 两个 panel，`method` 依次 `graph`、`baseline`，`error` 都是 `null`，`answer` 以「桩回答」开头，照片 `url` 存在；`/tmp/mgx_ask_smoke/runs/d034fa41-ad3f-40b1-9330-fd998bc27fc8/ask_log.jsonl` 多一行。

浏览器打开 `http://127.0.0.1:5051/`，run 下拉选 `d034fa41…`，进 Ask 页签，输入问题发送。确认：输入条固定在底部；左栏标题 Memory graph、右栏 OmniQuery baseline；两栏各有回答、缩略图能显示（扩展照片为虚线框）、知识可展开；「查询拆解」可展开看到 plan。截图存在 `/tmp/mgx_ask_smoke/ask.png` 并在汇报里贴出。完成后停掉 5051 服务。

- [ ] **Step 5: 全量单测**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q`
Expected: 全部 PASS

- [ ] **Step 6: Commit**

```bash
git add web/index.html web/app.js web/style.css
git commit -m "feat(ask): side-by-side Ask tab"
```

---

### Task 10: 真实模型端到端与文档

**Files:**
- Create: `outputs/ask_e2e_report.md`
- Modify: `.claude/wikis/local-memory_graph_experiment/systems/evaluation-dialogue.md`

**Interfaces:**
- Consumes: 全部前序任务；`.env` 里的 `DASHSCOPE_API_KEY`

E2E run：`5ae021a8-b9eb-4eee-b7b0-0b04d66501ff`（1068 张，JPEG 在 run 的 `cache/jpeg/`，不需要外接盘）。

- [ ] **Step 1: 备份将被写入的两个库**

```bash
R=data/runs/5ae021a8-b9eb-4eee-b7b0-0b04d66501ff
cp $R/graph.db $R/graph.db.bak-ask && cp $R/baseline.db $R/baseline.db.bak-ask
```

- [ ] **Step 2: 预建检索向量（真实 DashScope 向量）**

不要设 `MGX_SKIP_EMBEDDING`。

```bash
conda run -n remiassist python scripts/build_ask_index.py --run-id 5ae021a8-b9eb-4eee-b7b0-0b04d66501ff
```

Expected: 打印 `graph_units=… graph_unit_embeddings=… graph_knowledge=… baseline_fields=… baseline_knowledge=…`；`graph_knowledge` 应等于该库 `pattern` + `baseline` 中标题或摘要非空的条数（2026-10-16 查过是 75 + 1201），`baseline_knowledge` 对应 2508 条 omniquery。再跑一次，所有计数为 0。

- [ ] **Step 3: 用真实 `qwen3.8-max` 问 4 个问题**

```bash
cat > /tmp/ask_e2e.py <<'EOF'
import json
import sys
sys.path.insert(0, "/Users/polan/memory_graph_experiment")
from mgx.ask.service import ask

RUN = "5ae021a8-b9eb-4eee-b7b0-0b04d66501ff"
QUESTIONS = [
    "我在东京去过哪些地方？",
    "2025年5月我都做了些什么？",
    "我拍过哪些和咖啡有关的照片？",
    "我和朋友聚餐的照片有哪些？",
]
for q in QUESTIONS:
    out = ask(RUN, q)
    print("==", q, "plan_fallback=", out["plan"]["plan_fallback"])
    for p in out["panels"]:
        expanded = [x["photo_id"] for x in p["photos"] if x["expanded"]]
        print(f"  [{p['slot']}] {p['method']} photos={[x['photo_id'] for x in p['photos']]} expanded={expanded} "
              f"knowledge={len(p['knowledge'])} timings={p['timings']} error={p['error']}")
        print("   ", p["answer"][:200].replace("\n", " "))
EOF
conda run -n remiassist python /tmp/ask_e2e.py
```

Expected: 每个问题两栏 `error=None`、`answer` 非空且带 `[P…]` 引用；`plan_fallback=False`；地点题的图谱栏 `domain_hits` 有 `location`。图谱栏没有扩展照片时，到日志里看 `domain_hits`，确认是因为种子照片没有达到阈值的边，而不是代码出错，并在报告里写明。

失败处理：任一栏 `error` 非空时，先按 superpowers:systematic-debugging 查根因再改代码；不要为了让端到端通过而放宽阈值。

- [ ] **Step 4: 页面验收**

```bash
conda run -n remiassist python scripts/run_server.py --port 5050
```

（后台运行。）浏览器打开 `http://127.0.0.1:5050/`，选 run `5ae021a8…`，Ask 页签问「我在东京去过哪些地方？」。确认两栏回答、缩略图、扩展角标、知识列表都正常；截图存 `outputs/ask_e2e.png`（不提交，只在汇报里贴）。完成后停服务。

- [ ] **Step 5: 写报告**

```bash
cat > /tmp/ask_report.py <<'EOF'
import json
from pathlib import Path

RUN = "5ae021a8-b9eb-4eee-b7b0-0b04d66501ff"
lines = Path(f"/Users/polan/memory_graph_experiment/data/runs/{RUN}/ask_log.jsonl").read_text(encoding="utf-8").splitlines()
records = [json.loads(l) for l in lines[-5:]]
out = [f"# Ask 端到端验收\n\nrun `{RUN}`，模型 qwen3.8-max，向量 text-embedding-v4。每题左栏 memory graph、右栏 OmniQuery baseline。\n"]
for r in records:
    out.append(f"## {r['question']}\n")
    out.append(f"- 拆解：`{json.dumps({k: r['plan'][k] for k in ('main_query', 'fields', 'time_range')}, ensure_ascii=False)}`")
    for method, p in r["panels"].items():
        expanded = [x["photo_id"] for x in p["photos"] if x["expanded"]]
        out.append(f"- **{method}**：照片 {[x['photo_id'] for x in p['photos']]}，扩展 {expanded}，知识 {len(p['knowledge_ids'])} 条，"
                   f"引用照片 {p['cited_photo_ids']}，域命中 {p['domain_hits']}，耗时 {p['timings']}，错误 {p['error']}")
        out.append(f"  > {p['answer'][:300].replace(chr(10), ' ')}")
    out.append("")
Path("/Users/polan/memory_graph_experiment/outputs/ask_e2e_report.md").write_text("\n".join(out), encoding="utf-8")
EOF
conda run -n remiassist python /tmp/ask_report.py
```

日志最后 5 行是 Step 3 的 4 题加 Step 4 的 1 题。打开 `outputs/ask_e2e_report.md` 检查内容，在末尾手写一段「观察」：两栏照片重合度、图谱扩展是否带来新照片、哪些题答得明显不同。

- [ ] **Step 6: 更新 wiki**

`.claude/wikis/local-memory_graph_experiment/systems/evaluation-dialogue.md`：

- 第一行「尚未实现。」改为「问答流程已实现（`mgx/ask/`，规格 `docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md`）；打分、单盲和检索指标尚未实现。」
- 「已经有的」表格 `检索` 行改为：图谱 `mgx/ask/graph_retrieve.py`（字段域 + 交叉选片 + 边扩展 + pattern/图谱滑窗知识），baseline `mgx/ask/baseline_retrieve.py`（photo_info 字段域 + 交叉选片 + omniquery 知识）
- 表格后加一段：Web Ask 页签左右两栏，`POST /api/runs/<run_id>/ask`，每次提问追加 `data/runs/<run_id>/ask_log.jsonl`，左右分配由 `mgx/ask/log.py` 的 `assign_slots` 决定（现固定左图谱右 baseline）；检索向量在 `graph.db` 的 `context_text_units`（新增 `environment`、`ocr`）与 `knowledge_embeddings`、`baseline.db` 的 `photo_field_embeddings` 与 `knowledge_embeddings`，大 run 先跑 `scripts/build_ask_index.py`
- 「还要做的」删掉第 1、2 条（已完成），保留 3、4

- [ ] **Step 7: Commit**

```bash
git add outputs/ask_e2e_report.md .claude/wikis/local-memory_graph_experiment/systems/evaluation-dialogue.md
git commit -m "docs(ask): end-to-end report and wiki update"
```

端到端确认无误后，可以删掉 `$R/graph.db.bak-ask`、`$R/baseline.db.bak-ask`；它们在 `data/runs/` 下，不会被提交。
