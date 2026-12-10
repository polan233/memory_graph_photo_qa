# 挖掘优化实施计划（基于 2026-12-10 mydtest 审计）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复审计发现的 7 条 error 与口径混用，补齐挖掘可观测性，并把 pattern 产出从 52 条提升到 80+ 条。

**Architecture:** 三批次：A 修正确性（prompt + `cross_analyze` 加 `unique_photos`）→ B 可观测性（`raw_findings` 与 `mining.json` 落盘）→ C 增产（阈值/产出条件/consolidation 两个 bug）。改完备份 `graph.db` 重跑 mining 并用审计 workflow 复审。

**Tech Stack:** Python 3.12（conda `remiassist`）、SQLite（graph.db）、claude-agent-sdk prompts、pytest（离线加 `MGX_SKIP_EMBEDDING=1`）。

## Global Constraints

- 只改本计划列出的文件；匹配现有 `mgx.*` 布局；不加空 try/except。
- 测试命令：`conda run -n remiassist pytest tests/ -q`，离线测试前缀 `MGX_SKIP_EMBEDDING=1`。
- 所有文件写报告用「临时文件 + replace」（沿用 `progress.json` 约定）。
- 重跑 mining 前必须备份 `data/runs/9d3c14b7-0fc7-4a81-a559-9265d1df2a45/graph.db`。
- 每个 Task 结束单独 commit，commit message 用中文简述。

---

### Task 1: A1 — `cross_analyze` 返回 `unique_photos`

**Files:**
- Modify: `mgx/mining/agents/StablePatternMiningAgent/tools.py:428-444`
- Test: `tests/test_stable_tools_tags.py`（用该文件已有的 `tagged_graph` fixture；**注意**：`test_cross_analyze_new_sources` 里两行断言是字典全等 `top[0] == {...}`，新增字段后必须同步更新为含 `"unique_photos": 2`）

**Interfaces:**
- Produces: `_cross_analyze(conn, args)` 返回的 `table`/`top_pairs` 每行新增 `unique_photos: int`（该 pair 对应的去重照片数）。consumers 是 stable/contextual synthesis 两个 agent 的 prompt 说明（Task 2 引用）。

- [ ] **Step 1: 写失败测试 + 更新既有断言**

在 `tests/test_stable_tools_tags.py` 追加：

```python
def test_cross_analyze_unique_photos(tagged_graph):
    res = _cross_analyze(tagged_graph, {"dim_a": "person", "dim_b": "location_ai_type"})
    top = res["top_pairs"][0]
    assert top["unique_photos"] >= 1
    assert top["count"] >= top["unique_photos"]
```

并把 `test_cross_analyze_new_sources` 中两行全等断言改为：

```python
    assert top[0] == {"dim_a_val": "人物#1", "dim_b_val": "火锅店", "count": 2, "unique_photos": 2}
    ...
    assert top[0] == {"dim_a_val": "夏季", "dim_b_val": "聚餐", "count": 2, "unique_photos": 2}
```

- [ ] **Step 2: 跑测试确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_stable_tools_tags.py -q`
Expected: FAIL（`KeyError: 'unique_photos'` 或全等断言不匹配）

- [ ] **Step 3: 实现**

`mgx/mining/agents/StablePatternMiningAgent/tools.py` 的 `_cross_analyze` 中：

```python
    pair_counts: Counter = Counter()
    pair_photos: dict[tuple, set] = {}
    for pid in set(map_a) & set(map_b):
        for va in map_a[pid]:
            for vb in map_b[pid]:
                pair_counts[(va, vb)] += 1
                pair_photos.setdefault((va, vb), set()).add(pid)

    table = [
        {"dim_a_val": va, "dim_b_val": vb, "count": c, "unique_photos": len(pair_photos[(va, vb)])}
        for (va, vb), c in pair_counts.most_common(200)
    ]
    top_pairs = [
        {"dim_a_val": va, "dim_b_val": vb, "count": c, "unique_photos": len(pair_photos[(va, vb)])}
        for (va, vb), c in pair_counts.most_common(20)
    ]
```

- [ ] **Step 4: 跑测试确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_stable_tools_tags.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add mgx/mining/agents/StablePatternMiningAgent/tools.py tests/test_stable_tools_tags.py
git commit -m "feat: cross_analyze 返回 unique_photos 区分对计数与照片数"
```

---

### Task 2: A2+A3+A4 — 三处 prompt 口径与纪律修订

