# Participant Minimal Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 参与者点击「结束实验」后自动生成最小数据导出 ZIP，保存到 `data/study_exports/participants/<participant_id>/participant_export.zip` 并返回下载地址。

**Architecture:** 新建独立导出构建器，从原始 session、run manifest 和两个只读数据库生成文件，再在内存中写 ZIP。参与者 finish API 在追加 `session_ended` 后调用构建器；管理员 end 行为不变。离线回放沿用现有 `qa_replay.render_replay_html`，不新增依赖。

**Tech Stack:** Python 3.12、Flask、SQLite（URI read-only）、zipfile、pytest。

**Spec:** `research/PARTICIPANT_DATA_ARCHIVE.md`

## Global Constraints

- 最小集仅含原始日志、评分、照片时段/滑窗、未编码知识、run/分析环境、两种回放和校验信息。
- 禁止写入题型标签、开放编码本、抽象层级、分析报告、知识评分、完整数据库、向量矩阵或原图。
- 同一参与者可有多个 run；所有派生文件必须带 `run_id`。
- 参与者结束触发导出，管理员结束不触发；重复结束仍返回原有 409。
- 所有数据库连接只读，ZIP 先写临时文件再原子替换。

## Review Focus

- 多 run 参与者的时段与知识记录不得串库。
- 无 EXIF 照片必须保留，时段字段留空，不得被过滤。
- 回放包含 practice；参与者版不得泄露方法名。
- ZIP 不得包含 coding/analysis 产物或数据库文件。
- finish 返回的下载 URL 必须能取到同一个 ZIP。

---

### Task 1: Minimal export builder

**Files:**
- Create: `mgx/study/participant_export.py`
- Create: `tests/test_participant_export.py`

**Interfaces:**
- Consumes: `qa_replay.load_states`、`qa_replay.render_replay_html`、`export.rating_rows/ratings_csv`、`rq3.load_segments`、baseline window helpers、`run_dir`。
- Produces: `build_participant_export(participant_id: str, *, data_root: Path) -> Path`，返回保存的 ZIP 绝对路径。

- [ ] **Step 1: Write the failing tests**

覆盖 ZIP 文件清单、run_id、原始知识来源、photo_metadata 的 EXIF/segment/window、session/ratings、两种回放、manifest 哈希，以及禁止出现的数据库、向量、编码标签和分析报告。

- [ ] **Step 2: Run tests to verify they fail**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_participant_export.py -q`
Expected: FAIL，`mgx.study.participant_export` 不存在。

- [ ] **Step 3: Implement `build_participant_export`**

按规范生成 `sessions/`、`ratings.csv`、`photo_metadata.csv`、`knowledge.jsonl`、`run_manifest.json`、`analysis_environment.json`、两种 HTML、`README.md`、`manifest.json`，保存到目标目录后原子替换。

- [ ] **Step 4: Run tests to verify they pass**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_participant_export.py -q`
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add mgx/study/participant_export.py tests/test_participant_export.py docs/superpowers/plans/2026-12-23-participant-export-minimal.md
git commit -m "feat: add participant minimal export builder"
```

### Task 2: Finish hook and download

**Files:**
- Modify: `mgx/api/study.py`
- Modify: `web/study/participant.js`
- Modify: `tests/test_study_api.py`

**Interfaces:**
- Consumes: Task 1 的 `build_participant_export`。
- Produces: finish JSON 增加 `export.download_url`；`GET /api/study/participants/<participant_id>/export.zip` 返回同一文件；结束页显示下载链接。

- [ ] **Step 1: Write the failing test**

在完整参与者流程结束处断言：ZIP 已生成、finish 返回 `export.download_url`、下载响应 200 且为 ZIP；管理员 end 的目录不生成新包。

- [ ] **Step 2: Run test to verify it fails**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_study_api.py -q`
Expected: FAIL，finish 没有 `export` 或下载路由不存在。

- [ ] **Step 3: Implement finish hook and download route**

只在 `by == "participant"` 时调用导出构建器，保留先写 `session_ended` 的顺序；增加 ZIP 下载路由和结束页链接。

- [ ] **Step 4: Run tests to verify they pass**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_study_api.py tests/test_participant_export.py -q`
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add mgx/api/study.py web/study/participant.js tests/test_study_api.py
git commit -m "feat: export participant data on session finish"
```

### Task 3: End-to-end verification and documentation

**Files:**
- Modify: `research/PARTICIPANT_DATA_ARCHIVE.md`
- Modify: `research/STATUS.md`
- Modify: `research/LOG.md`

**Interfaces:**
- Consumes: Tasks 1–2 的实现与测试。

- [ ] **Step 1: Run focused and full suites**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q`
Expected: 全部通过；若有既有失败，逐项记录而不混入本任务。

- [ ] **Step 2: Verify a real participant export**

在测试 run 上执行完整参与者流程，检查保存路径、ZIP 内容、回放打开方式、participant 盲法和 manifest 哈希；不调用付费 API。

- [ ] **Step 3: Update implementation status**

在导出规范中记录实际入口、保存路径、下载路由和适配状态，在研究进度/日志中记录实现与验证结果。

- [ ] **Step 4: Commit**

```bash
git add research/PARTICIPANT_DATA_ARCHIVE.md research/STATUS.md research/LOG.md
git commit -m "docs: record participant export flow"
```
