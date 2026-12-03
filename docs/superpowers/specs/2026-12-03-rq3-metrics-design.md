# RQ3 指标离线计算（G6）

日期：2026-12-03
状态：按此实现

依据 `research/FRAMING.md` 的 RQ3 行与「联想」、`research/DRAFTS.md`「2026-12-03 — RQ3 细化：对比指标 + 图谱自身统计」、`research/IMPLEMENTATION_GAPS.md` 的 G6，以及 `docs/superpowers/specs/2026-12-03-study-platform-fixes-design.md` 的 `in_pool`、环境快照、`baseline_meta`、session `phase`。

这是离线分析，不是问答检索。AGENTS.md 第 5 条只约束问答的两种检索互不读对方的库。本脚本为了算时段和滑窗，可以同时只读同一个 run 的 `graph.db` 与 `baseline.db`。

## 目标

从参与者 session 日志算出 RQ3 的对比指标和图谱联想统计，写成两份 CSV，并在终端打一段描述性汇总。不做 Wilcoxon 或其它检验（那是另一个分析脚本）。

## 不做

- 不改问答、检索、构图、baseline 建库。
- 不改 `mgx/api/study.py`、`mgx/api/app.py`、`mgx/study/store.py`、`mgx/study/export.py`、`mgx/study/rubric.py`、`web/study/admin.*`，也不改知识打分相关文件。
- 不写 `data/study_sessions/`，不调用 `connect_graph_db` / `connect_baseline_db` / `connect_run_db`（这些会给旧库补表补列）。
- 不调用付费接口。不把练习 session 的题放进默认输出。

## 命令

`scripts/analyze_rq3.py`

| 参数 | 含义 |
| --- | --- |
| `--participant <id>` | 可重复。只保留 `session_created.participant_id` 在其中的 session。不传则全部 |
| `--include-practice` | 纳入 `phase == "practice"` 的 session。默认排除 |
| `--codes <csv>` | 题型编码。不传则 `question_type` 为空 |
| `--out-dir <dir>` | 输出目录。默认 `<data-root>/study_exports` |
| `--data-root <dir>` | session 与 run 的根。默认 `mgx.config.DATA_ROOT` |

没有符合条件的题时仍写出只有表头的两份 CSV，退出码 0，汇总里题数为 0。

实现放在 `mgx/study/rq3.py`。模块开头用中文注释写明与研究定义的对应。脚本只负责参数、写文件和打印汇总。

## 输入

session：`store.list_session_ids`、`store.read_events`、`store.fold`。`fold` 不带 `environment`，种子个数从 `session_created.environment.retrieval.seed_count` 读。旧日志没有 `environment` 或没有 `seed_count` 时用 5。值不是非负整数（布尔值不算）时也用 5。

`phase` 用 fold 后的 state。旧日志没有 phase 时为 `null`，**不**当成练习，默认纳入。

一道题要同时有 `question_submitted` 和 `answer_shown` 才进入输出。只有 `ask_failed`、还在 `asking` 的题不进。已出回答之后跳过（`skipped`）或尚未打分（`answered`）都保留，`status` 用 fold 的状态。检索指标照算。分数只在 `status == "submitted"` 且 `ratings` 存在时填写。

每题用 `answer_shown` 的 `slots`、`plan`、`methods.graph`、`methods.baseline`。照片沿用日志里的检索顺序。图谱照片字段：`photo_id`、`expanded`、`in_pool`（可缺）、`via`（`edge`、`from_photo_id`、`weight`）。两边都有 `cited_photo_ids`、`answer`、`error`。照片 id 转成 int。baseline 的 `memory_id` 不参与本题检索集合，检索集合用 `methods.baseline.photos[].photo_id`。

run：`data/runs/<run_id>/graph.db` 与 `baseline.db`。打开方式是 `sqlite3.connect(f"file:{path}?mode=ro", uri=True)`。文件不存在就不打开。同一 run 的时段和滑窗只建一次。

题型 CSV：UTF-8（允许 BOM）。列 `session_id,turn,type`，可选 `coder`。按 `(session_id, turn)` 分组，文件自上而下：

