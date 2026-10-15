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

`location.admin` 是统一的行政区字典（`mgx/photo_io/admin_schema.py`，见 `photo-ingest.md`）。`build_graph_for_run` 读 run.db 时用 `canonical_admin` 规整一遍，老 run 缺键的补空串，没有 `source` 的按 `amap` 处理。

`build_address_edge`（`edge_builders.py`）：

- 两个节点都有可用的行政区（province 非空）时，用 `mgx/graph/address_similarity.py` 的 `admin_similarity` 按层级算权重，从生产仓 `memory_agent/utils/address_admin_similarity.py` 迁来。从粗到细逐级比较，取最细的一致层级：country 0.25、province 0.5、city 0.70、district 0.85、township 0.90、street 0.95、place 1.0。district 先比 `adcode` 再比名字，township 先比 `towncode` 再比名字，place 取 building > aoi_name > poi_name。比较前去空白、转小写。某一级两端都为空（名字和编码都没有，如东京以外的离线来源没有 district）时跳过这一级继续往下比；只有一端为空时照常在这里停。先比 country，国家不同直接 0.0（`match_level='country'`，`mismatch`）；同国不同省得 country 0.25（`match_level='country'`，不算 mismatch）。mismatch 照常走 `edge_min_weight("address_edge")`，默认 0 所以也会落边。每级权重可用 `EXPLORER_ADMIN_WEIGHT_<LEVEL>` 覆盖
- `props_json`：`match_level`、`matched_field`（如 `adcode`、`district`、`building/aoi/poi`）、`mismatch`（只在国家不同的 0.0 边上出现，用来和 country 级 0.25 区分）、`city`、`district`、`adcode`（取左节点、为空再取右节点的规整值），`sources` 为两端 `source` 去重排序
- 任一端没有行政区时，退回原来的 `location.full` 文本向量相似度，无 props

高德和离线来源走同一套比较，没有按来源分支。离线地名入库时已译成简体中文（见 `photo-ingest.md`），离线层级按高德口径：district 只放行政区，township 放最近居民点；东京都按直辖市对待（city=东京都、district=区或都下市）。所以东京不同区（含八王子市）的两张照片在 city 级相交（0.70），同区不同居民点 0.85，同一居民点 0.90；其他城市没有区级，同一居民点跳过空的 district 得 0.90，同市不同居民点 0.70。township 是最近居民点，上级跟着它走，层级是近似的。离线翻译失败时保留罗马字，和高德中文名比不上，会被当成不同国家。

构图同时把每个节点的文本证据写进 `context_text_units`（`mgx/graph/context_units.py` 的 `context_units_from_node`）：AI 语义、`objects`，以及地址。地址单元 `unit_type='address'`、`alias_kind` 为空，由 `admin_address_texts` 从行政区字典生成，每个非空层级（country 到 township）一条、place 一条、完整地址一条，同节点同文本去重，高德与离线来源一样。检索 `addr` 域怎么用它们见 `retrieval.md`。

`person_edge` 比较人脸 embedding，低于 0.5 不落边。验收里出现过最大余弦 0.486、因此 0 条 person 边，这是阈值行为，不是构图失败。

## File Locations

- `mgx/graph/schema.py`
- `mgx/graph/edge_builders.py`
- `mgx/graph/address_similarity.py`
- `mgx/graph/repository.py`
- `mgx/graph/viz.py`（`expand_graph`、`graph_stats`）
- 测试：`tests/test_build_graph.py`、`tests/test_address_similarity.py`、`tests/test_object_edge.py`、`tests/test_semantic_edges.py`、`tests/test_graph_schema_no_sam.py`

## Dependencies

文本向量：`mgx/graph/common.py` 的 `embed_texts`。`MGX_SKIP_EMBEDDING=1` 时用确定性假向量，维度 64。