**Files:**
- Modify: `mgx/mining/agents/StablePatternMiningAgent/prompts.py`（约束段）
- Modify: `mgx/mining/agents/ContextualPatternMiningAgent/prompts.py`（约束规则段）
- Modify: `mgx/mining/agents/EvolvingPatternMiningAgent/sweep_runner.py:54-68`（`batch_focus`）
- Modify: `mgx/mining/agents/ContextualPatternMiningAgent/per_seed_agent.py:60-74`（输出要求段）

**Interfaces:**
- Consumes: Task 1 的 `unique_photos` 字段名（写进 prompt 文案）。

- [ ] **Step 1: stable prompt 加口径段**

`STABLE_PATTERN_MINING_SYSTEM_PROMPT` 的 `## 约束` 内追加：

```
- **计数口径**：cross_analyze 返回的 count 是（照片×标签）对计数（一张有多个相关标签的照片会被计多次），不等于照片数；照片数以同行的 unique_photos 为准。scan_activity_clusters 的 count 是标签出现次数（记录条数），同样不等于照片数。summary 写「N 张照片」只能引用 unique_photos；写「N 条记录」才能用聚类 count，且比例必须分子分母同口径。
```

- [ ] **Step 2: contextual synthesis prompt 加同款口径段**

`CONTEXTUAL_SYNTHESIS_SYSTEM_PROMPT` 的 `### 输出内容规范` 内追加：

```
- **计数口径**：cross_analyze 的 count 是（照片×标签）对计数，不等于照片数。summary 与 observed_ratio 中「N 张照片」只能引用 unique_photos 或 seed 的 photo_count；把对计数当照片数属于事实错误。
```

- [ ] **Step 3: evolving `batch_focus` 加自查纪律**

`mgx/mining/agents/EvolvingPatternMiningAgent/sweep_runner.py` 的 `batch_focus` 返回文本中，`After all {pair_count} pairs explored` 之前插入一行：

```
Before each output, self-check: every percentage in summary must come from THIS window pair's compare_segments results (never reuse numbers from other windows); any "合计" figure must equal the sum of the listed items, otherwise drop the 合计.
```

- [ ] **Step 4: per-seed prompt 加采样披露**

`mgx/mining/agents/ContextualPatternMiningAgent/per_seed_agent.py` 的 `_PER_SEED_PROMPT` 输出要求段追加：

```
- 若种子覆盖照片数大于你实际看到的证据照片数（最多 12 张），`strength` 必须标注「采样12张」，如「83.3%（10/12，采样12张）」；种子 ≤12 张时按全量正常书写。
```

- [ ] **Step 5: 验证**

Run: `conda run -n remiassist python -c "from mgx.mining.agents.StablePatternMiningAgent.prompts import STABLE_PATTERN_MINING_SYSTEM_PROMPT; from mgx.mining.agents.ContextualPatternMiningAgent.prompts import CONTEXTUAL_SYNTHESIS_SYSTEM_PROMPT; from mgx.mining.agents.ContextualPatternMiningAgent.per_seed_agent import _PER_SEED_PROMPT; print('unique_photos' in STABLE_PATTERN_MINING_SYSTEM_PROMPT, 'unique_photos' in CONTEXTUAL_SYNTHESIS_SYSTEM_PROMPT, '采样12张' in _PER_SEED_PROMPT)"`
Expected: `True True True`；另 `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q` 全绿。

- [ ] **Step 6: Commit**

```bash
git add mgx/mining/agents/StablePatternMiningAgent/prompts.py mgx/mining/agents/ContextualPatternMiningAgent/prompts.py mgx/mining/agents/ContextualPatternMiningAgent/per_seed_agent.py mgx/mining/agents/EvolvingPatternMiningAgent/sweep_runner.py
git commit -m "fix: 三个 agent prompt 增加计数口径与数字自查纪律"
```

---

### Task 3: B1+B2 — `raw_findings` 与 `mining.json` 落盘

**Files:**
- Modify: `mgx/mining/triple.py`（加 `_write_report_json` helper、落盘 raw_findings、`_collect_patterns` 签名见 Task 6）
- Modify: `mgx/mining/orchestrator.py`（`run_mining` 末尾写 `mining.json`）
- Test: `tests/test_mining_orchestration_unit.py`（追加落盘测试）