1. 组内有 `coder` 为空（或缺这一列）的行时，取这些行里的第一行的 `type`。
2. 否则取该组在文件中的第一行的 `type`。

不投票、不看第二位编码者。对不上的题 `question_type` 为空。`type` 去掉首尾空白，空白则记空。非空取值只能是 `direct`、`aggregation`、`knowledge`、`other`。其它值直接报错，信息里带文件行号（表头为第 1 行）；非法行即使最后不会被选中也报错。

## 时段

`mgx/mining/segments.py` 的 `auto_segments(graph_conn)`。连接的 `row_factory` 设为 `sqlite3.Row`。返回的每个段用它的 `name` 与 `photo_ids`。一段经历就是一个段，含少于 3 张的段，不再按 `segment_report` 过滤。

无 EXIF（`time.absolute` 解析不出时间，因而 `auto_segments` 未收入）的照片不属于任何段。图里根本没有的照片同样没有段。这两种在引用计数里都算「无 EXIF」，不进时段个数；联想记忆的 `segment` 留空。

## 种子与联想记忆

种子：图谱 `photos` 里 `expanded` 为假的，按列表顺序取前 `seed_count` 张的 `photo_id`。`expanded` 缺失视为非扩展。内部题目记录带 `seeds`，**不写入 CSV**，只供测试核对取法。

联想记忆：`expanded` 为真的图谱照片，一行一张，顺序与日志一致。

来源种子：该照片 `via` 里的 `from_photo_id` 与本题种子集合的交集。转成 int，去掉与自己相同的 id，再丢掉不在种子集合里的 id，按 via 中首次出现的顺序去重。`expand_by_edges` 只从前 `seed_count` 张出发，正常日志里被丢掉的条数是 0。每条 via 只要 `from_photo_id` 指向自己或不在种子集合里，汇总就加 1（同一 id 出现多次各计一次），打印「via 指向非种子」。这个数不进 CSV。

`via` 不是列表、元素不是对象、或缺少 `weight` 的项跳过。

## 线索

边表到五类，固定顺序 `时间、地点、人物、照片描述、物件`：

| 边表 | 类 |
| --- | --- |
| `time_day_edge`、`ai_time_edge` | 时间 |
| `address_edge` | 地点 |
| `person_edge` | 人物 |
| `ai_event_edge`、`environment_edge` | 照片描述 |
| `object_edge` | 物件 |

其它边名不归类。

主线索：`via` 中权重最高那条边的类别。权重并列时取 via 里先出现的那条。该边的类别未知，或没有可用 via 时，主线索为空。`max_weight` 是这些边里的最大权重，四舍五入到 4 位小数；没有则为空。

线索种数：via 中已知类别的个数。`cue_categories` 按上面的固定顺序用 `|` 连接。多线索汇聚：种数 ≥ 2。

开放的线索由 `plan` 决定，不重新检索：

- `mgx.ask.plan.domain_queries(plan)` 的键；
- `plan["time_range"]` 非空（`None`、空字典不算）则加上 `time_range`；
- `plan["people"]` 非空则加上 `people`。

域到边表用 `mgx.ask.graph_retrieve._DOMAIN_EDGES`。`text` 没有边，不开放任何类。`main` 每题都在，所以正常 plan 都会开放「照片描述」。归到五类后去重，按固定顺序用 `|` 写入 `opened_cues`。

`plan` 缺失、不是对象，或缺少 `domain_queries` 所需的键时，`opened_cues` 为空，该题其它列仍输出。

## 分层

同一经历 / 跨经历，对每个来源种子各比一次（段相同或不同；任一方没有段则这次比较为未知）：

- 至少有一次「同段」→ 同一经历（`cross_experience` = 0）。另一些种子没有段也不改变这一点。
- 否则，只要有一次未知 → 空。
- 否则，至少有一个来源种子且全部是「不同段」→ 跨经历（1）。
- 没有来源种子 → 空。空集不做「全都跨经历」。

