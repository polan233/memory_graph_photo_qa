# 实验平台四项小改动（G1–G4）

日期：2026-12-03
状态：设计已确认，按此实现

依据 `research/IMPLEMENTATION_GAPS.md` 的 G1–G4，以及已有设计 `docs/superpowers/specs/2026-11-11-study-session-design.md`、`docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md`。不改排序、名额、回答，不改 `mgx/baseline/topic_extractor.py` 的行为，不改 `ask_log.jsonl` 的行格式。

## 目标

正式实验前补四件记录与盲法上的缺口：

1. 图谱扩展照片能区分「纯联想」和「没排进名额的补位」。
2. 参与者页不再用每栏检索照片张数暴露方法（图谱最多 12 张，滑窗最多 8 张）。
3. session 环境快照记下检索常数，以及 OmniQuery baseline 建库时真正生效的窗口与合并配置。
4. 建 session 时标明题目来源阶段，导出的打分表能按阶段拆开。

## 不做

- 不改交叉选片的排序、`photo_limit`、`expand_limit`、回答提示词。
- 不给 baseline 检索加边扩展，也不给 baseline 照片加 `in_pool`。
- 不改 `log_record` 的字段。研究用的完整照片对象仍在 session 日志的 `answer_shown.methods` 里。
- 不改回放页。
- 不改 `extract_topics`（它继续在入口把 `enable_merge` 置为 `False`）。
- 参与者接口不增加 `phase`，也不增加 `in_pool`、`matched_domains`。

## G1 扩展照片的直接命中

`graph_evidence` 在拼好选中照片和 `expand_by_edges` 的结果之后，给**每一张**图谱照片写两个字段。`expand_by_edges` 本身仍只负责邻居和 `via`，不读域分数。

`matched_domains`：这张照片在 `graph_domains` 返回的各个 hits 里的分数，四舍五入到 4 位小数。只保留它实际出现的域。算法与 `mgx/ask/select.py` 的 `select_photos` 相同，抽成 `domain_scores(domain_hits, photo_id)`，两边共用。hits 里有 `time_range`、`people` 时也算，不是只算嵌入字段域。选中照片原来就有这份字典，重算结果相同。

`in_pool`：布尔值。照片是否在交叉选片的**候选池**里，而不是是否被 `limit` 截断后选中。池的定义与 `mgx/retrieve/nl.py` 的 `cross_select_photos` 一致，抽成共用函数 `cross_select_pool(domain_hits, *, nl_key)`：

- 被 `nl_key` 对应的域命中，或
- 被至少两个**其他**域命中。

图谱调用时 `nl_key="main"`。`cross_select_photos` 改为先取这个池再排序、截断，排序键不变。

因此：

| 照片 | `in_pool` |
| --- | --- |
| 交叉选片选中的 | 恒为 `true`（它们是池的前 `photo_limit` 张） |
| 扩展出来、在池里但没排进名额 | `true`，记为补位 |
| 扩展出来、不在池里 | `false`，记为纯联想 |

只被一个非 `main` 域命中（例如只有 `time_range`，或只有地点字面匹配）不算进池。`time_range` 会命中范围内全部照片，不能用「任一域命中」判断补位。

`ask_log.jsonl` 仍只记 `photo_id` 与 `expanded`（`mgx/ask/log.py` 的 `log_record`）。`in_pool` 和补全后的 `matched_domains` 留在 `ask()` 的图谱照片对象上，从而进入 `answer_shown.methods.graph.photos`。`build_display` 继续只输出 `photo_id`、`url`、`time`、`location`、`cited`，参与者响应里不出现这两个字段。

## G2 参与者页不显示每栏张数

`web/study/participant.js` 里展开按钮的文字改为「查看全部检索照片」。收起仍是「只看引用的照片」。参与者页其他位置也不显示每栏检索照片数（`participant.html` 无张数；「已完成 N 题」是题数，保留）。回放页 `web/study/replay.js` 不改。控制台 run 下拉框的照片总数是 run 规模，不是每栏检索张数，不改。

## G3 环境快照与 baseline 建库参数

`environment_snapshot` 的 `retrieval` 在 `retrieval_params()` 之外增加当时进程里的常数（读模块常量与环境变量，不写死数字）：

| 字段 | 来源 | 默认 |
| --- | --- | --- |
| `seed_count` | `mgx.ask.graph_retrieve.SEED_COUNT` | 5 |
| `domain_limit.graph` | `mgx.ask.graph_retrieve.DOMAIN_LIMIT` | 30 |
| `domain_limit.baseline` | `mgx.ask.baseline_retrieve.DOMAIN_LIMIT` | 30 |
| `address_edge_min_weight` | `ADDRESS_EDGE_MIN_WEIGHT` | 0.85 |
| `edge_min_weight` | 非地点边的生效阈值，即 `MGX_ASK_EDGE_MIN_WEIGHT`，缺省 0.8 | 0.8 |

