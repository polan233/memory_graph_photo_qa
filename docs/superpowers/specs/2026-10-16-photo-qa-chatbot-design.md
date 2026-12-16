# 个人照片知识问答对照（memory graph vs OmniQuery baseline）

日期：2026-10-16
状态：设计已确认；实现计划见 `docs/superpowers/plans/2026-10-16-photo-qa-chatbot.md`

## 目标

一个问题输入，两种记忆方法各自检索、各自作答，左右并排显示回答和相关照片。先把流程搭起来，不做打分和单盲。

- 回答模型：多模态 `qwen3.8-max`（`MGX_ASK_MODEL`，默认取 `MGX_VLM_MODEL`，再默认 `qwen3.8-max`）
- memory graph 变体：只读 `graph.db`，按字段检索照片、多证据交叉、沿图谱边扩展；知识用 `pattern` 和图谱滑窗 `baseline`
- OmniQuery baseline 变体：只读 `baseline.db`，按 `photo_info` 字段检索照片、多证据交叉；知识只用 `omniquery`

## 范围

做：

- 单轮问答。每次提问独立，不带历史
- 两边共用一次查询拆解与检索增强
- 两边各自的字段级照片检索 + 交叉选片；图谱额外做边扩展
- 两边各自的知识检索
- 同一份回答提示词，两边并发生成
- `POST /api/runs/<run_id>/ask` 和 Web 上的 Ask 页
- 每次提问追加 `ask_log.jsonl`，记录左右分配

不做：

- 多轮、指代消解
- 打分、单盲（左右随机和隐藏方法名留接口，不实现）
- 检索性能指标（另写 spec）
- 改已有表的列、改边、改挖掘写入；只新增第 2 节列出的检索用表和 `unit_type`。`retrieve_photos_by_nl` 与 Retrieve 页保持原样
- 跨库读取：图谱变体不读 `baseline.db`，baseline 变体不读 `graph.db`

## 模块

```
mgx/ask/
├── plan.py            # 查询拆解与检索增强（一次 LLM 调用）
├── index.py           # 检索用向量表的建表、按 text_hash 补算、余弦检索（两边共用）
├── select.py          # 交叉选片（两边共用）
├── graph_retrieve.py  # 图谱字段域 + 边扩展 + 图谱知识
├── baseline_retrieve.py # baseline 字段域 + omniquery 知识
├── answer.py          # 回答提示词与多模态调用
├── log.py             # ask_log.jsonl 与 assign_slots
└── service.py         # ask(run_id, question)：拆解 → 两边并发检索与回答 → 日志
scripts/build_ask_index.py  # 预建检索向量
```

`mgx/api/app.py` 加路由；`web/` 加 Ask 页签。不 `from` 任何生产仓或 OmniQuery 仓。

## 数据流

```
question
  → plan（qwen3.8-max，JSON）
  → 并发：
      graph:    字段域 → 交叉选片 → 边扩展 → 知识检索 → answer
      baseline: 字段域 → 交叉选片 →          知识检索 → answer
  → assign_slots → 响应 + ask_log.jsonl
```

## 1. 查询拆解与检索增强（`plan.py`）

一次 `qwen3.8-max` 文本调用，走 `invoke_json_with_backoff`，输出：

```json
{
  "main_query": "完整的检索句",
  "paraphrases": ["说法2", "说法3"],
  "fields": {
    "event": "", "environment": "", "objects": [], "fuzzy_time": "",
    "location": "", "text": ""
  },
  "time_range": {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"},
  "people": []
}
```

- `paraphrases` 2–3 条，用于向量检索的检索增强
- `fields` 按信息提取的字段类型拆分；问题没提到的留空，空字段不检索
- `time_range` 只在问题给出明确年月日或可换算的时间（如「2023 年夏天」）时填；否则为 `null`
- `people` 是人名列表

解析失败（10 次后为 `None`）时退化为 `{"main_query": question, "paraphrases": [], 其余为空}`，并在结果里标 `plan_fallback: true`。

2026-12-03 修订：拆解两边仍只做一次。`ask()` 调用拆解前只读该 run 的 `run.db`（不读 `graph.db` / `baseline.db`），取有效拍摄时间的最早、最晚日期，传给拆解。有效拍摄时间能解析出日历日即可，包括 `YYYY-MM-DD` 和 EXIF 的 `YYYY:MM:DD`。没有 `run.db`、没有照片或没有有效拍摄时间时，范围记为未知，不报错。结果在进程内按该 run 的 `run.db` 缓存；文件的修改时间或大小变了再读。

