# Ask 5–10 秒时延优化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 在不减少照片和关键回答质量的前提下，用 Qwen 96 张批次使多数问答达到 5–10 秒。

**Architecture:** 先用试验脚本应用复杂问题长度口径并完成 29 题全量验证；达标后才切换生产默认批大小和 Prompt。超过单批的照片仍走现有保序并发与汇总，不改变检索证据。

**Tech Stack:** Python 3.12、pytest、DashScope OpenAI-compatible `QwenEngine`、现有 `thread_map` 与 JSONL 回放。

**Spec:** `docs/superpowers/specs/2026-12-16-ask-latency-optimization-design.md`

## Global Constraints

- 完整候选、显式时间/地点约束和照片顺序不得改变。
- 简单回答约 500 字；复杂聚合/对比/盘点约 1000 字，特别复杂可略长。
- 默认回答模型仍为 `qwen3.8-flash`；DeepSeek 与混合模型仅保留试验结果。
- 未获得明确 git 操作请求，不创建分支、提交或改写历史。

## Review Focus

- 超过 96 张的宽范围结果：所有照片仍须恰好入批一次，由现有容量测试和虚拟 236 张用例覆盖。
- 简单事实与复杂聚合的长度差异：由 Prompt 单测和全量人工抽查覆盖。
- 单次模型慢响应：报告最大耗时，不用均值隐藏离群值。
- 大批次遗漏直接照片：逐题核对引用与关键事实，不能只看照片集合一致。
- 旧配置兼容：`MGX_ASK_PHOTO_LIMIT` 和并发 1 的行为由现有配置测试覆盖。

---

### Task 1: Qwen 96 全量验收

**Files:**
- Create: `.superpowers/sdd/cyclops-polaris-wildcat/qwen_complex_full.py`（临时试验脚本，验收后删除）
- Modify: `outputs/ask_latency_regression.md`
- Create: `outputs/ask_regression/qwen96-full-<session>.jsonl`

**Interfaces:**
- Consumes: `scripts.replay_ask_regression.replay_session(...)`、历史 `answer_shown.plan`、现有完整候选检索。
- Produces: 29 题 × 2 方法的 `qwen96-full` 记录，供 Task 2 决定是否切换默认值。

- [x] **Step 1: 创建临时全量回放脚本**

脚本仅在进程内把 `ANSWER_PROMPT` 和 `MERGE_PROMPT` 的长度句替换为“简单问题最多 500 字；复杂聚合、对比或盘点问题最多 1000 字，特别复杂时可略长以保证完整”，然后以 label `qwen96-full` 回放两个 session 的全部问题。环境固定 `MGX_ASK_ANSWER_MODEL=qwen3.8-flash`、`MGX_ASK_PHOTO_BATCH_SIZE=96`、`MGX_ASK_ANSWER_BATCH_CONCURRENCY=2`。

- [x] **Step 2: 运行 29 题全量回放**

Run: `conda run -n remiassist python .superpowers/sdd/cyclops-polaris-wildcat/qwen_complex_full.py`
Expected: 两个 session 分别完成 16、13 题，58 个方法结果均写入 JSONL。

- [x] **Step 3: 自动检查时延与完整性**

用 Python 对比 `batch48` 与 `qwen96-full`：逐题照片序列必须完全一致；每栏 `prompt_batches` 展平后等于照片 id 列表且无重复；错误列表为空。输出 mean/p50/p90/max 和 `wall_ms` 分布到 `outputs/ask_latency_regression.md`。
Expected: 无集合/批次错误；平均与 p50 目标 5–10 秒，p90 尽量不超过 10 秒；最大值单列。

- [x] **Step 4: 逐题质量验收并作出采用/回退决定**

重点检查 wxxtest 1、3、5、8、10、11、12、14、16 与 mydtest 1、4、9、10、12、13。若关键正确事实丢失、无关内容明显增加或约束违规，则保持 48 默认并停止 Task 2；若仅有个别可修复 Prompt 问题，先重跑该题再判断。通过后将数据和结论追加到时延报告。

### Task 2: 固定 96 默认与复杂长度口径

**Files:**
- Modify: `mgx/ask/service.py`
- Modify: `mgx/ask/answer.py`
- Modify: `tests/test_ask_service.py`
- Modify: `tests/test_ask_answer.py`
- Modify: `docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md`
- Modify: `.claude/wikis/local-memory_graph_experiment/systems/photo-qa.md`
- Modify: `.claude/wikis/local-memory_graph_experiment/traces/ask-question.md`
- Modify: `research/LOG.md`
- Modify: `research/STATUS.md`

**Interfaces:**
- Consumes: Task 1 的通过结论。
- Produces: `retrieval_params()["photo_batch_size"] == 96`；`answer_question(..., batch_size=96)`；生产 Prompt 的简单/复杂长度规则。

- [x] **Step 1: 写默认值和 Prompt 失败测试**

把 `test_retrieval_params_reads_env` 的无环境变量期望改为 96；`test_build_prompt_lists_photos_and_knowledge` 断言简单 500、复杂 1000、特别复杂可略长的文案。

- [x] **Step 2: 运行测试确认失败**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_service.py::test_retrieval_params_reads_env tests/test_ask_answer.py::test_build_prompt_lists_photos_and_knowledge -q`
Expected: 当前默认 48 和旧长度文案导致 FAIL。

- [x] **Step 3: 实现最小配置与 Prompt 修改**

`service.py` 将两个默认回退值改为 96；`answer_question` 的 `batch_size` 默认改为 96；`ANSWER_PROMPT` 与 `MERGE_PROMPT` 使用 Task 1 已验证的长度句。其他检索、并发、模型和引用逻辑不动。

- [x] **Step 4: 运行专项与完整测试**

Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_*.py -q`
Expected: 全部通过。
Run: `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q`
Expected: 全部通过；既有统计警告单独列出。

- [x] **Step 5: 同步文档、研究日志和最终产物**

把现行默认 48 改为 96，记录 Qwen/DeepSeek/混合模型对照和全量 29 题结果。删除临时全量脚本，保留可复核 JSONL 与时延报告；检查 `git diff --check` 和 `git status`，不处理任务外已有修改。
