# 记忆图谱

## Purpose

把一个 run 的照片收成 `graph.db`：每张照片一个 `type='memory'` 节点，再按时间、地点、人脸、视觉和 AI 语义连边。本仓没有 SAM 边。

## Components

- `connect_graph_db`（`mgx/graph/schema.py:195`）
- `ExplorerNode`（同文件 `:206`）
- `build_graph_for_run`（`mgx/graph/repository.py`）
- `build_edges`（`mgx/graph/edge_builders.py:172`）

边表（`EDGE_TABLES`，`schema.py:13`）：`time_year_edge`、`time_season_edge`、`time_month_edge`、`time_day_edge`、`address_edge`、`person_edge`、`vision_edge`、`ai_time_edge`、`ai_location_edge`、`ai_event_edge`、`object_edge`。

`person_edge` 与 `object_edge` 默认最小权重 0.5，可用 `EXPLORER_<TABLE>_MIN_WEIGHT` 覆盖。

## Data Flow

```
run.db + cache/faces + cache/vlm
  → memory 节点 payload（time、location.full、location.admin、people.faces、objects）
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
- 测试：`tests/test_build_graph.py`、`tests/test_object_edge.py`、`tests/test_graph_schema_no_sam.py`

## Dependencies

文本向量：`mgx/graph/common.py` 的 `embed_texts`。`MGX_SKIP_EMBEDDING=1` 时用确定性假向量，维度 64。
