# 照片问答对照

规格：`docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md`。实现计划：`docs/superpowers/plans/2026-10-16-photo-qa-chatbot.md`。端到端记录：`outputs/ask_e2e_report.md`。打分、单盲和检索指标还没做，见 [对照对话与打分](evaluation-dialogue.md)。

## Purpose

一个问题，memory graph 和 OmniQuery baseline 各自检索、各自用 `qwen3.8-flash`（关闭思考，只看照片文字和知识，不附图像）作答，Web 上左右并排。单轮，不带上一问。两边共用一次查询拆解，检索互不读对方的库。

## Components

| 模块 | 作用 |
| --- | --- |
| `make_plan`（`mgx/ask/plan.py:77`） | 一次文本调用，拆成主查询、2–3 条改写、字段子查询、时间范围、人名。解析失败时整句当主查询，`plan_fallback=true` |
| `ensure_ask_index`（`mgx/ask/index.py:140`） | 补检索向量。提问时也会调；大 run 先跑 `scripts/build_ask_index.py` |
| `graph_evidence`（`mgx/ask/graph_retrieve.py:163`） | 只读 `graph.db`：字段域、交叉选片、沿边扩展、`pattern` 与图谱滑窗知识 |
| `baseline_evidence`（`mgx/ask/baseline_retrieve.py:59`） | 只读 `baseline.db`：`photo_info` 字段域、交叉选片、`omniquery` 知识。不沿边扩展，不读行政区字典 |
| `select_photos`（`mgx/ask/select.py:8`） | 包 `cross_select_photos`，`nl_key="main"` |
| `answer_question`（`mgx/ask/answer.py`） | 两边同一份提示词，`qwen3.8-flash` 且关闭思考。按检索域分组，照片详情去重，只送文字不附图像。每批默认 96 张；完整候选超过一批时全部入批并汇总。引用 `[P照片id]`、`[K序号]` |
| `ask`（`mgx/ask/service.py:77`） | 拆解 → 补索引 → 两栏 `thread_map` 并发 → 写日志。唯一的异常捕获在 `_panel`（`:54`） |
| `assign_slots`（`mgx/ask/log.py:12`） | 现在固定左 `graph`、右 `baseline`。以后左右随机或单盲只改这里 |
| `api_ask`（`mgx/api/app.py:317`） | `POST /api/runs/<run_id>/ask`。空问题 400；没有 `run_manifest.json` 则 404；非对象 JSON 当空问题 |

拆解模型：`MGX_ASK_PLAN_MODEL`，默认 `qwen3.6-flash`，关闭思考（`ask_plan_model`，`plan.py`）。回答模型：`MGX_ASK_ANSWER_MODEL`，默认 `qwen3.8-flash`，关闭思考（`ask_answer_model`，`answer.py`）。入库用的 `MGX_VLM_MODEL` 不作用到问答。

默认规模：回答每批照片 96（`MGX_ASK_PHOTO_BATCH_SIZE`，旧 `MGX_ASK_PHOTO_LIMIT` 仍可用）、每栏回答批次并发 2（`MGX_ASK_ANSWER_BATCH_CONCURRENCY`，设 1 串行）、每路扩展最多 4（`MGX_ASK_EXPAND_LIMIT`）、知识最多 8 条（`MGX_ASK_KNOWLEDGE_LIMIT`），余弦低于 0.55（`MGX_ASK_KNOWLEDGE_MIN_SCORE`）的不进入。语义域前 30；精确时间和地点命中保留完整集合。显式时间/地点取约束交集；无显式约束时任一域命中即可入池，候选不按照片数截断。边扩展同时使用新排序与旧交叉选片的前 5 张种子，结果去重。`address_edge` 最小权重 0.85，其余语义边 `MGX_ASK_EDGE_MIN_WEIGHT`（默认 0.8）。

## 检索用的新存储

不改已有列、边和挖掘写入。

- `graph.db`：`context_units_from_node` 增加 `environment`（一条）和 `ocr`（`text_blocks` 每行一条）。老 run 由 `backfill_graph_units`（`index.py:44`）只插入缺的这两种，不调用 `refresh_context_text_units_for_nodes`（那个会按节点删掉全部单元，包括挖掘写的 `alias`）。新表 `knowledge_embeddings`，文本是标题加换行加摘要。
- `baseline.db`：`photo_field_embeddings`（`caption`、`activity`、`environment`、`object`、`fuzzy_time`、`fuzzy_location`、`address_full`、`ocr`）和同结构的 `knowledge_embeddings`。
- 向量按 `(text_hash, model)` 补算。知识行删了或标题摘要都空时才删对应向量；其他类型的向量不动。
- 提问读取的向量矩阵缓存在 run 目录的 `ask_matrices/`，由 `scripts/build_ask_index.py` 预热；库文件的 mtime 或大小变化后重新构建。