提示词写明今天和相册拍摄日期范围，并写明：

- 问题没写年份的月份、日期或节日，取相册时间范围内最近的那一次
- 「今年」「去年」「上个月」等相对说法以今天为准
- 问题写明了年份就照写
- 相册范围未知时，没写年份的说法仍按今天换算

模型结果之外有一道确定性兜底。问题原文里没有四位年份（19xx 或 20xx），且拆解出的 `time_range` 与相册范围没有交集时，把起止日期按整年平移，取平移后与相册范围有交集的最近一次。平移后仍无交集则保持原样。`time_range` 为空、相册范围未知，或问题里已经写了四位年份时，不平移。是否平移写入 plan 的 `time_range_shifted`（true/false），随 `ask_log.jsonl` 里的 plan 一起留下。2 月 29 日平移到非闰年时记为 2 月 28 日。

## 2. 检索用向量表（`index.py`）

向量用 `mgx/graph/common.py` 的 `embed_texts`，模型 `TEXT_EMBED_MODEL`。所有向量存在各自的 sqlite 库里，不用 `cache/ask/` 文件。补算时只对库里还没有该 `(text_hash, model)` 向量的文本调用 `embed_texts`，同文本只算一次；按 10 条一批，用 `thread_map` 并发提交。源文本变了 `text_hash` 就变，自动换新向量，不全量重建。

图谱的照片单元仍由现有的 `ensure_context_text_embeddings` 补算；上面的去重与并发规则用于两张新表。

`ensure_ask_index(run_id)` 补齐两个库的全部检索向量，提问时先调一次（已齐时只做查询，不调模型）。`scripts/build_ask_index.py --run-id <id>` 调同一函数，供大 run 在第一次提问前预建。

### graph.db

- 照片字段：在 `context_units_from_node` 里新增两种 `unit_type`，构图时和其他单元一起写入 `context_text_units`，向量照旧进 `context_text_embeddings`：
  - `environment`：节点 `environment`，一条
  - `ocr`：节点 `text_blocks` 每行一条
  
  已建好的老 run 由 `ensure_ask_index` 补写：对没有 `environment`/`ocr` 单元的节点，只插入这两种单元（取 `context_units_from_node` 的结果按 `unit_type` 过滤）。不能调用 `refresh_context_text_units_for_nodes`，它按节点删掉全部单元，会把挖掘阶段写的 `alias` 标签一起删掉。`retrieve_photos_by_nl` 按 `unit_types` 过滤，不受影响。
- 知识：新表

```sql
CREATE TABLE IF NOT EXISTS knowledge_embeddings (
    knowledge_id TEXT NOT NULL,
    model TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (knowledge_id, model)
);
```

  文本是 `title + "\n" + summary`。每条知识每个模型一行；`text_hash` 和当前文本对不上就重算这一行，知识删了就删这一行。DDL 加进 `mgx/graph/schema.py` 的 `_MINING_DDL`。

### baseline.db

- 照片字段：新表

```sql
CREATE TABLE IF NOT EXISTS photo_field_embeddings (
    photo_id INTEGER NOT NULL,
    field TEXT NOT NULL,
    text TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    model TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    PRIMARY KEY (photo_id, field, text_hash, model)
);
CREATE INDEX IF NOT EXISTS idx_pfe_field ON photo_field_embeddings(field);
```

  `field` 取 `caption`、`activity`、`environment`、`object`（每个物体一行）、`fuzzy_time`、`fuzzy_location`、`address_full`、`ocr`（`text_blocks` 每行一行）。照片的某字段文本变了，删掉该照片该字段的旧行再写。
- 知识：同结构的 `knowledge_embeddings` 表。

两张新表的 DDL 加进 `mgx/baseline/store.py` 的 `BASELINE_DDL`，挖掘写入路径不改；向量由 `ensure_ask_index` 补算。

## 3. 字段域

每个非空字段成一个域，返回 `{photo_id: score}`，每域保留前 30 张。baseline 列指 `photo_field_embeddings.field`；`time_range` 直接读 `photo_info.exif_time`。

`main` 域用 `main_query` 和每条 `paraphrases` 分别检索，同一照片取最高分。其他字段域只用拆出来的子查询；`objects` 每个物体词各检索一次，同照片取最高。

