# 跑 OmniQuery baseline

## Purpose

在已经跑过图谱 `vlm_semantics` 的 run 上生成对照用的 `baseline.db`，不重跑构图，也不调用视觉模型。

## Steps

1. 确认 `data/runs/<run_id>/run.db` 里已有 `jpeg_path`、`exif_time`、`address_full`。
2. 先跑完流水线的 `vlm_semantics`。重复提取后仍缺字段时，可能由模型内容过滤导致；baseline 将缺失文本字段按 `""`、缺失列表字段按 `[]` 写入并继续，已成功字段保留，不再因缺字段阻断运行。
3. `python scripts/run_omniquery_baseline.py --run-id <run_id> --info-only --limit 1`  
   把一张照片的 VLM 缓存和 `run.db` 的时间地址写入 `photo_info`。
4. 去掉 `--info-only` 后才会跑滑窗，文本模型 `TOPIC_TEXT_MODEL`（默认 `qwen3.8-max`；`qwen3-max` 在本账号返回 404），写入 `composite_contexts` 和 `akb_knowledge`（`knowledge_type='omniquery'`）。
5. 再次运行会删掉并重建 `baseline.db`。改了提取 prompt 或模型后，要删的是图谱的 `cache/vlm/`，再重跑 `vlm_semantics`。

## Files

- `scripts/run_omniquery_baseline.py`
- `mgx/baseline/runner.py`
- `mgx/baseline/topic_extractor.py`
- `mgx/vlm/cache.py`

## Not this path

`python scripts/run_mining.py` 里的 baseline 是 `mgx/mining/knowledge/baseline.py`，写入 `graph.db` 且 `knowledge_type='baseline'`。
