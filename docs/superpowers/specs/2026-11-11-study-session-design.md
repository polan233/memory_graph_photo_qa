# 参与者实验：单盲问答打分与 session 日志

日期：2026-11-11
状态：设计已确认，待审阅

## 目标

研究者在本机为每位参与者准备好 run（入库、图谱、两套知识、问答索引），然后把电脑交给参与者。参与者自己提问，每题看到左右两份回答（memory graph 与 OmniQuery baseline 随机左右、隐藏方法名），给两份回答各打 UPA、UPC，再选整体偏好。研究者事后导出打分表和 session 日志，并能在页面上逐步回放整个 session。

评分方法参考 OmniQuery 论文的 Chatbot Arena 式对比：两边各打 UPA、UPC（1–5），胜负按规则由分数算出；本仓额外记录参与者的直接偏好。

## 范围

做：

- 研究者控制台 `/study/admin`：建 session、列表、结束、下载、打开回放
- 参与者页 `/study/s/<session_id>`：说明、提问、单盲双栏、打分、跳过、结束
- 回放页 `/study/replay/<session_id>`，也可拖入导出的 jsonl
- 每个 session 一份只追加的事件日志，状态、打分表、回放都只由它算出
- `ratings.csv` 与全部 session 的 zip 导出
- `ask()` 支持外部指定左右分配，并交出拆解与回答的 prompt、模型原始输出

不做：

- 多轮对话、指代消解
- 改拆解、检索、回答提示词、图谱边、baseline 表
- 第 3 步的检索指标（另写 spec）
- 页面登录或权限。实验在研究者电脑上本地进行，参与者页不提供任何通往调试页或控制台的链接
- 重跑层复现（固定 temperature/seed 重新调用模型）
- 控制台里的统计图表，分析用导出的 CSV

## 1. 流程

研究者：

1. 用现有 Dataset、Pipeline 页签建 run 并跑完流水线，跑 `run_omniquery_baseline.py` 和 `build_ask_index.py`
2. 打开 `/study/admin`，选 run，填参与者编号和备注，建 session
3. 点「打开参与者页」，浏览器全屏后交给参与者
4. 实验结束后回到控制台下载，或打开回放

参与者：

1. 说明页：任务说明与 UPA、UPC、偏好的刻度全文，点「开始」
2. 输入问题并发送。等待期间输入框和按钮禁用，显示「正在检索并生成两份回答…」和已等待秒数
3. 两份回答同时出现，标为「回答 A」（左）和「回答 B」（右）
4. 给 A、B 各选 UPA、UPC，再选「A 更好 / 差不多 / B 更好」，可选填备注。必填项齐了「提交并进入下一题」才可用。提交后本题锁定
5. 或者点「跳过此题」，选原因后确认，本题不计分
6. 回到第 2 步。页面顶部显示「已完成 N 题」，不设题数上限
7. 点「结束实验」并确认，显示感谢页。之后再打开链接只显示「本次实验已结束」

同一时刻最多一道题未完成：有题在等待回答、或已出回答但没提交也没跳过时，不能发新问题。

## 2. 打分刻度

刻度文本放在 `mgx/study/rubric.py`，接口下发给说明页和打分区，建 session 时原样写进日志。

UPA（准确度）：

| 分 | 说明 |
| --- | --- |
| 1 | 完全错误或无效 |
| 2 | 不正确，但提供了一些有助于回答或进一步细化问题的信息 |
| 3 | 部分正确，或只包含部分正确答案（例如问上周吃过的所有饭，只列出了一顿） |
| 4 | 基本正确，但缺少少量细节（例如问坐了几次地铁，漏了一次） |
| 5 | 完全正确 |

附注：回答是否可信、有没有编造，算在准确度里。

UPC（完整性）：