| 域 | graph（`graph.db`） | baseline（`baseline.db`） |
| --- | --- | --- |
| `main`（主查询 + 改写，必有） | `ai_semantic/event` 单元与 `alias/event` 标签 | `caption` |
| `event` | `ai_semantic/event` 与 `alias/event` | `activity` |
| `environment` | `environment` 单元 | `environment` |
| `objects` | `object` 单元，每个物体词各自检索，同照片取最高 | `object`，同上 |
| `fuzzy_time` | `ai_semantic/time` 与 `alias/time` | `fuzzy_time` |
| `location` | `location_hits`：address 文本精确命中时返回完整集合，否则用语义前 30 | `address_full` 文本精确命中时返回完整集合；无精确命中时用 `fuzzy_location` 与 `address_full` 的语义前 30 |
| `text` | `ocr` 单元 | `ocr` |
| `time_range` | 复用 `_time_struct_hits`（EXIF） | `photo_info.exif_time` 在范围内，分数 1.0 |
| `people` | `mgx/mining/labels.py` 的 `photo_persons`：人名去空白后等于人脸聚类名（如「人物#1」）时取其照片，分数 1.0；对不上为空 | 无 |

地点只在图谱这边读统一行政区字典；baseline 只用文本，不读 `address_admin_json`。

## 4. 约束感知选片（`select.py`，两边共用）

2026-12-16 修订：Ask 不再复用 Retrieve 页的 `cross_select_photos`；`mgx/retrieve/nl.py` 与 Retrieve 页口径不变。

- 问题带 `time_range` 或 `location` 时，它们是显式约束。只有一个约束时，候选池是该域完整命中集合；两个都有时取交集。范围内照片无需再命中 `main`，范围外的高 `main` 分数照片也不能进入。无交集时照片证据为空。
- 没有这两个显式约束时，候选池是所有域命中照片的并集，单个非 `main` 域命中即可入池。
- 候选集合不按照片数量截断。排序先让每个域的前 2 张优先进入较早批次，再按命中域数、`main` 分数、最高非 `main` 分数和 `photo_id` 排列其余候选。
- `MGX_ASK_PHOTO_BATCH_SIZE` 控制每次回答 Prompt 的照片批大小，默认 96；旧 `MGX_ASK_PHOTO_LIMIT` 作为兼容配置。它不改变完整候选集合。超过一批时全部批次都进入回答流程，再汇总部分结果。

每张照片带 `matched_domains: {domain: score}`。响应和日志另记 `candidate_photo_count`、`prompt_batch_count`、`prompt_batches`，用于核对候选全部入批。

## 5. 图谱边扩展（`graph_retrieve.py`，仅图谱）

种子：交叉选片后前 5 张。只沿与非空字段对应的边表扩展：

| 非空字段 | 边表 | 最小权重 |
| --- | --- | --- |
| `location` | `address_edge` | 0.85 |
| `main`、`event` | `ai_event_edge` | `MGX_ASK_EDGE_MIN_WEIGHT`（默认 0.8） |
| `environment` | `environment_edge` | 同上 |
| `objects` | `object_edge` | 同上 |
| `fuzzy_time` | `ai_time_edge` | 同上 |
| `time_range` | `time_day_edge` | 同上 |
| `people` | `person_edge` | 同上 |

邻居分 = 它与所有种子之间合格边的权重和。排除已选照片；有显式时间、地点时邻居必须满足全部约束交集。新排序的前 5 张种子取前 `MGX_ASK_EXPAND_LIMIT`（默认 4）张；为保留试点前算法的关键证据，再用旧交叉选片的前 5 张种子扩展最多 4 张，两路按 `photo_id` 去重。每张带 `expanded: true` 和 `via: [{edge, from_photo_id, weight}]`。显式约束范围内的照片已完整进入首轮候选，因此不会再靠扩展补入。

每对节点只存一条边（`i < j`），读的时候 `source_node_id` 和 `target_node_id` 两个方向都要查，节点 id 与 photo_id 经 `nodes` 表互转。`person_edge` 按人脸建边，同一对照片可能有多条，取最高权重算一条。

## 6. 知识检索

| 变体 | 读 | `knowledge_type` |
| --- | --- | --- |
| graph | `graph.db` 的 `akb_knowledge` | `pattern`、`baseline` |
| baseline | `baseline.db` 的 `akb_knowledge` | `omniquery` |

向量读各库的 `knowledge_embeddings`（见第 2 节）。`main_query` 和 `paraphrases` 各检索一次，同条知识取最高分，只按这个分数排序。低于 `MGX_ASK_KNOWLEDGE_MIN_SCORE`（默认 0.55）的丢掉，再取前 `MGX_ASK_KNOWLEDGE_LIMIT`（默认 8）条。不按证据照片和选中照片的重叠加分：三类 pattern 的 `knowledge_json` 里没有照片 id，加分只会偏向滑窗知识。

