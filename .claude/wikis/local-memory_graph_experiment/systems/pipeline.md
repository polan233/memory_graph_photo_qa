# 流水线

## Purpose

按固定阶段跑完一次 run，并把进度原子写入 `progress.json`。

## Components

`DEFAULT_PHASES`（`mgx/pipeline/runner.py:18`）：

1. `ingest` → `ingest_run`
2. `face_detect` → `run_face_detect`（`mgx/pipeline/phases_face_vlm.py:32`）
3. `vlm_semantics` → `run_vlm_semantics`（同文件 `:52`），模型 `MGX_VLM_MODEL`，默认 `qwen3.7-plus`
4. `build_graph` → `build_graph_for_run`
5. `knowledge_mining` → `run_mining`

`start_pipeline` 在后台线程执行。`write_progress` 先写 `progress.json.tmp` 再 `os.replace`，避免读到半截 JSON。

## Data Flow

```
POST /api/runs/<id>/pipeline
  → start_pipeline
  → 各阶段 handler
  → progress.json（phase, percent, message, error）
GET /api/runs/<id>/progress
```

人脸 JSON 缓存在 `cache/faces/<photo_id>.json`，图谱 VLM 缓存在 `cache/vlm/<photo_id>.json`。`MGX_CACHE_ROOT` 非空时，缓存根改到该目录下的 `<run_id>/`。

## File Locations

- `mgx/pipeline/runner.py`
- `mgx/pipeline/phases_face_vlm.py`
- `scripts/build_graph.py`、`scripts/run_mining.py`、`scripts/acceptance_smoke.py`
- 测试：`tests/test_runner_progress.py`、`tests/test_face_phase_unit.py`、`tests/test_vlm_objects_parse.py`

## Error Handling

单阶段失败把 `error` 写入 progress。验收脚本对 mining 有一次重试，仍失败则报告 BLOCKED，不把整次验收标成代码失败。
