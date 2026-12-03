# Ask 提问进度的实时显示与详细落盘

日期：2026-11-06
状态：设计已确认，待审阅

## 目标

提问仍是单轮、两边并行，检索和回答算法不变。调试时页面用一条步骤条显示走到哪一步；结束后把这次的中间过程和结果追加进 `ask_log.jsonl`。

实时通道只传步骤条能画出来的状态。各域命中、选中照片、知识条目这些中间结果只进日志。

## 范围

做：

- `POST /api/runs/<run_id>/ask/stream`，`text/event-stream`
- Ask 页标题下的五步步骤条
- 检索照片的说明只显示 `P<id>`，时间或地点有值时一并显示
- `ask_log.jsonl` 每行在现有字段上增加 `trace`；入选照片只记检索来源
- 同一套 `ask()` 同时服务原来的 `POST /ask` 和新的流式接口。两条路径都写同样的日志

不做：

- 改拆解、字段检索、交叉选片、边扩展、知识检索、回答提示词、左右分配
- 多轮、打分、单盲
- 把 prompt、向量、图片 data URL 推到页面或写入日志
- 在步骤条上标出哪一侧还在跑
- 增加「完成」一步

## 数据流

```
question
  → 理解问题（make_plan）
  → 构建索引（ensure_ask_index）
  → 准备搜索（embed_unique）
  → 并发：
      graph:    检索知识 → 输出回复
      baseline: 检索知识 → 输出回复
  → 写 ask_log.jsonl
  → result
```

步骤条上的「检索知识」和「输出回复」各只有一格。并发时这一格取两边里更靠前的位置，等慢的一侧做完才前进。

## 1. 步骤条

五步，id 与界面文案固定：

| 顺序 | id | 文案 | 对应的现有工作 |
| --- | --- | --- | --- |
| 1 | `plan` | 理解问题 | `make_plan` |
| 2 | `index` | 构建索引 | `ensure_ask_index`（缺的向量补上，已有的不重算） |
| 3 | `embed` | 准备搜索 | `embed_unique(query_texts(plan))` |
| 4 | `retrieve` | 检索知识 | 一侧的整段检索：字段域、交叉选片、图谱边扩展、知识检索 |
| 5 | `answer` | 输出回复 | 一侧的 `answer_question`，并一直覆盖到日志写完 |

每步状态是 `pending`、`active`、`done` 之一。进行中的快照恰好有一步是 `active`。日志写完之后的最后一张快照五步都是 `done`，没有 `active`。

## 2. 进度取慢的一侧

共享的三步按实际调用顺序前进：开始某步时该步 `active`、前面的步 `done`、后面的步 `pending`。

`embed` 结束后两边进入各自的检索。每一侧有一个位置，从先到后是 `retrieve`、`retrieved`、`answer`、`terminal`：

| 位置 | 何时 |
| --- | --- |
| `retrieve` | 该侧检索已开始，还没结束 |
| `retrieved` | 该侧检索已成功，回答生成还没开始 |
| `answer` | 该侧回答生成已开始，还没结束 |
| `terminal` | 该侧回答已结束，或该侧在进入回答生成之前就失败了 |

失败包括缺 `graph.db` / `baseline.db`，以及该侧检索抛出的异常。这种失败直接记为 `terminal`，不占着「检索知识」。回答模型失败仍算进过 `answer`，结束后是 `terminal`。

步骤条只看还没到 `terminal` 的那些侧，取其中最靠前的位置。有人在 `retrieve`，当前步就是「检索知识」，哪怕另一侧已经在 `answer`。没有人在 `retrieve`、但还有人在 `retrieved` 或 `answer`，当前步就是「输出回复」。已经 `terminal` 的一侧不参与这个比较。

两边都到了 `terminal` 之后，「输出回复」仍保持 `active`，直到 `ask_log.jsonl` 这一行写完，再发出五步全 `done` 的快照。两边都没进入回答生成时也一样：落盘期间「输出回复」为 `active`，落盘后为 `done`。

快照只在内容变化时发出。某一侧先检索完，只要另一侧还在检索，就不新发一张快照。

## 3. SSE

`POST /api/runs/<run_id>/ask/stream`，body 与现有接口相同：`{"question": "..."}`。问题为空返回 400，run 没有 `run_manifest.json` 返回 404。这两种情况在写出流之前用 JSON 返回，不开始 SSE。

