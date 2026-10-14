# 跑 OmniQuery baseline

## Purpose

在已经入库的 run 上生成对照用的 `baseline.db`，不重跑构图。

## Steps

1. 确认 `data/runs/<run_id>/run.db` 里已有 `jpeg_path`、`exif_time`、`address_full`。
2. 本账号不要用默认的 `qwen-vl-plus`。启动前设置：

```bash
export INFO_IMAGE_MODEL=qwen3.7-plus
export INFO_OCR_MODEL=qwen3.7-plus
```

3. `python scripts/run_omniquery_baseline.py --run-id <run_id> --info-only --limit 1`  
   只抽一张的七个字段，写入 `photo_info`，并留下 `cache/omniquery_info/<photo_id>.json`。
4. 去掉 `--info-only` 后才会跑滑窗，写入 `composite_contexts` 和 `akb_knowledge`（`knowledge_type='omniquery'`）。
5. 再次运行会删掉并重建 `baseline.db`，但保留 info 缓存。改了 prompt 或模型后要删 `cache/omniquery_info/`。

## Files

- `scripts/run_omniquery_baseline.py`
- `mgx/baseline/runner.py`
- `mgx/baseline/topic_extractor.py`

## Not this path

`python scripts/run_mining.py` 里的 baseline 是 `mgx/mining/knowledge/baseline.py`，写入 `graph.db` 且 `knowledge_type='baseline'`。