**Interfaces:**
- Produces: `_write_report_json(graph_db_path: str, name: str, data) -> None`（Task 6 复用）；`data/runs/<run_id>/reports/contextual_raw_findings.json` 与 `reports/mining.json`。

- [ ] **Step 1: 写失败测试**

```python
def test_write_report_json(tmp_path):
    from mgx.mining.triple import _write_report_json
    db = tmp_path / "graph.db"
    db.touch()
    _write_report_json(str(db), "x.json", {"a": 1})
    assert json.loads((tmp_path / "reports" / "x.json").read_text()) == {"a": 1}
```

- [ ] **Step 2: 跑测试确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_orchestration_unit.py -q`
Expected: FAIL（`ImportError: cannot import name '_write_report_json'`）

- [ ] **Step 3: 实现**

`mgx/mining/triple.py` 顶部加 `import json`、`from pathlib import Path`，并添加：

```python
def _write_report_json(graph_db_path: str, name: str, data) -> None:
    reports = Path(graph_db_path).parent / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    tmp = reports / f".{name}.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(reports / name)
```

`run_triple_pattern_mining` 中 `raw_findings = ...` 一行之后插入：

```python
        _write_report_json(graph_db_path, "contextual_raw_findings.json", {
            "seeds_with_findings": len(raw_findings),
            "total_findings": sum(len(r.get("findings", [])) for r in raw_findings),
            "findings": raw_findings,
        })
```

`mgx/mining/orchestrator.py` 的 `run_mining` 在 `result = {...}` 构建之后、`return result` 之前写（`result` 内全是 dict/int/str，可 JSON 序列化）：

```python
    from mgx.mining.triple import _write_report_json
    _write_report_json(str(graph_path), "mining.json", result)
```

- [ ] **Step 4: 跑测试确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_orchestration_unit.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add mgx/mining/triple.py mgx/mining/orchestrator.py tests/test_mining_orchestration_unit.py
git commit -m "feat: raw_findings 与 mining.json 落盘 reports/"
```

---

### Task 4: C1+C2+C3 — 参数调整（阈值/页大小/turns）

**Files:**
- Modify: `mgx/mining/consolidation/__init__.py:22`（`text_threshold: float = 0.85` → `0.80`）
- Modify: `mgx/mining/agents/ContextualPatternMiningAgent/per_seed_agent.py:248`（`max_seed_coverage_ratio=0.9` → `0.5`）
- Modify: `mgx/mining/agents/ContextualPatternMiningAgent/tools.py:71`（`_RAW_PAGE_SIZE = 8` → `16`）
- Modify: `mgx/mining/agents/ContextualPatternMiningAgent/synthesis_agent.py:61`（`max_turns=120` → `200`）

- [ ] **Step 1: 改四处参数**（均为单行修改，数值如上）

