# OmniQuery baseline

## Purpose

把 OmniQuery 的滑窗两步推理迁进本仓，作为图谱方法的对照。阶段是「信息提取 → 知识挖掘」。产物是 `data/runs/<run_id>/baseline.db`。不修改 `mgx/mining/knowledge/baseline.py`，不写 `graph.db`。

## Components

- 信息提取不调用模型：时间与地址从 `run.db` 拷贝，画面语义读图谱的 `cache/vlm/<photo_id>.json`（`mgx/vlm/cache.py`，四次 VLM 的产物，见 [流水线](pipeline.md)）。必须先跑完图谱的 `vlm_semantics`。原来的 `info_extractor.py`、`info_prompts.py` 和 `cache/omniquery_info/` 都已去掉
- `info_to_memory` / `sort_memories`（`mgx/baseline/memories.py`）：`memory_id = str(photo_id)`，时间用 EXIF，地址用高德字段，`people` 与 `note` 为空。记忆含 `environment`、`objects` 列表、`all_text`、`text_blocks`，没有 `emotion`。无 EXIF 时间的排序键是 `2**62`
- `iter_windows`（`mgx/baseline/windows.py`）：`for start in range(0, n, step)`。`n=7, window_size=7, step=2` 得到起点 `0,2,4,6`，长度 `7,5,3,1`
- `extract_topics`（`mgx/baseline/topic_extractor.py`）：先对记忆切窗做 composite context，再对记忆切窗做 semantic knowledge。知识 prompt 只带与该窗 `memory_ids` 相交的 contexts。合并 JSON 键是 `merged_contexts` / `merged_knowledge`。空的 fuzzy 字段从记忆回填，composite 按事件名与日期地点去重
- `run_omniquery_baseline`（`mgx/baseline/runner.py:23`）：写三张表。`--limit` 只处理 id 最小的前 N 张。先检查这些照片的 VLM 缓存，只要有一张缺字段就抛 `RuntimeError` 并列出照片 id，这时不动 `baseline.db`，不做部分运行。`photo_info` 列是共享四字段、`objects` 与 `text_blocks`（JSON 数组）、`environment`、`all_text`，加 EXIF、高德、`people`、`note`，没有 `emotion`

默认窗口：`TOPIC_WINDOW_SIZE=7`，`TOPIC_WINDOW_STEP=2`，`ENABLE_MERGE=true`，`MERGE_SIZE=4`，`MERGE_STEP=2`，`MERGE_MAX_ITERATIONS=100`。文本模型 `TOPIC_TEXT_MODEL` 默认 `qwen3.8-max`（`qwen3-max` 在本账号返回 404）。

## Data Flow

```
已有 run.db + 图谱的 cache/vlm/
  → 缓存不全直接报错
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

滑窗 prompt 正文来自 OmniQuery，已删除 theme 句子和按仓库根加载 `.env` 的逻辑。滑窗 prompt（composite、merge、semantic knowledge）仍读 `PROMPT_LANGUAGE`，默认 `zh`，在 import prompt 模块时绑定。照片信息提取的 prompt 在 `mgx/vlm/prompts.py`，固定中文（OCR 用百炼内置英文 prompt），不读这个变量。Baseline 不再读 `INFO_IMAGE_MODEL`、`INFO_OCR_MODEL`。

`MGX_CONCURRENCY`（默认 8）：composite 和 knowledge 两轮的每窗口调用各自并发，窗口之间没有依赖（knowledge 窗口只依赖已经合并完的 contexts），结果按窗口顺序收集。合并（`_merge_nodes_sliding_window`）每一步依赖上一步的节点列表，保持顺序执行。`baseline.db` 只在调用线程写。
