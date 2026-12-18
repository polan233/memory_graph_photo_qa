# Photo Embedding Deduplication Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 后续新建 run 在入库时按视觉 embedding 余弦相似度 ≥0.9 去重，只有各近重复组的代表图进入 Memory Graph 与 OmniQuery baseline 的后续 pipeline。

**Architecture:** 沿用 `ingest_run` 已有的并发 JPEG、EXIF、embedding 计算，以独立纯函数按 manifest 顺序贪心去重。随后同时过滤 `run.db` 与 manifest，并写 `dedup.json`；源图片和已有 run 不变。

**Tech Stack:** Python 3.12、NumPy、SQLite、pytest。

**Spec:** `docs/superpowers/specs/2026-12-18-photo-embedding-dedup-design.md`

## Global Constraints

- 阈值固定为 `>= 0.9`；按 manifest 原顺序保留首张，只与已保留照片比较。
- 没有 embedding 的照片保留；不删除源文件；已有 run 不重写。
- 不增加第二次 embedding 模型调用。
- 收尾提交仅包含本任务文件与 hunk，不带入其他 agent 的改动。
- 使用 conda `remiassist`，离线测试设置 `MGX_SKIP_EMBEDDING=1`。

## Review Focus

- 恰好等于 0.9 的照片必须删除，低于 0.9 的照片必须保留。
- A/B 相似、B/C 相似但 A/C 不相似时，B 删除后 C 必须与保留的 A 比较，不能因 B 被误删。
- 无向量或向量生成失败时不能误删整批照片。
- baseline 同时读取 manifest 与 `run.db`，两边 id 集合必须一致。
- 重复入库已过滤 run 时不得重复添加或破坏审计记录。

---

### Task 1: 纯贪心去重函数

**Files:**
- Create: `mgx/photo_io/dedup.py`
- Test: `tests/test_photo_dedup.py`

**Interfaces:**
- Produces: `PHOTO_DEDUP_THRESHOLD = 0.9`
- Produces: `deduplicate_embeddings(items: list[tuple[int, list[float] | None]], *, threshold: float = PHOTO_DEDUP_THRESHOLD) -> tuple[list[int], list[dict]]`
- 返回保留 id 列表和重复项；重复项字段为 `photo_id`、`kept_photo_id`、`similarity`。

- [ ] **Step 1: 写失败测试**

覆盖：0.9 恰好删除、0.899 保留、只与已保留照片比较、无向量保留、重复项记录首图和相似度、输入为空。

- [ ] **Step 2: 验证测试因函数不存在而失败**

Run: `conda run -n remiassist pytest tests/test_photo_dedup.py -q`
Expected: FAIL，导入 `mgx.photo_io.dedup` 失败。

- [ ] **Step 3: 实现纯函数**

逐个输入向量归一化；与当前保留向量矩阵做点积，取最大相似度及其保留 id。达到阈值则记录重复，否则加入保留集合。无向量直接保留。

- [ ] **Step 4: 验证测试通过**

Run: `conda run -n remiassist pytest tests/test_photo_dedup.py -q`
Expected: 全部通过。

### Task 2: 入库过滤、manifest 与审计

**Files:**
- Modify: `mgx/photo_io/ingest.py`
- Modify: `mgx/photo_io/manifest.py`
- Modify: `scripts/ingest_photos.py`
- Modify: `tests/test_ingest_smoke.py`
- Modify: `tests/test_omniquery_runner.py`

**Interfaces:**
- Consumes: `deduplicate_embeddings(...)`。
- Produces: `ingest_run(...) -> {"photo_count": int, "duplicate_count": int, "run_db": str}`。
- Produces: manifest 的 `deduplication` 字段与 run 目录下 `dedup.json`。

- [ ] **Step 1: 写入库失败测试**

fake 三张图的 embedding，令 P2 与 P1 相似度 ≥0.9、P3 独立。断言：`run.db` 与 manifest 只含 P1/P3，保留原 id；`duplicate_count == 1`；`dedup.json` 记录 P2→P1、路径、阈值和模型；源文件仍存在。另测全部无向量时原行为不变。

同一测试再执行一次过滤后的入库，断言第二次 `duplicate_count == 0`、数据库不重复，且原 `deduplication` 摘要和 `dedup.json` 不被破坏。

新增 baseline 集成测试：执行上述入库后运行 `run_omniquery_baseline(info_only=True)`，断言 baseline 只含保留 id，manifest fallback 路径没有缺失 id。

- [ ] **Step 2: 验证新测试失败**

Run: `conda run -n remiassist pytest tests/test_ingest_smoke.py tests/test_omniquery_runner.py -q`
Expected: 新测试 FAIL，`duplicate_count` 不存在且 P2 仍在数据库。

- [ ] **Step 3: 接入去重并写审计**

复用现有 `prepared` 结果，不增加模型调用。只 upsert 保留照片；manifest 只保留对应 entries，`photo_count` 更新为保留数，写入 `deduplication` 摘要。新增 manifest 临时文件替换写入函数，避免截断。`dedup.json` 保存完整重复项及 `tongyi-embedding-vision-flash` 模型名。

- [ ] **Step 4: 更新 CLI 输出并验证**

`duplicate_count > 0` 时追加输出。运行 `conda run -n remiassist pytest tests/test_ingest_smoke.py tests/test_photo_dedup.py tests/test_omniquery_runner.py -q`，全部通过。

### Task 3: 下游一致性、文档与全量验证

**Files:**
- Modify: `AGENTS.md`
- Modify: `.claude/wikis/local-memory_graph_experiment/systems/photo-ingest.md`
- Modify: `.claude/wikis/local-memory_graph_experiment/traces/ingest-to-graph.md`

**Interfaces:**
- Consumes: 过滤后的 manifest 与 `run.db`。
- Produces: 两条 pipeline 共用首图的可验证行为与文档。

- [ ] **Step 1: 更新文档**

说明 ≥0.9、只有首图进入后续阶段、无向量保留、源图不删、`dedup.json` 与 manifest 审计字段、已有 run 不自动迁移。

- [ ] **Step 2: 全量回归**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q`
Expected: 全部通过，无新增失败。

- [ ] **Step 3: 用既有向量只读验收实现**

读取 yrdtest 的 1796 个向量，以 `deduplicate_embeddings(..., threshold=0.9)` 复算，核对输出与同一贪心参考实现一致，并报告保留/重复数量；不写该 run。

- [ ] **Step 4: 最终检查**

`git status --short` 只出现本任务文件和已有他人改动；测试生成的临时文件不留在仓库。既有 pilot run 的数据库和 manifest 未修改。
