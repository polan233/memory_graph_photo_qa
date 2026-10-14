# 记忆图谱

## Purpose

把一个 run 的照片收成 `graph.db`：每张照片一个 `type='memory'` 节点，再按时间、地点、人脸、视觉和 AI 语义连边。本仓没有 SAM 边。

## Components

- `connect_graph_db`（`mgx/graph/schema.py:196`）
- `ExplorerNode`（同文件 `:207`）
- `build_graph_for_run`（`mgx/graph/repository.py`）
- `build_edges`（`mgx/graph/edge_builders.py:173`）

边表（`EDGE_TABLES`，`schema.py:13`）：`time_year_edge`、`time_season_edge`、`time_month_edge`、`time_day_edge`、`address_edge`、`person_edge`、`vision_edge`、`ai_time_edge`、`ai_location_edge`、`ai_event_edge`、`environment_edge`、`object_edge`。

`person_edge` 与 `object_edge` 默认最小权重 0.5，可用 `EXPLORER_<TABLE>_MIN_WEIGHT` 覆盖。其他边表（含 `environment_edge`，和 `ai_event_edge` 相同）走 `EXPLORER_EDGE_MIN_WEIGHT`，默认 0。

LLM 推出的字段，边权就是两条文本 embedding 的余弦，不乘系数，空文本不建边。前四行由 `build_ai_semantic_edges` 建，`objects` 由 `build_object_edges` 建：

| 字段 | 边 |
| --- | --- |
| `fuzzy_time`（payload 里是 `ai_time`） | `ai_time_edge` |
| `fuzzy_location`（`ai_location`） | `ai_location_edge` |
| `caption` 与 `activity` 合成的 `ai_event` | `ai_event_edge` |
| `environment` | `environment_edge` |
| `objects` | `object_edge`（`build_object_edges`），两个列表里余弦最高的一对，严格最小权重 0.5 |

`ai_time_edge`、`ai_location_edge` 原来的 0.5 系数已去掉。OCR 的 `text_blocks`、`all_text` 写进节点 payload，但不建边。

## Data Flow

```
run.db + cache/faces + cache/vlm
  → memory 节点 payload（time、location.full、location.admin、people.faces、objects、ai_time、ai_location、ai_event、environment、text_blocks、all_text）
  → 两两 build_*_edge
  → graph.db
```

`build_address_edge`（`edge_builders.py:96`）用 `location.full` 的文本向量相似度。节点里可以有高德行政区 JSON，边权重不用省/市/区/街道/POI 层级。生产仓 `memory_agent` 的 `admin_similarity` 没有迁进来。

`person_edge` 比较人脸 embedding，低于 0.5 不落边。验收里出现过最大余弦 0.486、因此 0 条 person 边，这是阈值行为，不是构图失败。

## File Locations

- `mgx/graph/schema.py`
- `mgx/graph/edge_builders.py`
- `mgx/graph/repository.py`
- `mgx/graph/viz.py`（`expand_graph`、`graph_stats`）
- 测试：`tests/test_build_graph.py`、`tests/test_object_edge.py`、`tests/test_semantic_edges.py`、`tests/test_graph_schema_no_sam.py`

## Dependencies

文本向量：`mgx/graph/common.py` 的 `embed_texts`。`MGX_SKIP_EMBEDDING=1` 时用确定性假向量，维度 64。
