# 知识挖掘

## Purpose

在已有 `graph.db` 上做巩固、三阶段 pattern，以及图谱方法自己的滑窗知识。结果写入 `graph.db` 的 `akb_knowledge`。这不是 OmniQuery baseline。

## Components

`run_mining`（`mgx/mining/orchestrator.py:37`）顺序：

1. `sync_face_units`
2. `generate_tags`（`mgx/mining/tagging.py`）：每张照片重写 `context_text_units` 里 `unit_type='alias'` 的行，`alias_kind` 只有 `time`、`location`、`event`
3. `ensure_context_text_embeddings`：补齐 `context_text_embeddings`，否则合并找不到候选
4. `run_full_consolidation`：人脸聚类、VLM 物体文本聚类、三类标签合并
5. `segment_report`（`mgx/mining/segments.py`）：Evolving 自动时段的模式、时段数、可对比段数，写进结果的 `segments`
6. `run_triple_pattern_mining`（`mgx/mining/triple.py:36`）：Stable → Contextual（per-seed 再 synthesis）→ Evolving → PatternConsolidation。行 `knowledge_type='pattern'`，`knowledge_json.source` 区分来源。合并之后对命中工程词的 pattern 做正文改写（见下文）
7. `run_baseline_knowledge_mining`（`mgx/mining/knowledge/baseline.py`）：窗口大小 10、重叠 2，只保留窗口级知识，不跨窗合并，`merged_knowledge_generated` 恒为 0。文本模型 `TOPIC_TEXT_MODEL`（默认 `qwen3.8-max`；`qwen3-max` 在本账号返回 404）。行 `knowledge_type='baseline'`

Pattern agent 走 claude-agent-sdk，环境变量把 Anthropic 兼容接口指到 DeepSeek，本机需要 `claude`。

实验没有人工输入，没有人工别名，也没有叙述。原来处理人工别名的链路改成处理模型字段产出的标签。

### 标签

| `alias_kind` | 输入 | 产出 |
| --- | --- | --- |
| `time` | `fuzzy_time` | 按 `,，、;；` 拆成短词，不调模型 |
| `location` | `environment` + `fuzzy_location` | 1–3 个地点标签 |
| `event` | `activity` + `caption`（即 `ai_event`），`all_text` 作参考 | 1–3 个事件标签 |

`location` 与 `event` 是同一次文本调用，模型 `MGX_VLM_MODEL`，不传图片，走 `invoke_json_with_backoff`。结果缓存在 `cache/tags/<photo_id>.json`，缓存里同时存四个输入字段，输入变了就重新打标签。回复里缺 `location` 或 `event` 任一个键都算失败。10 次都失败时这张照片本次只有 `time` 标签，不写缓存，下次挖掘重试。OCR 文字只帮模型认场所和活动，不单独成标签。

合并：同 kind 内 embedding 相似度高于 0.80 的标签作为候选，LLM 确认后写入 `consolidated_entities`。人脸聚类按照片数从多到少命名「人物#1」「人物#2」……；没有人物别名，读人物的地方都读人脸聚类。

### 计数与维度

`mgx/mining/labels.py` 的 `photo_tags` 把原始标签映射到合并后的规范名，没合并的用原文；`photo_persons` 读人脸聚类。种子、Stable 扫描、`cross_analyze` 都用规范名计数。

- 种子：人脸聚类和 time/location/event 标签是一级种子，物体聚类是二级种子。覆盖照片比例超过 `max_seed_coverage_ratio`（和二级种子同一个比例）的标签不做种子；照片群种子两两配对时也跳过这类标签和实体
- Stable：时间、地点、活动扫描读标签分布，活动聚类对 `event` 标签做 embedding。`cross_analyze` 的 `location_ai_type` 读 `location` 标签，`event` 读 `event` 标签，`person` 读人脸聚类，新增 `fuzzy_time` 读 `time` 标签
- Evolving：`location_alias` 读 `location` 标签，`ai_event` 读 `event` 标签，新增 `fuzzy_time` 读 `time` 标签
- `narration` 维度、它的必查项和单照片叙述种子都已去掉

### Evolving 时段

时段不来自标签，`list_time_segments` 返回按 EXIF 自动切出的时段（`auto_segments`），保留原有的年、月、半年、相邻月对比。按 EXIF 时间排序，算相邻照片的间隔并取对数；某个间隔大于前后各 `EVOLVING_SEGMENT_WINDOW`（默认 5）个间隔的对数均值对应间隔的 `EVOLVING_SEGMENT_RATIO`（默认 10）倍时断开。小于 `EVOLVING_SEGMENT_MIN_HOURS`（默认 6）不断开，大于 `EVOLVING_SEGMENT_MAX_HOURS`（默认 168）一定断开。间隔少于 30 个时不做自适应，固定按 48 小时断开。时段名是日期范围加照片最多的高德城市，同名加「#2」。少于 3 张的时段丢弃。