跨窗：用 `baseline.db` 的 `photo_info` 复原滑窗顺序。每行经 `info_to_memory`（`objects`、`text_blocks` 按 JSON 列表读回），再 `sort_memories`。读行时 `ORDER BY photo_id`，与建库时 `photos ORDER BY id` 的稳定顺序一致。然后用 `iter_windows`。

窗口参数：表 `baseline_meta` 有行则用该行的 `window_size`、`step`，`window_source=meta`。没有库、没有这张表、表是空的、或两个数不是正整数时，用 7 和 2，`window_source=default`。同一题的两份失败标记不影响这个字段，它描述的是库。

有 `photo_info`、且联想照片和每个来源种子都在这张表里时，跨窗当且仅当没有任何一个窗口同时包含它和该来源种子。联想照片或任一来源种子不在 `photo_info` 里，`cross_window` 留空，不把「表里没有」写成跨窗。没有来源种子，或库不存在 / 没有 `photo_info`（无法复原顺序）时同样留空。

纯联想：`in_pool is False`。补位：`in_pool is True`。缺字段或不是布尔 → 空，既不是纯联想也不是补位。

被采用：`photo_id` 在图谱 `cited_photo_ids` 里。缺这一键当空列表。图谱栏 `error` 非空，或该侧方法缺失时，采用留空：失败回答的引用不能当成「没引用」。

独有：滑窗栏没有失败时，`photo_id` 不在 baseline 本题 `photos` 的 id 集合里。滑窗栏 `error` 非空或该侧缺失时，独有留空，不用空的检索列表去猜。

联想独有引用：被采用且独有。任一侧失败导致采用或独有留空时，本题的 `unique_adopted_count`、`has_unique_assoc_cited`、`cross_experience_unique_adopted`、`cross_window_unique_adopted` 都留空。

## 对比指标

引用集合先按 `photo_id` 去重。

| 列 | 定义 |
| --- | --- |
| `graph_cited_segments` / `baseline_cited_segments` | 该侧引用照片落到的不同自动时段个数。没有段的不计入 |
| `graph_cited_no_exif` / `baseline_cited_no_exif` | 该侧引用里没有段的张数 |
| `cited_jaccard` | \|交集\| / \|并集\|，四舍五入到 4 位小数。两边都空时留空（0/0）。任一侧失败时也留空 |
| `only_graph_cited` / `only_baseline_cited` | 只出现在这一侧引用集合里的张数。任一侧失败时留空 |
| `has_unique_assoc_cited` | 能判定时，联想独有引用至少 1 张为 1，否则 0。滑窗或图谱失败时留空 |

## 题目级图谱统计

| 列 | 定义 |
| --- | --- |
| `assoc_count` | 联想记忆张数 |
| `pure_assoc_count` | 其中 `in_pool is False` 的张数 |
| `adopted_count` | 被采用的联想记忆张数（含补位与 `in_pool` 为空）。图谱失败时留空 |
| `unique_count` | 独有的联想记忆张数。滑窗失败时留空 |
| `unique_adopted_count` | 联想独有引用张数。任一侧失败时留空 |
| `cross_experience_unique_adopted` | 联想独有引用里 `cross_experience` 为 1 的张数。标志为空的不加。任一侧失败时整格留空 |
| `cross_window_unique_adopted` | 联想独有引用里 `cross_window` 为 1 的张数。标志为空的不加。任一侧失败时整格留空 |
| `opened_cues` | 见上 |

失败侧的引用时段数和无 EXIF 张数也留空：滑窗失败清空 `baseline_cited_segments`、`baseline_cited_no_exif`；图谱失败清空 `graph_cited_segments`、`graph_cited_no_exif`。另一侧没有失败时，那一侧的引用统计照算。

另外：`graph_answer_chars`、`baseline_answer_chars` 是回答字符串的 `len`（Unicode 码位，用来看 150 字上限）。不是字符串则为 0。`graph_failed`、`baseline_failed`：该侧 `error is not None` 为 1，否则 0；缺这侧方法视为失败。与 `mgx/study/export.py` 的失败判断一致。上面的留空用的就是这个失败标记。