| 分 | 说明 |
| --- | --- |
| 1 | 没有回应问题所问的内容（答非所问，或明明有相关照片却说不知道） |
| 2 | 只回应了一小部分，主要方面或大部分相关记忆缺失 |
| 3 | 回答了主要方面，但明显漏掉其他方面或多项相关记忆 |
| 4 | 基本覆盖，只缺个别次要方面或细节 |
| 5 | 覆盖了问题要求的所有方面和相关记忆，细节具体到问题需要的程度（时间、地点、对应照片） |

附注：打 UPC 时先不管说得对不对，只看该说的有没有说全。以你自己记得的经历为准判断应有哪些内容；照片里确实没有相关内容时，正确地说「没有」或「不确定」算完整。

整体偏好：「整体而言，哪个回答更好？」A 更好 / 差不多 / B 更好。

## 3. 左右随机

session 建立时生成随机整数 `seed`（`secrets.randbelow(2**31)`）并写进日志。第 k 道出了回答的题（从 0 数，失败的提问不占号）：

```python
rng = random.Random(f"{seed}:{k // 2}")
first = "graph" if rng.random() < 0.5 else "baseline"
left = first if k % 2 == 0 else other(first)
```

每两题一组，组内左右相反，组的先后由 seed 决定。每题实际的 `slots` 写进日志。

`ask()` 增加可选参数 `slots: dict[str, str] | None`，为空时用 `assign_slots(query_id)`。`ask_log.jsonl` 的 `slots` 就是参与者看到的分配。

## 4. 单盲

参与者用的接口一律不返回方法名或会暴露方法的字段。单测断言这些响应的 JSON 文本里没有 `graph`、`baseline`、`omniquery`、`knowledge_type`、`method`。

参与者看到的一栏只有：

- `answer`：回答原文，前端按 Markdown 渲染，`[P..]` 为可点芯片，`[K..]` 为灰色不可点芯片
- `photos`：该栏全部检索照片，每张有 `photo_id`、`url`、`time`、`location`、`cited`。`time` 与 `location` 两栏都取 `run.db` 的 `exif_time`、`address_full`，不用各方法自己的字符串。2026-12-03：被回答引用的照片按正文里第一次出现的 `[P<id>]` 排在前面，未引用的保持检索顺序接在后面；引用 id 不在该栏照片里则忽略；回答失败时整栏保持检索顺序。该顺序写入 `answer_shown.display`，`methods` 仍按检索顺序
- `knowledge_count`：只用来判断 `[K..]` 是否合法
- `failed`：该栏出错时为 `true`，`answer` 为空，页面显示「回答生成失败」，不显示异常文本。仍要打分

默认只显示被引用的照片；「查看全部检索照片（n）」展开其余。点缩略图打开大图，显示 `P<id>`、时间、地点。知识条目、命中域、扩展边、分数、耗时都不展示。

两栏在两边都结束后一起返回，不暴露哪边更快。

## 5. 日志

路径 `<DATA_ROOT>/study_sessions/<session_id>.jsonl`，`.gitignore` 加 `data/study_sessions/`。`session_id` 为 `<participant_id>-<YYYYmmdd-HHMMSS>`（本地时间）。`participant_id` 须匹配 `^[A-Za-z0-9_-]{1,32}$`；重名时 409。

每行一个事件，服务端写入：`seq`（从 1 递增）、`ts`（UTC ISO，毫秒）、`type`，其余为内容。同一 session 的追加由进程内每 session 一把锁串行化，写完 `flush` + `fsync`。不重写文件。