- [ ] **Step 2: 跑相关测试确认无回归**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_consolidation.py tests/test_mining_seeds.py -q`
Expected: PASS（若有测试硬编码 0.85/0.9 期望值，按新值修正测试）

- [ ] **Step 3: Commit**

```bash
git add mgx/mining/consolidation/__init__.py mgx/mining/agents/ContextualPatternMiningAgent/per_seed_agent.py mgx/mining/agents/ContextualPatternMiningAgent/tools.py mgx/mining/agents/ContextualPatternMiningAgent/synthesis_agent.py
git commit -m "chore: 标签合并 0.80、种子覆盖率 0.5、synthesis 分页 16 与 200 turns"
```

---

### Task 5: C4 — evolving 产出条件放宽

**Files:**
- Modify: `mgx/mining/agents/EvolvingPatternMiningAgent/sweep_runner.py:54-68`（`batch_focus`）

- [ ] **Step 1: 修改 `batch_focus` 文本**

把：

```
For each pair: call compare_segments(A, B, "location_alias") + compare_segments(A, B, "ai_event").
If >=2 dimensions show >50% change -> output_evolving_pattern.
```

改为：

```
For each pair: call compare_segments(A, B, "location_alias") + compare_segments(A, B, "ai_event") + compare_segments(A, B, "fuzzy_time").
If any single dimension shows >50% change, or >=2 dimensions each show >30% change -> output_evolving_pattern.
```

- [ ] **Step 2: 验证**

Run: `conda run -n remiassist python -c "from mgx.mining.agents.EvolvingPatternMiningAgent.sweep_runner import batch_focus; t = batch_focus('x', 'y', 1); assert 'fuzzy_time' in t and '>30%' in t"`
Expected: 无异常

- [ ] **Step 3: Commit**

```bash
git add mgx/mining/agents/EvolvingPatternMiningAgent/sweep_runner.py
git commit -m "feat: evolving 产出条件放宽并加查 fuzzy_time"
```

---

### Task 6: C5 — consolidation 两个 bug 修复（60 秒窗口 + 同批去重）

**Files:**
- Modify: `mgx/mining/triple.py:18-34`（`_collect_patterns` 加 `since` 参数）、`run_triple_pattern_mining`（记录起始时间传入）
- Modify: `mgx/mining/agents/PatternConsolidationAgent/agent.py:50-120`（`merge_patterns` 加同批去重）
- Test: `tests/test_mining_orchestration_unit.py`（追加两个测试）

**Interfaces:**
- Consumes: Task 3 的 `_write_report_json`（无冲突）。
- Produces: `_collect_patterns(graph_conn, *, since: str)`；`merge_patterns(...)` 返回 stats 新增 `"deduped": int`。

- [ ] **Step 1: 写失败测试**（用该文件已有的 `tmp_graph` fixture；`tmp_graph` 返回建好的 graph.db 路径，用 `connect_graph_db` 打开）

```python
def test_collect_patterns_since(tmp_graph):
    # 直插两条 pattern：一条 created_at='2000-01-01T00:00:00+00:00'，一条为当前 ISO 时间
    from datetime import datetime, timezone
    from mgx.graph.schema import connect_graph_db
    from mgx.mining.triple import _collect_patterns
    conn = connect_graph_db(tmp_graph)
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, created_at) VALUES ('old1', 'pattern', 't', 's', '{}', '2000-01-01T00:00:00+00:00')")
    conn.execute("INSERT INTO akb_knowledge (id, knowledge_type, title, summary, knowledge_json, created_at) VALUES ('new1', 'pattern', 't', 's', '{}', ?)", (now,))
    conn.commit()
    out = _collect_patterns(conn, since=now)
    assert len(out) == 1
    conn.close()

def test_merge_patterns_dedupes_same_batch(tmp_graph):
    # 两条 title 完全相同的同 source 新 pattern → 只留高 confidence 那条
    from mgx.graph.schema import connect_graph_db
    from mgx.mining.agents.PatternConsolidationAgent.agent import merge_patterns
    new = [
        {"title": "傍晚拍日落", "summary": "a", "confidence": 0.9, "knowledge_json": {"source": "contextual"}},
        {"title": "傍晚拍日落", "summary": "b", "confidence": 0.6, "knowledge_json": {"source": "contextual"}},
    ]
    with connect_graph_db(tmp_graph) as conn:
        stats = merge_patterns(conn, new)
    assert stats["deduped"] == 1 and stats["new"] == 1

def test_merge_patterns_person_guard(tmp_graph):
    # 人物不同即便相似也不合并：用注入式 sim 验证守护逻辑
    from mgx.mining.agents.PatternConsolidationAgent.agent import _dedupe_new_patterns
    new = [
        {"title": "与人物#3泡温泉", "summary": "x", "confidence": 0.9, "knowledge_json": {"source": "contextual"}},
        {"title": "与人物#5泡温泉", "summary": "y", "confidence": 0.6, "knowledge_json": {"source": "contextual"}},
    ]
    kept, dropped = _dedupe_new_patterns(new, sim_fn=lambda a, b: 0.99)
    assert dropped == set() and len(kept) == 2
```

- [ ] **Step 2: 跑测试确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_orchestration_unit.py -q`
Expected: FAIL

- [ ] **Step 3: 实现**

`mgx/mining/triple.py`：

```python
from datetime import datetime, timezone

def _collect_patterns(graph_conn, *, since: str) -> list[dict[str, Any]]:
    """读取本轮 agent 写入的 patterns（created_at 不早于 since，ISO 格式字符串比较）。"""
    rows = graph_conn.execute(
        "SELECT title, summary, knowledge_json, confidence FROM akb_knowledge "
        "WHERE knowledge_type='pattern' AND created_at >= ?",
        (since,),
    ).fetchall()
    # 后续处理不变
```

`run_triple_pattern_mining` 第一行加 `mining_started = datetime.now(timezone.utc).isoformat()`，调用处改 `_collect_patterns(graph_conn, since=mining_started)`。

`mgx/mining/agents/PatternConsolidationAgent/agent.py` 加：