## 输出

目录默认 `data/study_exports/`（已在 `.gitignore`）。UTF-8 带 BOM，`csv` 的 `lineterminator` 为 `\n`。单元格：缺失写空字符串；布尔与 0/1 标志写 `0` 或 `1`，不写 `true`/`false`。

### `rq3_questions.csv`

每题一行，按 `session_id`、`turn` 排序。列顺序：

`session_id`、`participant_id`、`run_id`、`phase`、`turn`、`query_id`、`question`、`status`、`question_type`、`graph_upa`、`graph_upc`、`baseline_upa`、`baseline_upc`、`graph_cited_segments`、`baseline_cited_segments`、`graph_cited_no_exif`、`baseline_cited_no_exif`、`cited_jaccard`、`only_graph_cited`、`only_baseline_cited`、`has_unique_assoc_cited`、`assoc_count`、`pure_assoc_count`、`adopted_count`、`unique_count`、`unique_adopted_count`、`cross_experience_unique_adopted`、`cross_window_unique_adopted`、`opened_cues`、`graph_answer_chars`、`baseline_answer_chars`、`graph_failed`、`baseline_failed`、`window_source`

分数按 `slots` 把 left/right 换到 graph/baseline，算法与 `export._method_scores` 相同。跳过、未提交、没有 ratings：四格都空。

### `rq3_associations.csv`

每张联想记忆一行，题的顺序同上，题内按图谱 `photos` 的出现顺序。列顺序：

`session_id`、`turn`、`photo_id`、`seed_ids`、`main_cue`、`cue_categories`、`multi_cue`、`max_weight`、`in_pool`、`adopted`、`unique`、`cross_experience`、`cross_window`、`segment`

`seed_ids`、`cue_categories` 用 `|` 连接。`segment` 是自动时段名称，没有则为空。

## 汇总

先打印题池总比例，再打印参与者层面。原则是判定不了就留空，并在汇总里写「无法判定 N」；比例的分母只含能判定的条目，为 0 时该项写「—」。

题池：

- 题数，并注明其中跳过的题数。默认排除的练习 session 数。
- 联想发生率：`assoc_count ≥ 1` 的题 / 题数。
- 纯联想占比：`in_pool is False` 的张数 / （纯联想 + 补位）。`in_pool` 为空的张数是无法判定，不进分母。
- 联想采用率：纯联想里被采用的比例，以及补位里被采用的比例。`adopted` 为空的不进该项分母，单独计无法判定。`in_pool` 为空的不进入这两项。
- 联想独有引用：`unique_adopted_count` 能判定的题上的每题平均，以及这些题里至少 1 张的占比。计数留空的题是无法判定，不进平均、也不进占比分母。
- 跨经历占比、跨窗占比：已确认的联想独有引用里，对应标志为 1 的张数 / 标志能判定的张数。标志为空的是无法判定，不进分母。
- 主线索占比：每一类的联想记忆张数 / 全部联想记忆，另报主线索为空的张数。
- 多线索汇聚占比：多线索联想记忆 / 全部联想记忆。再按同一经历、跨经历分开：该层中多线索的张数 / 该层联想记忆张数。`cross_experience` 为空的不放入这两层，括号报经历无法判定的张数。
- 各类线索开放的题占比：`opened_cues` 含该类的题 / 题数。
- via 指向非种子的条数。

参与者层面：先按 `participant_id` 用同一套分母规则算出每人的各比例，以及每人的联想独有引用每题平均。再对每个比例报告参与者间的均值、最小值–最大值，以及有该比例的人数（某人分母为 0 时不进入这一项）。另报参与者数。不做检验。

## 与研究定义不一致或研究文件没写清的选择