| type | 内容 |
| --- | --- |
| `session_created` | `session_id`、`participant_id`、`note`、`run_id`、`seed`、`rubric`（第 2 节全文结构）、`environment` |
| `session_started` | 无 |
| `question_submitted` | `turn`（从 1 递增，每次提问加 1）、`question` |
| `answer_shown` | `turn`、`answer_index`（第 3 节的 k）、`query_id`、`slots`、`plan`、`plan_ms`、`plan_call`、`methods`、`display`、`ask_ms` |
| `ask_failed` | `turn`、`error`（整次 `ask()` 抛出） |
| `ui` | `turn`、`action`（`expand_photos`、`collapse_photos`、`open_photo`、`close_photo`、`click_citation`）、`slot`、`ref`（如 `P12`，没有为 null） |
| `rating_changed` | `turn`、`field`（`upa`、`upc`、`preference`、`comment`）、`slot`（upa/upc 为 `left` 或 `right`，其余为 null）、`value` |
| `turn_submitted` | `turn`、`ratings`、`rate_ms`（从 `answer_shown` 到提交） |
| `turn_skipped` | `turn`、`reason`（`typo`、`unrelated`、`system_error`、`other`）、`note` |
| `session_ended` | `by`（`participant` 或 `admin`） |

`environment`：

- `git_commit`、`git_dirty`（`git status --porcelain` 非空）
- `models`：`plan`（`ask_plan_model()`）、`answer`（`ask_answer_model()`）、`embedding`（`TEXT_EMBED_MODEL`）、`vlm`（`vlm_model()`）、`ocr`（`ocr_model()`）
- `retrieval`：`service.retrieval_params()` 的生效值（`photo_batch_size`、`knowledge_limit`、`expand_limit`、`knowledge_min_score`）
- `run`：`photo_count`，`graph_knowledge`（`akb_knowledge` 按 `knowledge_type` 计数），`baseline_knowledge`（同上），`graph_db_mtime`、`baseline_db_mtime`

`answer_shown.methods` 以方法名为键，每个值是该栏完整结果：`answer`、`model`、`prompt`、`raw_reply`、`photos`（`ask()` 返回的完整照片对象，含 `text`、`time`、`location`、`expanded`、`via`、`matched_domains`、`expand_score`）、`knowledge`（完整条目）、`cited_photo_ids`、`cited_knowledge_ids`、`domain_hits`、`timings`、`error`。

`answer_shown.display` 是这一题返回给参与者页的两栏原文，以 `left`、`right` 为键，回放和恢复都用它。

`plan_call` 为 `{"model", "prompt", "raw"}`，`raw` 是 `invoke_json_with_backoff` 的返回值（解析后的 JSON 或 null）。

`ratings`：`{"left": {"upa": 1-5, "upc": 1-5}, "right": {...}, "preference": "left"|"right"|"tie", "comment": "..."}`。

## 6. `ask()` 的改动

- `mgx/ask/plan.py` 新增 `make_plan_call(question, *, invoke=None) -> tuple[plan, plan_call]`，`make_plan` 改为调用它并只返回 plan
- `answer_question` 的返回再加 `prompt`、`raw_reply`、`model`（`ask_answer_model()`，注入 `generate` 时也照写）
- `ask()` 用 `make_plan_call`，结果顶层多 `plan_call`；接受 `slots`
- `service.retrieval_params() -> dict`，`_retrieve` 改用它
- `log_record` 显式挑字段，`ask_log.jsonl` 行格式不变

## 7. 状态

`fold(events) -> state` 是纯函数：

```
state = {
  session_id, participant_id, run_id, seed, note, created_at,
  status: "created" | "started" | "ended",
  answer_count,          # 已出回答的题数，即下一个 k
  turns: [ {turn, question, status, asked_at, answer_shown, draft, ratings, skip} ]
}
```

turn 的 `status`：`asking`（已提问未出结果）、`answered`（已出回答未提交）、`failed`、`submitted`、`skipped`。`draft` 是按 `rating_changed` 逐条覆盖后的当前值。

服务进程重启时，处于 `asking` 的题再也收不到结果。`fold` 不改它。`view` 与 `questions` 接口发现当前题为 `asking`、且其 `question_submitted` 的 `ts` 早于本进程启动时间时，先追加一条 `ask_failed`（`error` 为 `"server restarted"`），再照常处理。

参与者视图 `participant_view(state)`：

