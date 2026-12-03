# 流水线

## Purpose

按固定阶段跑完一次 run，并把进度原子写入 `progress.json`。

## Components

`DEFAULT_PHASES`（`mgx/pipeline/runner.py:19`）：

1. `ingest` → `ingest_run`
2. `face_detect` → `run_face_detect`（`mgx/pipeline/phases_face_vlm.py:34`）
3. `vlm_semantics` → `run_vlm_semantics`（同文件 `:54`）
4. `build_graph` → `build_graph_for_run`
5. `knowledge_mining` → `run_mining`

前三个阶段合起来是「信息提取」，`build_graph` 是「图谱构建」，`knowledge_mining` 是「知识挖掘」。OmniQuery baseline 只有「信息提取 → 知识挖掘」，它的信息提取就是读第 3 阶段的缓存。

`vlm_semantics` 每张照片四次 VLM 调用（`mgx/vlm/extractor.py`，prompt 在 `mgx/vlm/prompts.py`，固定中文，OCR 用百炼内置英文 prompt）：

| 调用 | 模型 | 字段 | 空值 |
| --- | --- | --- | --- |
| 共享 | `MGX_VLM_MODEL`（默认 `qwen3.8-max`） | `caption`、`activity`、`fuzzy_time`、`fuzzy_location` | `""` |
| objects | `MGX_VLM_MODEL` | `objects`（字符串列表，最多 20 个） | `[]` |
| environment | `MGX_VLM_MODEL` | `environment` | `""` |
| OCR | `MGX_OCR_MODEL`（默认 `qwen-vl-ocr`） | `text_blocks`、`all_text` | `[]`、`""` |

OCR 用百炼内置的通用文字识别 prompt（`Please output only the text content from the image without any additional descriptions or formatting.`），因为 `qwen-vl-ocr` 在自定义 JSON prompt 上输出退化。回复是纯文本，`ocr_fields` 按行拆分、去掉空行得到 `text_blocks`，`all_text` 用换行拼接；空回复就是 `[]` 和 `""`。

前三次调用走 `invoke_json_with_backoff`，OCR 走 `invoke_text_with_backoff`（都在 `mgx/llm.py`，共用一套重试规则）：指数退避从 1 秒起翻倍，单次上限 60 秒，累计等待上限 60 秒，最多 10 次，内容审核错误和 400/401/403/404 这类配置错误不重试，SDK 自带的重试关掉（`max_retries=0`）。一次调用的回复要包含这组的全部字段键才算成功。10 次都失败时这次调用的字段不写缓存，不影响其他调用和其他照片。缓存按调用分组：字段键不存在就是没成功，下次只补这几次调用；键存在但为空是模型判断为空，不重抽。旧缓存缺 `environment`、`text_blocks`，或 `objects` 还是字符串时也会补抽。返回值里 `failed` 是仍有缺失调用的照片数。

### 并发

网络调用用 `mgx/concurrency.py` 的 `thread_map` 并发，`MGX_CONCURRENCY` 是每个线程池的 worker 上限（默认 8，设 1 时在调用线程里顺序执行）。`thread_map` 按输入顺序返回结果，所以输出、计数和写库顺序都和顺序执行一样。SQLite 连接只在创建它的线程里用：worker 只做模型调用和写自己那张照片的缓存文件，读库和写库都在调用线程。

- `ingest`：每张照片的 EXIF 与高德、JPEG 预览、DashScope 图片向量在 worker 里做，`upsert_photo` 按 manifest 顺序在调用线程写。向量是 HTTP 调用，不是本地模型。worker 数由 `MGX_INGEST_CONCURRENCY`（默认 3）单独控制，不跟 `MGX_CONCURRENCY`，因为高德 key 的 QPS 上限通常很低
- `vlm_semantics`：照片之间并发，每张照片缺的几次调用之间也并发（嵌套线程池），同一时刻最多约 4 × `MGX_CONCURRENCY` 个请求。每个 worker 只写自己的 `cache/vlm/<photo_id>.json`
- `face_detect`：InsightFace 本地推理，保持顺序

`start_pipeline` 在后台线程执行。`write_progress` 先写 `progress.json.tmp` 再 `os.replace`，避免读到半截 JSON。

## Data Flow

```
POST /api/runs/<id>/pipeline
  → start_pipeline
  → 各阶段 handler
  → progress.json（phase, percent, message, error）
GET /api/runs/<id>/progress
```

人脸 JSON 缓存在 `cache/faces/<photo_id>.json`，VLM 缓存在 `cache/vlm/<photo_id>.json`（`mgx/vlm/cache.py`，图谱和 baseline 共用），知识挖掘的标签缓存在 `cache/tags/<photo_id>.json`。`MGX_CACHE_ROOT` 非空时，缓存根改到该目录下的 `<run_id>/`。

## 阶段耗时

`progress.json` 仍只写当前阶段、百分比、消息和错误。每次阶段结束另追加一条到 `data/runs/<run_id>/reports/timings.json`（`mgx/pipeline/timings.py`）。同一阶段重跑追加新记录，不覆盖历史。写入先落 `reports/timings.json.tmp`，再 `os.replace` 成 `timings.json`。

一条记录有 `phase`、`started_at`、`ended_at`（UTC）、`duration_s`（阶段函数前后的 `perf_counter` 差，三位小数）、`result`（`ok` 或 `error`）、`error`（失败时是异常文本）、`photo_count`（返回值里没有照片数时为 null）。阶段函数抛错会先记下 `error` 再原样抛出，流水线因此停在该阶段的行为不变。`vlm_semantics` 有缺字段、挖掘内部把 baseline 失败吞掉时，阶段本身仍记 `ok`。

计时挂在入口，不挂在阶段函数内部：

- Web `POST /api/runs/<id>/pipeline` 经 `_run_phases`，五个 `DEFAULT_PHASES` 都记
- `scripts/ingest_photos.py`、`scripts/build_graph.py`、`scripts/run_mining.py` 各记自己那一段
- `scripts/run_omniquery_baseline.py` 记 `omniquery_baseline`
- `scripts/build_ask_index.py` 把建索引和矩阵预热记成一次 `ask_index`

人脸和 VLM 没有单独脚本，只有走流水线时才有记录。挖掘在 `run_mining` 外面记一整段，不拆打标签、巩固、pattern 和图谱滑窗。验收脚本直接调阶段函数，不写这份报告。

`python scripts/report_timings.py --run-id <id>` 打印各阶段最近一次的耗时，以及这些最近一次的合计。

## File Locations

- `mgx/pipeline/runner.py`
- `mgx/pipeline/timings.py`、`scripts/report_timings.py`
- `mgx/pipeline/phases_face_vlm.py`
- `mgx/vlm/extractor.py`、`mgx/vlm/prompts.py`、`mgx/vlm/cache.py`
- `mgx/concurrency.py`（`max_workers`、`thread_map`；测试 `tests/test_concurrency.py`）
- `scripts/build_graph.py`、`scripts/run_mining.py`、`scripts/acceptance_smoke.py`
- 测试：`tests/test_runner_progress.py`、`tests/test_pipeline_timings.py`、`tests/test_face_phase_unit.py`、`tests/test_vlm_extractor.py`、`tests/test_llm_backoff.py`

## Error Handling

单阶段失败把 `error` 写入 progress。验收脚本对 mining 有一次重试，仍失败则报告 BLOCKED，不把整次验收标成代码失败。
