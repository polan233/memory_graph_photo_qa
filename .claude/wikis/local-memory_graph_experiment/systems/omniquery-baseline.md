# OmniQuery baseline

## Purpose

把 OmniQuery 的分字段照片信息和滑窗两步推理迁进本仓，作为图谱方法的对照。产物是 `data/runs/<run_id>/baseline.db`。不修改 `mgx/mining/knowledge/baseline.py`，不写 `graph.db`。

## Components

- `extract_photo_info`（`mgx/baseline/info_extractor.py`）：7 次调用，顺序为 objects、environment、activity、emotion、caption、ocr、fuzzy。无 theme。图像模型 `INFO_IMAGE_MODEL` 默认 `qwen-vl-plus`，OCR `INFO_OCR_MODEL` 默认 `qwen-vl-ocr`。当前 DashScope 账号上 `qwen-vl-plus` 会 404，冒烟时改成 `qwen3.7-plus`
- `info_to_memory` / `sort_memories`（`mgx/baseline/memories.py`）：`memory_id = str(photo_id)`，时间用 EXIF，地址用高德字段，`people` 与 `note` 为空。无 EXIF 时间的排序键是 `2**62`
- `iter_windows`（`mgx/baseline/windows.py`）：`for start in range(0, n, step)`。`n=7, window_size=7, step=2` 得到起点 `0,2,4,6`，长度 `7,5,3,1`
- `extract_topics`（`mgx/baseline/topic_extractor.py`）：先对记忆切窗做 composite context，再对记忆切窗做 semantic knowledge。知识 prompt 只带与该窗 `memory_ids` 相交的 contexts。合并 JSON 键是 `merged_contexts` / `merged_knowledge`。空的 fuzzy 字段从记忆回填，composite 按事件名与日期地点去重
- `run_omniquery_baseline`（`mgx/baseline/runner.py:30`）：写三张表。`--limit` 只处理 id 最小的前 N 张。每张照片提交一次，并缓存 `cache/omniquery_info/<photo_id>.json`

默认窗口：`TOPIC_WINDOW_SIZE=7`，`TOPIC_WINDOW_STEP=2`，`ENABLE_MERGE=true`，`MERGE_SIZE=4`，`MERGE_STEP=2`，`MERGE_MAX_ITERATIONS=100`。文本模型 `TOPIC_TEXT_MODEL` 默认 `qwen3-max`。

## Data Flow

```
已有 run.db + JPEG
  → 7 次 VLM（或命中 omniquery_info 缓存）
  → photo_info
  → 按 EXIF 排序
  → composite 滑窗 + 合并
  → knowledge 滑窗（记忆切片，context 按 memory_id 相交）+ 合并
  → composite_contexts、akb_knowledge（knowledge_type='omniquery'）
```

`akb_knowledge` 列与 `mgx/graph/schema.py` 的同名表一致。title 截断 80 字，summary 为全文，`knowledge_json` 含 `stage`（`window` 或 `merged`）和 `memory_ids`。有 `DASHSCOPE_API_KEY` 或 `MGX_SKIP_EMBEDDING=1` 时写 title/summary 向量，否则留空。

## File Locations

- `mgx/baseline/`
- `scripts/run_omniquery_baseline.py`
- 测试：`tests/test_omniquery_*.py`

## Configuration

Prompt 正文来自 OmniQuery，已删除 theme 句子和按仓库根加载 `.env` 的逻辑。`PROMPT_LANGUAGE` 默认 `zh`，在 import prompt 模块时绑定。