```python
import re

def _person_ids(text: str) -> set:
    return set(re.findall(r"人物#\d+", text or ""))

def _dedupe_new_patterns(new_patterns, *, threshold: float = 0.88, sim_fn=None):
    """同批新 pattern 内去重：同 source + 标题 embedding 相似 ≥ threshold 时保留 confidence 高者。
    双方提及的人物集合不同（人物#N 不一致）时永不合并。sim_fn 可注入（测试用），默认标题向量余弦。"""
    from mgx.graph.common import embed_texts
    embs = embed_texts([p["title"] for p in new_patterns]) if sim_fn is None else None
    def sim(i, j):
        return sim_fn(i, j) if sim_fn else _cosine_similarity(embs[i], embs[j])
    order = sorted(range(len(new_patterns)),
                   key=lambda i: -(float(new_patterns[i].get("confidence") or 0.5)))
    kept, dropped = [], set()
    for i in order:
        if i in dropped:
            continue
        ki = new_patterns[i].get("knowledge_json", {}) or {}
        persons_i = _person_ids(new_patterns[i].get("title", "") + " " + new_patterns[i].get("summary", ""))
        for j in order:
            if j == i or j in dropped:
                continue
            kj = new_patterns[j].get("knowledge_json", {}) or {}
            if kj.get("source", "") != ki.get("source", ""):
                continue
            persons_j = _person_ids(new_patterns[j].get("title", "") + " " + new_patterns[j].get("summary", ""))
            if persons_i and persons_j and persons_i != persons_j:
                continue
            if sim(i, j) >= threshold:
                dropped.add(j)
        kept.append(i)
    return kept, dropped
```

`merge_patterns` 在算完 `new_embs` 之后、新旧比对之前插入去重：

```python
    kept_idx, dropped = _dedupe_new_patterns(new_patterns)
    ...
    # 新旧比对循环与插入循环都改为只遍历 kept_idx 中的 i
    # 返回值加 "deduped": len(dropped)
```

（注意 `_dedupe_new_patterns` 内部会再 embed 一次标题；若 `merge_patterns` 已有 `new_embs`，实现时把 `sim_fn` 默认接到已有 `new_embs` 上避免重复调用。）

- [ ] **Step 4: 跑测试确认通过**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_mining_orchestration_unit.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add mgx/mining/triple.py mgx/mining/agents/PatternConsolidationAgent/agent.py tests/test_mining_orchestration_unit.py
git commit -m "fix: consolidation 收集窗口改按起始时间 + 同批 pattern 去重"
```

---

### Task 7: 全量测试 + 备份重跑 mining + 复审

**Files:**
- 备份: `data/runs/9d3c14b7-0fc7-4a81-a559-9265d1df2a45/graph.db.bak-audit20261210`
- 产出: `data/runs/9d3c14b7-0fc7-4a81-a559-9265d1df2a45/reports/audit_report_v2.md`

- [ ] **Step 1: 全量测试**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q`
Expected: 全绿

- [ ] **Step 2: 备份 graph.db**

```bash
cp data/runs/9d3c14b7-0fc7-4a81-a559-9265d1df2a45/graph.db \
   data/runs/9d3c14b7-0fc7-4a81-a559-9265d1df2a45/graph.db.bak-audit20261210
```

- [ ] **Step 3: 重跑 mining**（tagging 缓存命中不重复打标签；consolidation→triple→baseline 全量重跑，含 ~700 次 VL 调用，预计 1-2 小时，挂后台并轮询 progress）

Run: 查 `scripts/` 下 mining 入口（如 `run_mining.py`）后执行 `conda run -n remiassist python scripts/<mining 入口> --run-id 9d3c14b7-0fc7-4a81-a559-9265d1df2a45`
Expected: `reports/mining.json` 与 `reports/contextual_raw_findings.json` 生成；`akb_knowledge` 中 pattern 行数变化

- [ ] **Step 4: 用审计 workflow 复审**

按 `docs/superpowers/specs/2026-12-10-mining-audit-workflow-design.md` 的 P0-P5 复审新版 pattern，产出 `reports/audit_report_v2.md`，对比维度：error/warning 是否消除、pattern 总数、4.1 缺口主题是否被覆盖、重复组是否被合并。

- [ ] **Step 5: Commit 代码与报告**

```bash
git add -A mgx/ tests/
git commit -m "chore: 挖掘优化全量收口"
```

（`reports/*.md`、`*.db*` 不提交，遵守仓库数据约定。）