```
{session_id, status, completed, skipped,
 current: null | {turn, question, status, panels: {"A": ..., "B": ...}, draft}}
```

`current` 是最后一个未结束（`asking` 或 `answered`）的题。`panels` 就是 `answer_shown.display` 的 `left`→A、`right`→B。`draft` 里的 `slot` 同样转成 A/B 给前端。`rating`、`submit`、`ui` 接口收到的 `slot` 与 `ratings` 键都是 `A`/`B`，`preference` 取值是 `A`/`B`/`tie`，存盘前转成 `left`/`right`/`tie`。

## 8. 接口

Blueprint `mgx/api/study.py`，在 `create_app` 注册。

参与者（全部单盲）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/study/rubric` | 第 2 节刻度 |
| GET | `/api/study/sessions/<id>/view` | 参与者视图 |
| POST | `/api/study/sessions/<id>/start` | 写 `session_started`，已开始则忽略 |
| POST | `/api/study/sessions/<id>/questions` | `{question}`。空问题 400；未开始、已结束、有未完成题时 409。同步调用 `ask()`，返回新视图 |
| POST | `/api/study/sessions/<id>/ui` | `{turn, action, slot, ref}` |
| POST | `/api/study/sessions/<id>/rating` | `{turn, field, slot, value}`，校验取值 |
| POST | `/api/study/sessions/<id>/submit` | `{turn, ratings}`，`ratings` 不全或非法 400 |
| POST | `/api/study/sessions/<id>/skip` | `{turn, reason, note}` |
| POST | `/api/study/sessions/<id>/finish` | 写 `session_ended(by=participant)` |

`turn` 不是当前题，或当前题状态不允许该操作时 409。session 不存在 404。

研究者：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/study/runs` | 有 `run_manifest.json` 的 run，带 `photo_count`、`ready`（`graph.db` 与 `baseline.db` 都在） |
| GET | `/api/study/sessions` | 列表：id、参与者、run、状态、已完成、跳过、建立时间 |
| POST | `/api/study/sessions` | `{run_id, participant_id, note}`，run 未就绪 400，重名 409，返回 201 和 `session_id` |
| POST | `/api/study/sessions/<id>/end` | `session_ended(by=admin)` |
| GET | `/api/study/sessions/<id>/events` | 全部事件（不单盲，回放用） |
| GET | `/api/study/sessions/<id>/log.jsonl` | 原始文件下载 |
| GET | `/api/study/sessions/<id>/ratings.csv` | 该 session 打分表 |
| GET | `/api/study/export.zip` | `sessions/<id>.jsonl` 全部 + `ratings.csv`（合并） |

页面：`/study/admin`、`/study/s/<id>`、`/study/replay/<id>`、`/study/replay`（只用拖入的文件）。

## 9. 打分表

`ratings.csv`，UTF-8 带 BOM，每个 `submitted` 或 `skipped` 的题一行，按 session、turn 排序。失败的提问不进表，只在日志里。

列：`session_id, participant_id, run_id, turn, question, query_id, status, skip_reason, left_method, graph_upa, graph_upc, baseline_upa, baseline_upc, preference, rule_outcome, graph_failed, baseline_failed, comment, asked_at, submitted_at, rate_ms`

- `preference` 换算成方法：`graph`、`baseline`、`tie`
- `rule_outcome`：两边 UPA 都 ≤ 2 为 `both_bad`；否则 UPA 高者胜；UPA 相同 UPC 高者胜；仍相同为 `tie`。值为 `graph`、`baseline`、`tie`、`both_bad`
- 跳过的行分数、偏好、规则结果为空

## 10. 页面

三个页面放 `web/study/`，各自的 HTML 与 JS，共用 `web/study/study.css`，沿用 `web/style.css` 的颜色变量，复用 `web/vendor` 的 marked、DOMPurify 与 `web/markdown.js`。

参与者页：