字段域：主查询和改写打在图谱的事件单元 / baseline 的 `caption` 上。其余字段各查各的。图谱地点域用 `mgx/ask/graph_retrieve.py` 的 `location_hits`：先用 `_place_match` 比对 address 单元文本，命中的照片记 1.0；都没有命中时，用已经算好的查询向量对 address 单元和 `alias`/`location` 单元做余弦，取前 30。Retrieve 页仍用 `_addr_hits`。baseline 只用 `fuzzy_location` 和 `address_full` 的文本向量。人名只在图谱侧，对上人脸聚类名（如「人物#1」）才命中。

## 回答怎么显示

`web/markdown.js` 的 `renderAnswer`：`marked.parse`（gfm、单换行变 `<br>`）→ DOMPurify。白名单不含 `img`、`script`、`style`、`iframe`；属性只留 `a` 的 `href`，并关掉 `ALLOW_DATA_ATTR`、`ALLOW_ARIA_ATTR`，否则回答里的 `data-ref` 会抢走引用点击。链接加 `target="_blank"` 和 `rel="noopener noreferrer"`。

净化之后再走文本节点，把本栏证据里存在的 `[P12]`、`[K3]` 换成 `span.cite`。`[P01]` 归一成 `P1`。`code`、`pre` 里的不转换。悬停高亮同栏同 `data-ref` 的缩略图或知识条目；点知识引用会展开知识列表再滚过去。库在 `web/vendor/`：marked 18.1.1（文件名带 `.min.js`，内容是未压缩 UMD）、DOMPurify 3.4.17。

## Data Flow

```
question
  → make_plan（qwen3.6-flash，思考关闭）
  → ensure_ask_index
  → 并发 graph_evidence / baseline_evidence
       字段域 → select_photos →（仅图谱）expand_by_edges → search_knowledge
  → 各自 answer_question（照片文字 + 知识文本，不附图像）
  → assign_slots → JSON + ask_log.jsonl
```

日志在 `data/runs/<run_id>/ask_log.jsonl`，一行一次提问：拆解、左右分配、照片 id（含是否扩展）、知识 id、回答、引用、耗时、错误。

## 怎么跑

```bash
python scripts/build_ask_index.py --run-id <run_id>
python scripts/run_server.py --port 5050
```

1068 张的 run `5ae021a8-b9eb-4eee-b7b0-0b04d66501ff` 第一次建索引约 27 分钟（2026-10-17：`graph_knowledge=1276`，`baseline_knowledge=2508`）。再跑一次计数应为 0。然后在 Ask 页签提问，或 `POST /api/runs/<run_id>/ask`，body `{"question": "..."}`。

离线测试：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/test_ask_*.py -q`。夹具在 `tests/conftest.py` 的 `ask_run`。

## 端到端里看到的

四题（东京、2025 年 5 月、咖啡、聚餐）两栏都没有 `error`，拆解都成功，图谱每题都扩展出照片。细节在 `outputs/ask_e2e_report.md`。

- 扩展有时补进同一地点的相邻照片（东京晴空塔、5 月 17 日森林公园），回答因此多写出几处。
- 扩展也会带进无关照片（咖啡题的烧肉菜单、荣誉证书）。回答没引用，但它们占展示位。
- 咖啡题 baseline 选中了咖啡车 538，图谱的选片和扩展都没有。
- 2026-10-17 附图像作答的测量：一次提问大约一到两分钟，拆解 16–20 秒，检索 1.5–10 秒，每栏回答 35–81 秒。这是当时的图像回答耗时，现行路径只看照片文字。
- 拆解温度沿用 `QwenEngine` 的 0.3。同一题问两次，拆解和选片可以不同。同一次提问里两边共用这一次拆解。

## File Locations

- `mgx/ask/`：`plan.py`、`index.py`、`matrix_cache.py`、`warm.py`、`select.py`、`graph_retrieve.py`、`baseline_retrieve.py`、`answer.py`、`log.py`、`service.py`
- `scripts/build_ask_index.py`
- `mgx/api/app.py` 的 `api_ask`
- `web/index.html`、`web/app.js`、`web/markdown.js`、`web/style.css`、`web/vendor/`
- 测试：`tests/test_ask_*.py`

## 还没做

检索性能指标、打分、左右随机和隐藏方法名。做之前先写 spec。不要把 RemiMate 对话页搬进来，也不要为了评测改地点边权重。