## 7. 回答（`answer.py`）

2026-12-03 修订：作者试点里回答生成只要一两秒，参与者 UPC 偏低，检索到的相关照片也很少被引用。两边仍用同一份提示词，措辞不偏向任何一种检索。篇幅随问题需要：简单的是非或单一事实仍然简短；需要列举时可以逐条列出。全文一般不超过 500 字。

两边同一份中文提示词（`MGX_ASK_ANSWER_MODEL`，默认 `qwen3.8-flash`，关闭思考）。不附带照片图像。候选不超过一批时一次文本调用；超过一批时生成带引用的部分结果，再用一次汇总调用合并所有部分结果与知识，任一批次失败则该栏报错并保留检索证据。批次调用通过 `thread_map` 保序并发，`MGX_ASK_ANSWER_BATCH_CONCURRENCY` 控制每栏 worker 数（默认 2，设 1 为串行）；两栏本身也并发，汇总等待本栏全部批次完成。输入格式：

- 检索分组：按 EXIF 日期、地点、人物、OCR、活动、物体、环境、模糊时段、`main` 和图谱扩展列出照片编号。分组只解释召回原因，不当作事实。
- 照片：完整详情在全部批次中合计只出现一次，每张一行 `[P<photo_id>] 时间 | 地点 | 描述 | 命中域`。图谱读节点 payload：时间 `time.absolute`，地点 `location.full`，描述 `ai_event`；baseline 读 `photo_info`：时间 `exif_time`，地点 `address_full`，描述 `caption`。命中 OCR 域，或问题涉及截图、文字、数字、次数、来源、票据等时，附已有 OCR 的紧凑摘要（最多 500 字符），普通画面问题不展开 OCR。
- 知识：每条一行 `[K<序号>] 标题：摘要`，序号从 1 开始，按检索排序
- 指令：先用一句话直接回答。再把检索结果中与问题相关的记忆尽量说全；问「几次」「哪些」「都有谁」时，逐一列出每一次或每一项，带上时间、地点和照片引用，同一件事发生在不同时间的照片也要考虑进去。每个具体说法后标 `[P照片编号]` 或 `[K知识编号]`。每个编号单独一个方括号，例如 `[P12][P15]`，不要写成 `[P12, P15]`。能用照片佐证的尽量引用照片。与问题无关的照片和知识不写、不引用。证据不足就明说不确定，不编造，不用无关内容凑数。需要列举时可以用简短的条目列表（前端按 Markdown 渲染，见 `web/markdown.js`）。简单问题最多约 500 字；复杂聚合、对比或盘点最多约 1000 字，特别复杂时可略长以保证完整，不要寒暄和收尾总结。

2026-12-03 修订：滑窗回答常把多个编号写进同一个方括号。抽取和芯片都要认 `[P12]`、`[P12][P15]`、`[P12, P15]`、`[P12，P15]`、`[P12、P15]`（逗号、中文逗号、顿号，允许空格），知识编号同样处理。顺序按正文第一次出现，同一编号只留一次。

2026-12-16 修订：照片范围写法 `[P916]-[P922]`（也认 en/em dash、波浪号和「至」）在两个端点都属于本次证据且顺序正序时，展开为范围内实际存在证据的独立 `[P..]`，再进入引用抽取和前端芯片；倒序或端点越界不展开。`raw_reply` 保留模型原文。

2026-12-03 修订：回答里不要出现人脸聚类编号，否则参与者看不懂，也只有图谱栏会出现。提示词要求不写「人物#数字」，提到人时用「一位常一起出现的朋友」「几位同伴」这类说法，照片描述里已有的外貌或关系可以用。模型仍写出来时，生成后替换 `answer`：`人物#N` 写成「一位常一起出现的人」；顿号简写（`人物#4、#5、#6`）和范围（`人物#4 至 #7`）写成「几位常一起出现的人」。括号里的说明留着。没有「人物」前缀的 `#N` 不动。`raw_reply` 保留模型原文。两边同一条规则。

返回 `{"answer": str, "cited_photo_ids": [...], "cited_knowledge_ids": [...]}`。只保留本次传入的照片 id 和知识序号，知识序号换回 `akb_knowledge.id`。`web/markdown.js` 把上述写法渲染成多个 `.cite` 芯片，每个芯片的 `data-ref` 仍是 `P12` 或 `K3`。问答页、参与者页和在线回放都加载这份脚本；离线回放 HTML 在生成时内联同一份 `web/markdown.js`。