### 图谱滑窗知识

每张照片的文本含时间、地点、`ai_event`、`environment`、`objects`、`all_text`（`ocr:` 行）和三类标签，没有人物别名行和叙述行。窗口之间不合并。

### pattern 正文

稳定、情境、演变三个 agent 的 `title` 和 `summary` 给参与者看，提示词要求用日常说法，不写字段名、工具名、维度名，也不写「标签」「种子」「seed」「维度」。半年代号写成「2025年上半年」，不写 `2025_H1`。数字和「人物#N」保留。`evidence` 可以写工具名。

`rewrite_pattern_text`（`mgx/mining/knowledge/plain_text.py`）在三阶段和 PatternConsolidation 之后运行。只处理 `knowledge_type='pattern'`。先把整词 `YYYY_H1` / `YYYY_H2` 换成「YYYY年上半年 / 下半年」，不调用模型；再发生替换就把替换前的列值写入 `original_title`、`original_summary`。然后才看词表。命中时用 `TOPIC_TEXT_MODEL` 经 `invoke_json_with_backoff` 改写这两列，只改措辞，数字检查以半年代号替换后的文本为准。模型没接受时，半年代号替换仍然留下，并记 `plain_rewrite_failed: true`。已有的 `title_embedding_json`、`summary_embedding_json` 和 `knowledge_embeddings` 在正文变化后按新文本重写；原来为空的不新建。滑窗知识和 OmniQuery 知识不进这一步。

只读检查：`python scripts/check_pattern_text.py --run-id <id>`。

## Data Flow

```
graph.db
  → 标签写入 context_text_units（cache/tags/）并补 embedding
  → consolidation（改实体表）
  → 四个 pattern agent 追加 akb_knowledge
  → 命中工程词的 pattern 改写 title、summary
  → 滑窗 baseline 再追加 akb_knowledge
  → data/runs/<run_id>/reports/mining.json
```

## Error Handling

三阶段各自捕获异常并记日志。改写按条回退不合格的正文，不删除 pattern；`knowledge_json` 不是合法 JSON 时整批改写不提交，异常向上抛。`run_baseline_knowledge_mining` 抛错时 orchestrator 捕获，返回 `baseline.error`，不抹掉已经写入的 pattern。

## File Locations

- `mgx/mining/orchestrator.py`
- `mgx/mining/tagging.py`、`mgx/mining/labels.py`、`mgx/mining/segments.py`
- `mgx/mining/triple.py`
- `mgx/mining/knowledge/baseline.py`、`mgx/mining/knowledge/plain_text.py`
- `scripts/check_pattern_text.py`
- `mgx/mining/agents/` 下 Stable、Contextual、Evolving、PatternConsolidation
- `mgx/mining/consolidation/`
- 测试：`tests/test_mining_orchestration_unit.py`、`tests/test_mining_baseline_unit.py`、`tests/test_mining_consolidation.py`、`tests/test_mining_tagging.py`、`tests/test_mining_labels.py`、`tests/test_mining_seeds.py`、`tests/test_mining_segments.py`、`tests/test_stable_tools_tags.py`、`tests/test_evolving_tools_tags.py`、`tests/test_pattern_plain_text.py`

## Configuration

- `DASHSCOPE_API_KEY`：打标签、滑窗知识与部分文本调用
- `MGX_VLM_MODEL`（默认 `qwen3.8-max`）：打标签的文本调用
- `TOPIC_TEXT_MODEL`（默认 `qwen3.8-max`；`qwen3-max` 在本账号返回 404）：图谱滑窗知识，以及 pattern 正文改写
- `MGX_CONCURRENCY`（默认 8）：打标签按照片并发，图谱滑窗知识的每窗口调用并发。读库（节点、窗口文本）和 `DELETE`/`INSERT` 都在调用线程，按 `photo_id`、窗口顺序写。pattern 正文改写在调用线程里逐条进行
- `EVOLVING_SEGMENT_WINDOW=5`、`EVOLVING_SEGMENT_RATIO=10`、`EVOLVING_SEGMENT_MIN_HOURS=6`、`EVOLVING_SEGMENT_MAX_HOURS=168`：自动时段
- `ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_MODEL`（默认 `deepseek-v4-pro`）
