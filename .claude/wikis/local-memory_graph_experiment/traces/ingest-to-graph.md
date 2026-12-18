# 从照片目录到图谱

## Purpose

说明一次图谱实验从选图到 `graph.db` 的实际调用顺序，便于接着改流水线而不是从 OmniQuery 或 PMA 重推。

## Steps

1. `python scripts/ingest_photos.py --photo-dir "/Volumes/Dockcase 2t/long-photo" --limit 20 --seed 42`  
   创建 `data/runs/<run_id>/run_manifest.json` 与 `run.db`。
2. `ingest_run` 并发计算 EXIF、JPEG 和视觉 embedding，有 GPS 时 `_address_from_gps` 调 `reverse_geocode_wgs84`（高德 → 离线 `reverse_geocode`）。随后按 manifest 顺序去重：与已保留代表图的余弦相似度 ≥0.9 时跳过，只把各组代表图写入 `run.db` 和过滤后的 manifest；没有向量的照片保留，源图片不删除。审计写入 `dedup.json` 和 manifest 的 `deduplication` 字段，已有 run 不自动迁移。
3. `run_face_detect(run_id)` 写 `cache/faces/`。
4. `run_vlm_semantics(run_id)` 每张照片四次 VLM：共享四字段、objects、environment 用 `MGX_VLM_MODEL`（默认 `qwen3.8-max`），OCR 用 `MGX_OCR_MODEL`（默认 `qwen-vl-ocr`），写 `cache/vlm/`。失败的调用不写字段，重跑时只补缺的。到这一步为止是「信息提取」，OmniQuery baseline 也读这份缓存。
5. `python scripts/build_graph.py --run-id <run_id>`  
   「图谱构建」：`build_graph_for_run` 建 memory 节点并调用 `build_edges`，新增 `environment_edge`，OCR 不建边。
6. `python scripts/run_mining.py --run-id <run_id>`  
   「知识挖掘」：先写 time/location/event 标签（`cache/tags/`），见 [知识挖掘](../systems/knowledge-mining.md)。

UI 上等价于创建 run 后 `POST /api/runs/<run_id>/pipeline`，五个阶段连续执行。

## Files

- `scripts/ingest_photos.py`
- `mgx/photo_io/exif_meta.py`
- `mgx/pipeline/phases_face_vlm.py`
- `mgx/vlm/extractor.py`
- `mgx/graph/repository.py`
- `scripts/acceptance_smoke.py`：N=20 seed=42 的验收，报告在 `outputs/acceptance_YYYY-MM-DD.md`