响应头：

- `Content-Type: text/event-stream`
- `Cache-Control: no-cache`
- `X-Accel-Buffering: no`

事件之间空一行。`data` 是一行 JSON，不缩进。

`event: status` 的数据只有步骤快照，没有方法名、耗时、命中或照片：

```json
{"steps": [
  {"id": "plan", "label": "理解问题", "state": "done"},
  {"id": "index", "label": "构建索引", "state": "active"},
  {"id": "embed", "label": "准备搜索", "state": "pending"},
  {"id": "retrieve", "label": "检索知识", "state": "pending"},
  {"id": "answer", "label": "输出回复", "state": "pending"}
]}
```

`event: result` 的数据与今天 `POST /ask` 的响应体相同（`query_id`、`created_at`、`question`、`plan`、`plan_ms`、`panels`）。不含 `trace`。

`query_id` 在第一步开始前就生成，所以失败事件里也有它。`event: error` 在 `ask()` 抛出、整次提问没有正常返回时发送：`{"error": "TypeError: ...", "query_id": "..."}`。此时流的 HTTP 状态仍是 200，因为响应头已经发出。单栏错误不走这个事件，仍放在该栏的 `error` 里，最后照常发 `result`。

进度计算放在 `mgx/ask/progress.py` 的纯函数里。`ask()` 在一把锁内更新进度并调用可选的 `on_status(snapshot)`，检索线程里的更新也走这把锁。流式路由把 `ask()` 放在单独线程，`on_status` 把快照放进队列，生成器按顺序写出 SSE。`on_status` 为空时就是原来的同步 `POST /ask`。

## 4. 日志

成功和失败都在离开 `ask()` 前追加一行 `data/runs/<run_id>/ask_log.jsonl`。成功路径写在返回前；异常路径写下已完成的 `trace` 和顶层 `error` 后，把原异常继续抛出。日志自己写失败时不做第二次捕获。仍用追加写，不重写文件。

成功行保留现在的字段：`query_id`、`created_at`、`question`、`plan`、`plan_ms`、`slots`、`panels`。`panels` 里的 `domain_hits` 继续是各域命中张数。新增 `trace`，按完成顺序排列，并发的两侧谁先做完谁先出现。

| step | 字段 |
| --- | --- |
| `plan` | `ms`，完整 `plan`（含 `plan_fallback`） |
| `index` | `ms`，`stats`（`ensure_ask_index` 的返回值；缺的库没有对应键） |
| `embed` | `ms`，`texts`（实际送去嵌入的不重复查询文本，按 `query_texts` 的顺序）。不写向量 |
| `retrieve` | `method`（`graph` 或 `baseline`），`ms`，`domain_scores`，`photos`，`knowledge`，`error` |
| `answer` | `method`，`ms`，`answer`，`cited_photo_ids`，`cited_knowledge_ids`，`error` |

`domain_scores` 是 `{域名: {照片 id: 分数}}`。照片 id 在 JSON 里是字符串。分数保留 4 位小数。这是检索函数里选片前的命中表，不是张数。

`photos` 只记每张入选照片的检索来源：

```json
{"photo_id": 12, "expanded": false, "domains": ["main", "location"], "via": []}
{"photo_id": 4, "expanded": true, "domains": [], "via": [{"edge": "address_edge", "from_photo_id": 1}]}
```

`domains` 是这张照片入选时命中的域名，不含分数。`via` 只用于图谱扩展，每条是边表名和种子照片 id，不含权重。不写 `image_path`、`time`、`location`、`text`、`url`、`expand_score`、`matched_domains`。分数仍只在上面的 `domain_scores`。`panels.photos` 保持现在的 `photo_id` 和 `expanded`。

`knowledge` 保留 `id`、`knowledge_type`、`title`、`summary`、`source`、`score`。

某一侧在回答生成前失败：该侧只有一条 `retrieve`，`error` 写原因，`photos` 和 `knowledge` 为空，没有 `answer` 步。检索成功而回答失败：两条都在，`answer` 步的 `answer` 为空、`error` 写原因。

检索函数可以在内部结果里带上分数表。放进响应和 `panels` 摘要之前拿掉，只留在 `trace` 的 `domain_scores`。

失败行至少有 `query_id`、`created_at`、`question`、`error`、`trace`。已经做完的 `plan` / `plan_ms` 有就写上。没有 `slots` 和 `panels`。