`edge_min_weight` 与 `expand_by_edges` 用同一个函数，避免默认值分叉。地点边仍单独用 `address_edge_min_weight`，不把 0.85 写进 `edge_min_weight`。

示例（默认环境，且 baseline 库没有 meta 行）：

```json
{
  "retrieval": {
    "photo_limit": 8,
    "knowledge_limit": 8,
    "expand_limit": 4,
    "knowledge_min_score": 0.55,
    "seed_count": 5,
    "domain_limit": {"graph": 30, "baseline": 30},
    "address_edge_min_weight": 0.85,
    "edge_min_weight": 0.8
  },
  "baseline_meta": null
}
```

OmniQuery 建库时，`run_omniquery_baseline` 向 `baseline.db` 写入单行表 `baseline_meta`（建在 `BASELINE_DDL` 里）。列：

| 列 | 含义 |
| --- | --- |
| `id` | 固定 1，`CHECK (id = 1)`，保证一行 |
| `window_size` | `TopicExtractorConfig.window_size`（`TOPIC_WINDOW_SIZE`，默认 7） |
| `step` | `TopicExtractorConfig.step`（`TOPIC_WINDOW_STEP`，默认 2） |
| `enable_merge` | 0/1。实际生效值：传给 `extract_topics` 的那份 config 在调用返回后的 `enable_merge`。该函数会把它强制为 `False`，所以落库为 0，不记环境变量 `ENABLE_MERGE` 的原值 |
| `merge_size` | `MERGE_SIZE`，默认 4 |
| `merge_step` | `MERGE_STEP`，默认 2 |
| `text_model` | `mgx.llm.topic_text_model()`（`TOPIC_TEXT_MODEL`，默认 `qwen3.8-max`）。这是建库脚本用来构造文本引擎的名字；测试注入的 `invoke_text` 不另记 |
| `built_at` | 写入时的 UTC ISO 时间，毫秒 |
| `photo_count` | 本次写入 `photo_info` 的张数（含 `--limit`） |

`info_only` 不调用 `extract_topics`，但仍写这一行：窗口、步长、合并窗口参数取当时的 `TopicExtractorConfig`，`enable_merge` 按同一条强制写成 0（提取被跳过，合并不会发生）。不改 `topic_extractor.py`。

快照用只读 SQL 读这张表，不调用 `connect_baseline_db`（避免读快照时给旧库建出空表）。没有 `baseline.db`、没有该表、或表存在但没有行，都记 `baseline_meta: null`。有行时把 `enable_merge` 读成布尔值，其余列原样放进字典。旧库因此兼容。

## G4 session 阶段

建 session 必须带 `phase`，取值只能是 `practice`、`prompt`、`free`。写入 `session_created.phase`。`create_session` 校验；非法、缺失或非字符串由 `POST /api/study/sessions` 返回 400。

`fold` 后的 state 带 `phase`。旧日志的 `session_created` 没有该键时为 `null`。

控制台建 session 表单增加必选下拉（练习 / 情境提示 / 自由提问）。session 列表增加阶段列；`null` 显示为「—」。列表接口返回 `phase`。参与者用的 `participant_view` 不返回 `phase`。

`ratings.csv` 的列在 `run_id` 之后插入 `phase`，其余列顺序不变。没有 phase 的旧日志这一列为空。

## 兼容

- 已有 `ask_log.jsonl` 行不用迁移。新的图谱照片多了字段，日志行仍只有 `photo_id`、`expanded`。
- 已有 `baseline.db` 不补写 meta。快照读到缺表即为 null。
- 已有 session 日志不补 phase。折状态为 null，CSV 为空单元格。
- `build_display` 的照片字段集合不变。单盲测试继续禁止响应正文出现 `graph`、`baseline`、`omniquery`、`knowledge_type`、`method`，并额外确认没有 `in_pool`、`matched_domains`。

## 测试

离线，`MGX_SKIP_EMBEDDING=1`，复用 `tests/conftest.py` 的夹具。不调用付费模型。

- G1：同一问里同时有纯联想（扩展且 `in_pool` 为 false）和补位（扩展且 `in_pool` 为 true）；选中照片 `in_pool` 全为 true；扩展照片的 `matched_domains` 等于它在各 hits 中的分数；`log_record` 的照片仍只有 `photo_id` 与 `expanded`。`cross_select_pool` 与原池规则一致（单测已有的选片排序不改）。
- G2：`web/study/participant.js` 含「查看全部检索照片」，不含 `photos.length`，也不含「查看全部检索照片（」。
- G3：快照含上表新字段；`run_omniquery_baseline` 在 `ENABLE_MERGE=true` 时仍把 `enable_merge` 写成 false；`info_only` 也写 meta；删掉表之后快照为 null。
- G4：非法 phase 400；`session_created` 与 fold 带上所选 phase；旧事件 fold 为 null；CSV 表头在 `run_id` 后是 `phase`。
- 既有单盲测试保持通过。