1. 两边引用都为空时 Jaccard 留空，不记 1 也不记 0。
2. 没有来源种子时，跨经历与跨窗留空，不把空集的全称判断当成跨经历或跨窗。
3. 有一个来源种子与联想照片同段，就记同一经历，即使其它来源种子没有时段。只有在不存在同段、且至少有一对无法比较时，整张照片才留空。全部能比较且都不相同才记跨经历。
4. 来源种子是 via 与种子集合的交集。指向自己或不在种子集合里的 via 条数记入「via 指向非种子」，不当作来源种子。
5. 主线索权重并列时取 via 中先出现的边。未知边名不归类；最高权重那条若未知，主线索为空，但它的权重仍算进 `max_weight`。
6. 类别输出顺序固定为时间、地点、人物、照片描述、物件，不按 via 或 plan 的出现顺序。
7. 没有 `baseline.db` 或没有 `photo_info` 时跨窗留空，`window_source=default`。库在、但联想照片或来源种子不在 `photo_info` 中时，跨窗也留空。
8. `window_size` 或 `step` 不是正整数时退回 7、2。
9. `phase` 为空的旧 session 默认纳入。
10. 滑窗失败时独有及相关题目计数留空；图谱失败时采用、图谱引用统计，以及两边的 Jaccard 和各自独有张数留空。失败标记与 `error is not None` 一致，缺方法也算失败。
11. 纯联想占比的分母只含 `in_pool` 能判定的联想记忆。采用率的分母再要求 `adopted` 能判定。
12. 跨经历、跨窗占比的分母只含标志能判定的联想独有引用。
13. 汇总先给题池总比例，再给参与者间的均值与范围。检验仍不在这个脚本里。
14. 多线索按同一经历 / 跨经历分开只出现在汇总文字里，不另加 CSV 列。
15. 布尔写 `0`/`1`，三态留空。Jaccard 与权重保留 4 位小数。

## 测试

离线，`MGX_SKIP_EMBEDDING=1`。用 `tmp_path` 建最小的 `nodes` 表、`photo_info`、可选的 `baseline_meta`，以及 session jsonl。不写仓库里的 `data/`。断言读完之后 `sqlite_master` 没有被补上 `baseline_meta` 或其它表。

- 种子：前 5 张非扩展；中间夹着扩展照片不占名额；不足 `seed_count` 则全取；`environment.retrieval.seed_count` 为 2 时只取 2 张；缺省为 5。
- 跨经历：同段、不同段、联想照片或来源种子无 EXIF、一个同段加一个无 EXIF 仍为同一经历、没有来源种子为空。
- 跨窗：默认 7、2 下相邻照片共窗；下标距离 7 的两张不共窗；`baseline_meta` 的 `window_size=3`、`step=1` 让下标 0 与 3 不共窗（默认 7 会共窗）；无 meta 表时 `window_source=default` 且仍按 7、2。没有库、照片不在 `photo_info`、或来源种子不在 `photo_info` 时跨窗为空。
- 纯联想（`in_pool` 假）与补位（真），以及缺字段不算进纯联想数。
- 独有、被采用、两者同时（联想独有引用），以及 `has_unique_assoc_cited`。
- 主线索取最高权重；并列取 via 中先出现的类别；两类即多线索。
- 开放线索：地点、物件、模糊时间、日期范围、人物会打开对应类；`text` 不打开；`main` 打开照片描述；空 plan 为空字符串。
- Jaccard：部分重叠；两边都空时为空；只在一侧的张数。无 EXIF 的引用不进时段数、进 `*_cited_no_exif`。
- 题型：取值只允许 `direct`、`aggregation`、`knowledge`、`other`；空 `coder` 优先于文件里更早的编码者；没有空 `coder` 时用文件中第一行；没有编码的题为空；非法取值报错并带行号。
- 来源种子与种子集合取交集；via 指向种子之外的条数进入汇总。
- 滑窗失败时独有、独有引用计数、Jaccard、只被一侧引用的张数、滑窗引用时段留空。图谱失败时图谱引用时段、采用、以及同样的比较列留空。
- 练习 session 默认不出现，`--include-practice` 后出现。
- 跳过的题仍有一行，四格分数为空，`status=skipped`。未出回答的题没有行。
- 汇总：用一份固定夹具核对题池比例（分母不含无法判定）、无法判定张数、via 指向非种子，以及参与者间均值和范围。
