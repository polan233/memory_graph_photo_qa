# 检索

## Purpose

用自然语言从一次 run 的记忆图谱里选出照片。UI 的 Retrieve 页签和 `POST /api/runs/<run_id>/retrieve` 都走这里。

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

照片信息提取改成四次 VLM、人工别名换成模型标签之后，检索只保证在新数据上不报错，效果没调。`alias` 单元现在是 time/location/event 标签，没有人物别名和叙述单元，`people` 域永远为空。`addr` 域（`_addr_hits`）除了 `alias`/`location` 标签，还检索每个节点由行政区字典生成的 `address` 单元（`context_units_from_node` 写入，`alias_kind` 为空，按 `unit_type='address'` 过滤）。两路对全部单元打分，不截前 30（其他域仍取前 30），每张照片取最高分，高德与离线来源同一条路径。另有词面信号（`_place_match`）：查询和 `address` 单元文本各自转小写，先去掉一个罗马字后缀（` shi`、`-shi`、`-ku`、` ku`），没有罗马字后缀时去掉空白，再去掉一个中文行政区后缀（特别行政区、自治区、自治州、自治县、街道、省、市、区、县、都、府、道、州、镇、乡，长的优先）。去后缀后不足 2 个字时保留后缀，所以「京都」不会变成「京」。两边都至少 2 个字并且完全相等时，该照片记 1.0；不做子串包含（东京都→东京，可以命中「东京」；京都府→京都，可以命中「京都」；「京都」不会命中「东京都」）。不去变音符，「Kyōto Shi」不能命中「kyoto」。`address` 单元按 `admin_address_texts` 每个节点写多条：country、province、city、district、township 各一条（非空的），place 一条（building > aoi_name > poi_name），最后一条是完整地址 `admin_address_text`，同一节点内文本相同的去重。只存完整地址时短查询会被长地址稀释：真实 text-embedding-v4 下「上海」对京都照片（日本京都府京都市岚山）0.556，反而高于上海照片（上海市虹口区…春满园B区）0.473；拆成层级单元后上海两张照片经「上海市」单元得 0.973，京都照片最高 0.61。向量模型本身认为「东京」与「京都」（0.917）比与「东京都」（0.828）更近，词面信号让东京照片经「东京都」记 1.0，重新排到前面；查「京都」时东京照片只有语义分（约 0.77）。后续要改的点见 [`docs/notes/retrieval-followups.md`](../../../../docs/notes/retrieval-followups.md)。

## File Locations

- `mgx/retrieve/nl.py`
- `mgx/retrieve/baseline.py`
- 测试：`tests/test_retrieve_unit.py`、`tests/test_cross_select.py`

## Dependencies

图节点 payload 里的时间与文本字段要先由 `build_graph_for_run` 写好。没有 `graph.db` 时检索没有记忆节点。
