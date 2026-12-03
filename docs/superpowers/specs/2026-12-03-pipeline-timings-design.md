# 流水线阶段耗时

日期：2026-12-03

研究者给每位参与者做实验前，要跑完入库、人脸、VLM、构图、挖掘、OmniQuery baseline、问答索引。`data/runs/<run_id>/progress.json` 只保留 `phase`、`percent`、`message`、`error`，不记耗时。耗时写到另一份按 run 累积的报告里，用来估计每人的准备时间。

## 报告

路径：`data/runs/<run_id>/reports/timings.json`。

一个阶段跑完追加一条。同一阶段再跑仍追加，不覆盖以前的记录。

```json
{
  "records": [
    {
      "phase": "ingest",
      "started_at": "2026-12-03T06:00:00.000000+00:00",
      "ended_at": "2026-12-03T06:01:02.500000+00:00",
      "duration_s": 62.5,
      "result": "ok",
      "error": null,
      "photo_count": 20
    }
  ]
}
```

- `started_at`、`ended_at` 是 UTC，格式用 `datetime.isoformat()`。
- `duration_s` 是该次调用前后 `time.perf_counter()` 的差，四舍五入到 3 位小数。它量的是阶段函数本身，不含前后写 `progress.json` 和脚本末尾的 `print`。
- `result` 只有 `ok` 和 `error`。阶段函数没有抛异常就是 `ok`，`error` 为 `null`。抛了异常则记 `error`，`error` 字段是 `str(exc)`，然后把原来的异常原样抛出。
- `photo_count` 从返回值里取：dict 里有整数 `photo_count` 就用它，否则有整数 `node_count` 就用它（构图是一张照片一个 memory 节点），都没有或这次是失败则是 `null`。布尔值不当成整数。
- 七个字段每次都写。不往记录里加别的字段。

写入方式与 `progress.json` 相同：读出已有 `records`，追加新记录，把完整 JSON 写到同目录的 `timings.json.tmp`，再 `os.replace` 成 `timings.json`。成功后不留临时文件。`os.replace` 失败时，原来的 `timings.json` 保持替换前的内容。不设跨进程锁；同一次准备是串行的。文件损坏时 `json.loads` 直接失败，不改坏文件，也不另写一份。

`vlm_semantics` 即使有照片缺字段也正常返回，阶段记 `ok`。挖掘里 baseline 失败仍由 `run_mining` 内部吞掉并返回结果，整段记 `ok`。这两处的成功/失败语义不改。

## 记哪些阶段

共用函数在 `mgx/pipeline/timings.py`：`append_timing`、`load_timings`、`run_timed`、`format_report`。`run_timed(run_id, phase, fn, data_root=...)` 调用 `fn`，写一条记录，成功时返回 `fn` 的返回值。

| `phase` | 入口 | `photo_count` |
| --- | --- | --- |
| `ingest` | `mgx/pipeline/runner.py` 的 `_run_phases`；`scripts/ingest_photos.py` | 返回值 `photo_count` |
| `face_detect` | 只有 `_run_phases` | 返回值 `photo_count` |
| `vlm_semantics` | 只有 `_run_phases` | 返回值 `photo_count` |
| `build_graph` | `_run_phases`；`scripts/build_graph.py` | 返回值 `node_count` |
| `knowledge_mining` | `_run_phases`；`scripts/run_mining.py` | `null`（返回值没有照片数） |
| `omniquery_baseline` | `scripts/run_omniquery_baseline.py` | 返回值 `photo_count` |
| `ask_index` | `scripts/build_ask_index.py`（建索引和矩阵预热算一次） | `null` |

Web 的 Pipeline 页签是 `POST /api/runs/<run_id>/pipeline` → `start_pipeline` → `_run_phases`。五个阶段都在 `_run_phases` 里用 `run_timed` 包住现有 handler。`progress.json` 的形状、百分比，以及某个阶段抛错后不再跑后面阶段，都保持原样。

脚本只包住原来的那一次阶段调用。扫描目录、`create_run`、打印结果不算进耗时。脚本成功时仍打印原来的内容并返回 0；失败时仍抛出原来的异常。

不在这些地方计时：

- 阶段函数内部（`ingest_run`、`run_face_detect`、`run_vlm_semantics`、`build_graph_for_run`、`run_mining`）。测试和验收直接调用它们时不写报告，也避免和入口各记一笔。
- `mgx/mining/orchestrator.py`。挖掘整段在调用方计时，不拆打标签、巩固、三阶段 pattern、图谱滑窗。
- `mgx/baseline/runner.py`、`mgx/baseline/store.py`、`mgx/ask/`。
- `scripts/acceptance_smoke.py`。它直接调阶段函数，挖掘失败会吞掉并重试，不是参与者准备的入口。

人脸和 VLM 没有单独的命令行脚本。只走 Web 流水线时这两段有记录；只跑 `ingest_photos.py`、`build_graph.py`、`run_mining.py` 时这两段没有记录。

## 只读汇总

`python scripts/report_timings.py --run-id <id> [--data-root PATH]`

对每个出现过的阶段取最后一条，打印：

```
phase	result	duration_s	photo_count	error
ingest	ok	62.500	20	
face_detect	error	1.250		face boom
total		63.750		
```

顺序先按上一节的七个阶段名，文件里另有的阶段名再按首次出现排在后面。`total` 是这些最近一次 `duration_s` 之和，失败的那次也算进去。`photo_count` 为 `null` 时该列留空。没有文件或 `records` 为空时打印 `no timings`，退出码 0。不写文件。

## 不做

- 不改 `progress.json` 的字段，也不在进度接口里返回耗时。
- 不改阶段函数的返回值、异常和「失败了仍继续」的既有捕获。
- 不加跨进程文件锁，不记录子步骤。
- 不调用付费接口，不跑真实照片流水线。测试用 `tmp_path`，不写 `data/`。

## 成功标准

- 成功阶段和失败阶段都有一条记录；失败后异常仍向外抛，流水线的 `progress.json` 仍写入原来的 `error`。
- 同一阶段再跑，`records` 变长，旧记录还在。
- 写入经过 `timings.json.tmp` 和 `os.replace`；替换抛错时已有的 `timings.json` 内容不变。
- `report_timings.py` 只打印各阶段最近一次，并打印这些耗时的合计。
- `MGX_SKIP_EMBEDDING=1 pytest tests/ -q` 通过。