界面上的缩略图两边都走 `/media/<run_id>/photo/<id>`（读 `run.db` 只为显示），不算检索读取。

## 8. 接口（`service.py` + `app.py`）

`POST /api/runs/<run_id>/ask`，body `{"question": "..."}`。

```json
{
  "query_id": "uuid",
  "question": "...",
  "plan": {...},
  "panels": [
    {
      "slot": "left",
      "method": "graph",
      "answer": "...",
      "photos": [{"photo_id": 12, "url": "/media/<run_id>/photo/12", "text": "...", "matched_domains": {}, "expanded": false, "via": []}],
      "knowledge": [{"id": "...", "knowledge_type": "pattern", "title": "...", "summary": "...", "score": 0.81}],
      "cited_photo_ids": [], "cited_knowledge_ids": [],
      "domain_hits": {"main": 30, "location": 5},
      "timings": {"retrieve_ms": 0, "answer_ms": 0},
      "error": null
    },
    {"slot": "right", "method": "baseline"}
  ]
}
```

两边用 `mgx/concurrency.py` 的 `thread_map` 并发；SQLite 连接在各自线程内打开和关闭。

`assign_slots(query_id) -> {"left": "graph", "right": "baseline"}`。现在固定，以后改成随机或单盲时只改这个函数。

## 9. 日志（`log.py`）

每次提问往 `data/runs/<run_id>/ask_log.jsonl` 追加一行：`query_id`、`created_at`、`question`、`plan`、`slots`、每个方法的照片 id（含 `expanded`）、知识 id、回答、引用、候选数、批次数、各批照片 id、耗时、错误。用 `open(..., "a")` 追加，不重写文件。

## 10. 界面（`web/`）

新增 Ask 页签：

- 底部固定输入框和发送按钮；发送中禁用
- 上方左右两栏，各显示：方法名（现在显示，以后单盲时隐藏）、回答、照片缩略图网格（扩展照片加「图谱扩展」角标）、可展开的知识列表
- 两栏上方有可折叠的拆解结果，用来调试

纯原生 JS，写进现有 `web/app.js`、`index.html`、`style.css`，不加框架。

## 11. 出错与缺数据

- 缺 `graph.db` 或 `baseline.db`：那一栏 `error` 写原因，照片、知识为空，不调用回答模型；另一栏照常
- 拆解失败：按第 1 节退化
- 回答调用失败：那一栏 `answer` 为空、`error` 写原因，照片和知识照常返回
- 不加额外 try/except；单栏失败只在 `service.py` 的每栏入口捕获一次，避免一栏拖垮另一栏

## 12. 测试与验收

离线单测（`MGX_SKIP_EMBEDDING=1`，模型调用用桩）：

- `plan`：正常 JSON、缺字段、退化
- 字段域：每个域在小库上能命中对应照片；空字段不出域
- 约束选片：单域入池、时间/地点交集、空交集、完整候选与排序；25/49/80 张在多种批大小下不截断
- 分批回答：所有照片恰好入批一次、所有部分结果进入汇总、失败路径、完整集合引用
- 边扩展：只走对应边表、阈值、双向读取、`time_range` 过滤、`via` 内容
- 向量表：首次补算、文本变了重算、已有向量不重复调用 `embed_texts`；老 graph.db 补写 `environment`、`ocr` 单元后 `retrieve_photos_by_nl` 结果不变
- 知识检索：类型过滤（图谱不出现 `omniquery`，baseline 只出现 `omniquery`）、多查询取最高分
- `service.ask`：两栏结构、单栏缺库不影响另一栏、日志追加一行
- 接口：`/api/runs/<run_id>/ask` 返回结构

冒烟：`MGX_SKIP_EMBEDDING=1` 加模型桩跑一遍接口和页面。

端到端（冒烟通过后）：在 run `5ae021a8-b9eb-4eee-b7b0-0b04d66501ff`（1068 张，`graph.db` 有 75 条 pattern、1201 条图谱滑窗知识，`baseline.db` 有 2508 条 omniquery 知识，JPEG 在 run 的 `cache/jpeg/`，不需要外接盘）上：先 `scripts/build_ask_index.py` 预建向量，再用真实 `qwen3.8-max` 和 DashScope 向量问 4 个问题，地点、时间、物体、事件各至少一个。检查两栏都有回答、照片能显示、图谱栏有扩展照片或 `via` 为空的原因可解释、日志行完整。结果写进 `outputs/ask_e2e_report.md`。