- 不显示 run_id、方法名、调试信息
- 双栏等宽；窄屏上下排
- 打分区在两栏下方，A、B 各一组 UPA、UPC 横排单选（1–5，悬停显示该分说明），刻度全文可展开
- 每次选择立即发 `rating`；备注失焦时发
- 展开照片、开关大图、点击引用芯片发 `ui`
- 刷新后从 `view` 恢复：等待中则每 2 秒轮询；已出回答则恢复两栏和草稿分数
- 请求失败（网络或 5xx）在页面顶部提示，不清空已填内容

控制台：建 session 表单（run 下拉只列 ready 的）；session 表格，每行有「参与者页」「回放」「结束」「log.jsonl」「ratings.csv」；顶部「全部导出 zip」。

回放页：

- 左侧事件时间线（`seq`、时间、类型、题号），右侧为选中事件那一刻的状态
- 右侧显示该题问题、左右分配与真实方法名、两栏回答（同参与者看到的渲染）、全部照片（带检索来源）、完整知识条目、可折叠的 `plan`、`plan_call`、每栏 `prompt` 与 `raw_reply`，以及截至该事件的分数草稿；`ui` 事件高亮对应照片或芯片
- 方向键或「上一步/下一步」单步移动
- 拖入 `.jsonl` 时在浏览器内解析，不上传；照片仍从本机 `/media/<run_id>/photo/<id>` 加载

## 11. 文件

- 新增 `mgx/study/__init__.py`
- 新增 `mgx/study/rubric.py`：刻度常量
- 新增 `mgx/study/assign.py`：第 3 节的 `assign_slots(seed, k)`
- 新增 `mgx/study/outcome.py`：`rule_outcome(graph, baseline)`
- 新增 `mgx/study/store.py`：路径、建 session、环境快照、追加与读取事件、`fold`
- 新增 `mgx/study/view.py`：单盲视图与 `display` 构造
- 新增 `mgx/study/export.py`：打分行、CSV、zip
- 新增 `mgx/api/study.py`
- 修改 `mgx/ask/plan.py`、`mgx/ask/answer.py`、`mgx/ask/service.py`、`mgx/api/app.py`、`.gitignore`
- 新增 `web/study/admin.html`、`admin.js`、`participant.html`、`participant.js`、`replay.html`、`replay.js`、`study.css`
- 测试 `tests/test_study_*.py`
- 更新 `.claude/wikis/local-memory_graph_experiment/systems/evaluation-dialogue.md` 与 `AGENTS.md` 的下一步

## 12. 测试

离线，模型调用用桩，复用 `tests/conftest.py` 的 `ask_run`：

- `assign_slots`：同 seed 结果稳定；每组两题左右相反；1000 个 seed 下 k=0 时 graph 在左的比例在 0.45–0.55
- `rule_outcome`：both_bad、UPA 胜、UPA 平 UPC 胜、平局、一边 ≤2 另一边 3
- `ask()`：传入 `slots` 时面板顺序和 `ask_log.jsonl` 的 `slots` 都跟随；结果有 `plan_call`；面板有 `prompt`、`raw_reply`、`model`；`ask_log.jsonl` 行里没有这三个字段
- `fold`：提问→回答→改分→提交、跳过、失败、结束各状态正确；草稿按最后一次覆盖
- API 流程：建 session→start→提问→rating→submit→再提问→skip→finish；各 409、400、404 分支；有未完成题时不能提问
- 单盲：参与者接口每个响应的 JSON 文本不含第 4 节列出的词；两栏的 `time`、`location` 来自 `run.db`
- 导出：CSV 列顺序、BOM、偏好与规则结果换算成方法、跳过行为空分数；zip 内文件名
- 重启恢复：日志里有 `asking` 且早于进程启动时间时，新提问先写 `ask_failed`

页面：启动服务，用真实 run 或桩走一遍参与者流程，确认看不到方法名、刷新可恢复、回放能单步到每次改分。