`trace` 不包含模型 prompt、原始拆解文本、向量、图片 data URL。

## 5. 页面

Ask 页 `<h2>` 下面、查询拆解上面，放 `<ol id="askProgress">`。五个 `<li>` 横向排列，中间有连线。窄屏时这一行横向滚动。

颜色只用现有变量：未开始用 `--muted` 和 `--line`，当前步和已完成步用 `--accent`。当前步字重更高。已完成步用实心圆点。不加新字体，不加新色板。

未发送时五步都是未开始。点击发送后先把「理解问题」标为当前，其余未开始，发送按钮照旧禁用；之后每张 `status` 快照整列替换。收到 `result` 之前，两栏留空，不再写「检索中…」。收到 `result` 后，查询拆解、回答、知识列表和引用高亮与现在相同。

照片说明只留编号，写成 `P12`，与回答里的 `[P12]` 对应。`time`、`location` 非空时再显示这两项，空的不占位。不显示描述、命中域、扩展边、分数，也不再用虚线框标出扩展照片。时间用检索结果里已有的字符串：图谱是 `time.absolute`，baseline 是 `exif_time`。地点同样用已有字符串：图谱是 `location.full`，baseline 是 `address_full`。

浏览器用 `fetch` 读响应流并按空行拆 SSE。不用 `EventSource`，因为问题在 POST body 里。流中断或 `error` 事件：左栏显示错误文本，右栏清空，步骤条停在最后一张快照。

## 6. 出错

- 单栏失败仍只在 `service.py` 每栏入口捕获一次，不拖垮另一栏，也不变成 SSE 的 `error` 事件
- 整次 `ask()` 失败：先落盘已有 `trace`，再抛出。流式接口把它写成 `error` 事件；`POST /ask` 仍是失败响应，磁盘上已经有这一行
- 拆解解析失败的现有退化不变，这不算整次失败

## 7. 测试

离线单测，模型调用用桩：

- 进度函数：一张快照恰好一个 `active`，或最终全是 `done`；快照里没有方法名。一侧检索结束后另一侧仍在检索时，当前步仍是「检索知识」。一侧已在回答、另一侧还在检索时，当前步仍是「检索知识」。一侧检索前失败后，当前步跟着另一侧。连续相同的快照不重复发出
- `ask()`：成功行含 `trace` 的 plan、index stats、embed 文本、两侧 `domain_scores`、照片检索来源、知识标题和回答。照片对象只有 `photo_id`、`expanded`、`domains`、`via`，`via` 不含权重。`panels.domain_hits` 仍是张数，`panels.photos` 仍是 `photo_id` 和 `expanded`。响应体没有 `domain_scores`。缺 baseline 库时，该侧 trace 只有带 `error` 的 `retrieve`，没有 `answer`。`ask()` 在拆解之后抛错时，日志有一行 `error` 和已完成的 `trace`，且异常继续抛出
- 流式接口：400 和 404 在流开始前返回 JSON。桩跑通时，事件顺序是若干 `status`、最后 `result`；中间存在一张「检索知识」为 `active` 的快照，且在两侧检索都结束之前不会出现「输出回复」为 `active`。`result` 的两栏与 `POST /ask` 一致。日志行已经写入

页面：重启服务后，在 Ask 页发送一个由桩或真实索引都能返回的问题，确认步骤条按五步前进，步骤条上不出现方法名。结束后两栏仍画出回答和照片。照片说明只有 `P<id>`，有时间或地点时才带上对应文字，不出现命中域或扩展边。左右栏的方法名保持现在的显示。

实现时同步更新 `.claude/wikis/local-memory_graph_experiment/traces/ask-question.md` 里的接口和日志描述。

## 8. 文件

- 新增 `mgx/ask/progress.py`：内部位置到步骤快照
- `mgx/ask/service.py`：发进度、收集 `trace`、成功和失败都落盘
- `mgx/ask/log.py`：成功行写入 `trace`
- `mgx/ask/graph_retrieve.py`、`mgx/ask/baseline_retrieve.py`：把选片前的分数字典交出来，由 service 从对外结果里去掉
- `mgx/api/app.py`：流式路由
- `web/index.html`、`web/app.js`、`web/style.css`：步骤条和 SSE 读取
- `tests/test_ask_service.py`、`tests/test_ask_api.py`，以及进度函数的新测试
