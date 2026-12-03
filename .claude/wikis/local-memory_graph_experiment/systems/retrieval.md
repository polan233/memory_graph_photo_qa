# 检索

## Purpose

用自然语言从一次 run 的记忆图谱里选出照片。UI 的 Retrieve 页签和 `POST /api/runs/<run_id>/retrieve` 都走这里。问答用的是另一套字段域检索，见 [照片问答](photo-qa.md)；那边的图谱地点域会调用本页的 `_addr_hits`。

## Components

- `retrieve_photos_by_nl`（`mgx/retrieve/nl.py:147`）
- `cross_select_photos`（同文件 `:23`）：时间结构命中与向量域交叉选择
- `_load_memory_nodes`：只读 `graph.db` 里 `type='memory'` 的节点
- `scripts/retrieve_smoke.py`

`mgx/retrieve/baseline.py` 的 `NotImplementedBaseline` 是占位，不是 OmniQuery baseline，也不是 `knowledge_type='baseline'` 的挖掘结果。

## Data Flow

```
查询文本
  → 时间结构命中（_time_struct_hits）
  → 域向量（embed_texts，可用 MGX_SKIP_EMBEDDING）
  → cross_select_photos
  → photo_id 列表
```

检索读 `graph.db`，不读 `baseline.db`。

照片信息提取改成四次 VLM、人工别名换成模型标签之后，检索只保证在新数据上不报错，效果没调。`alias` 单元现在是 time/location/event 标签，没有人物别名和叙述单元，`people` 域永远为空。后续要改的点见 [`docs/notes/retrieval-followups.md`](../../../../docs/notes/retrieval-followups.md)。

### addr 域

`_addr_hits` 读两类单元：`alias`/`location` 标签，和每个节点由行政区字典生成的 `address` 单元（`alias_kind` 为空）。`address` 单元由 `context_units_from_node` 按 `admin_address_texts` 写入，每个节点多条：country、province、city、district、township 中非空的各一条，place 一条（building > aoi_name > poi_name），最后一条是完整地址 `admin_address_text`，同一节点内相同文本去重。高德与离线来源同一条路径。这套单元是这次改动之前构好的 run 里没有的，老 run 要重新构图（或刷新 context units）才会有。

打分：查询向量与两类单元**全部**算余弦，每个 `text_hash` 只算一次，再按照片取最高分。

词面信号（`_place_match`）：查询和 `address` 单元文本各自转小写，并去掉一个后缀。罗马字后缀（` shi`、`-shi`、`-ku`、` ku`）在去空白之前处理；否则先去空白，再处理中文后缀（特别行政区、自治区、自治州、自治县、街道、省、市、区、县、都、府、州、镇、乡）。只取第一个匹配的后缀，也就是最长的那个；去掉后剩下不足 2 个字时整串保持原样，不会退而去掉更短的后缀。所以「京都」保持「京都」，「西自治区」也保持原样。两边都至少 2 个字并且完全相等才算命中，不做子串包含：东京 → 东京都 命中，京都 → 京都府 / 京都市 命中，京都 → 东京都 不命中，北海道 ≠ 北海市。不去变音符。

域成员（`cross_select_photos` 只看照片在不在域里）：

- 只要有照片词面命中，addr 域就**只**包含这些照片，分数 1.0。
- 没有词面命中时，取语义分最高的 30 张**照片**（先按照片取最高分，再截断，不是按单元截断）。

背景：只存完整地址时，短查询会被长地址稀释。真实 text-embedding-v4 下，「上海」对京都照片打 0.556，反而高于上海照片的 0.473。另外，向量模型认为「东京」与「京都」（0.917）比与「东京都」（0.828）更近，所以需要词面信号。

## File Locations

- `mgx/retrieve/nl.py`
- `mgx/retrieve/baseline.py`
- 测试：`tests/test_retrieve_unit.py`、`tests/test_cross_select.py`

## Dependencies

图节点 payload 里的时间与文本字段要先由 `build_graph_for_run` 写好。没有 `graph.db` 时检索没有记忆节点。
