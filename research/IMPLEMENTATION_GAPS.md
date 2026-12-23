# 实验方案的实现差距（交接给开发 agent）

> 当前约束提示（2026-12-23）：本文件是 2026-12-03 的历史交接记录。当前以 Google Doc、招募海报、`research/EXPERIMENT_PLAN.md`、`research/FRAMING.md` 和 `research/PARTICIPANT_DATA_ARCHIVE.md` 为准。当前实验不做参与者知识打分、研究访谈或录音；RQ3 使用纯日志，RQ4 使用会话外开放编码。早期 G5/G10、知识回放和访谈相关事项不属于当前导出或实验要求。

日期：2026-12-03。方案依据 `research/EXPERIMENT_PLAN.md`（流程）、`research/FRAMING.md`（RQ 与指标）和 `research/DRAFTS.md`「RQ3 细化」（联想指标的完整定义）。每一项开工前按 `AGENTS.md` 先在 `docs/superpowers/specs/` 写 spec。编码约束以 `AGENTS.md` 为准：不加空的 try/except；问答两种检索互不读对方的库（离线分析脚本不受此限）。

## 现状基线

- `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q`：335 passed（2026-12-03，含未提交改动的工作区）。
- 工作区有 26 个未提交改动，其中会影响两种方法的有：`mgx/baseline/topic_extractor.py`、`mgx/mining/agents/ContextualPatternMiningAgent/prompts.py`、`tools.py`、`mgx/mining/knowledge/baseline.py`。冻结前要逐个决定提交还是撤回，见 D4。
- 已有、可直接用：单盲双栏问答、UPA/UPC/偏好、`rule_outcome`、只追加的 session 日志与导出、回放（`mgx/study/`、`web/study/`）。同一参与者可以建多个 session（session_id 带时间戳）。`answer_shown.methods` 存了两栏完整的照片对象，含 `expanded`、`via`、`cited_photo_ids`、`cited_knowledge_ids`。

## 用户决定（2026-12-03）

- D1 不开 OmniQuery 知识合并。保留 `extract_topics` 里强制关闭合并的那行。图谱自己的滑窗知识也已去掉跨窗合并（未提交改动，`mgx/mining/knowledge/baseline.py`），两边对称。论文里写明这是与 OmniQuery 原文的偏离，RQ4 的限制里写明滑窗知识是窗口级、未合并。
- D2 人物边不改，保持现状：只有问题提到人时才沿人物边扩展。
- D3 修改 pattern 挖掘提示词，禁止工程词；必要时加一个过滤改写 agent。见 G11。
- D4 未提交改动已按组提交或撤回，见下文「未提交改动」。

## 先要用户拍板的决定（原始记录）

| 编号 | 问题 | 证据 | 影响 |
| --- | --- | --- | --- |
| D1 | OmniQuery 知识合并是否打开 | 未提交改动在 `extract_topics` 里写死 `config.enable_merge = False`，`ENABLE_MERGE` 默认值也由 true 改为 false。run `5ae021a8` 的 2508 条 omniquery 知识 `stage` 全为 `window`。wiki `systems/omniquery-baseline.md` 仍写 `ENABLE_MERGE=true` | 原方法会合并窗口知识。不合并时 baseline 知识多为单窗口的事件复述，RQ4 的对比会偏向图谱。打开则每位参与者的 baseline 要多跑合并调用 |
| D2 | 人物边是否在问题没提到人时也开放；约束选哪种 | 现状只有 plan 含 `people` 时才沿 `person_edge` 扩展（`mgx/ask/graph_retrieve.py` 的 `graph_domains`、`expand_by_edges(domains=hits.keys())`） | 改的是图谱检索方法，要在试点前定 |
| D3 | pattern 正文里的工程词怎么处理 | run `5ae021a8` 的 75 条 pattern 中 19 条含 `ai_event`、「标签」、`alias` 等词，例如演变知识写「ai_event中学术讲座…各占11.8%」 | 知识打分时参与者看不懂。改挖掘 prompt 并重跑属于方法改动；只在显示时处理则要定规则 |
| D4 | 上面这些未提交改动分别保留还是撤回 | `git status` | 冻结时 commit 必须干净（session 日志会记 `git_dirty`） |

## 差距清单

### P0：正式实验前必须完成

G1–G4 已完成并验收（2026-12-03）：spec `607c5c1`，G1 `db427ab`，G2 `7239135`，G3 `a8c7ff6`，G4 `e968358`。`in_pool` 由 `mgx/retrieve/nl.py` 的 `cross_select_pool` 判定，只写在图谱证据上；参与者视图与页面脚本不含 `in_pool`、`matched_domains`。

**G1 扩展照片补记直接命中（RQ3 纯联想 / 补位）**

- 现状：`expand_by_edges` 给扩展照片写死 `"matched_domains": {}`；`domain_hits` 只存每域计数（`graph_retrieve.py`、`baseline_retrieve.py`）。
- 要做：扩展照片也写 `matched_domains`（它在各字段域里的分数），并加一个布尔 `in_pool`：它是否在交叉选片的候选池里，即被 `main` 命中，或被至少两个其他域命中（`mgx/retrieve/nl.py` 的 `cross_select_photos`）。不改排序、名额和回答。
- 定义细化，写进 spec：「纯联想」按 `in_pool=false` 判定，不按「任一域命中」判定。原因是 `time_range` 会命中范围内所有照片（端到端报告里一次 461 张），有日期范围时所有扩展照片都会被判成补位；地点的字面匹配也不限 30 张。
- 验收：单测覆盖纯联想、补位两种情况；`ask_log.jsonl` 行格式不变。

**G2 参与者页不显示检索照片总数（盲法）**

- 现状：`web/study/participant.js:352` 显示「查看全部检索照片（n）」。图谱栏最多 12 张（8 + 4），滑窗栏最多 8 张，n 会暴露来源。
- 要做：按钮文字去掉 n。回放页保持原样。
- 验收：参与者页任何位置都看不到每栏检索照片数。

**G3 环境快照补全检索常数和 baseline 构建参数**

- 现状：`store.environment_snapshot` 只记 `retrieval_params()`（photo_limit、knowledge_limit、expand_limit、knowledge_min_score）。`SEED_COUNT=5`、`DOMAIN_LIMIT=30`、`ADDRESS_EDGE_MIN_WEIGHT=0.85`、`MGX_ASK_EDGE_MIN_WEIGHT` 都没记。baseline 建库时的 `TOPIC_WINDOW_SIZE`、`TOPIC_WINDOW_STEP`、合并开关没有存在任何地方。
- 要做：把这些常数并入快照。`run_omniquery_baseline` 建库时把窗口与合并配置写进 `baseline.db`（例如一张单行 meta 表），快照读出来。
- 用途：RQ3「跨窗」要按建库时的真实窗口精确复原；冻结核对也要用。

**G4 session 阶段字段（题目来源）**

- 现状：建 session 只有自由文本 `note`；`ratings.csv` 没有 note 列（`mgx/study/export.py` 的 `COLUMNS`）。
- 要做：建 session 时选 `phase`（`practice`、`prompt`、`free`），写进 `session_created`。控制台显示，`ratings.csv` 加 `phase` 列。
- 用途：情境提示题与自由提问分开报告；练习 session 不进分析。

**G5 知识打分（RQ4）**（已完成并验收：`7d8a2e6` spec、`6a0a6ec` 后端、`9e3d6a1` 页面、`e6a8c9a` wiki。日志在 `data/knowledge_sessions/`。OmniQuery 抽样已改为五层（四个时间段 + 无时间，最大余数法分配名额，`sampler=v2`，`c0e837a`）：run `5ae021a8` 有 255/1068 张照片无 EXIF，561 条知识只涉及这类照片，原先被整体排除。符合分第 3 档按用户措辞「有符合的部分，也有不符或说得太满的地方」（`654b423`））

新功能，单独一个 spec。组成：

1. 抽样（如 `mgx/study/knowledge_sample.py`）。每人 12 条 pattern：按 `knowledge_json.source` 的 stable / contextual / evolving 尽量各 4 条，不足时从其余类型补。12 条 omniquery：按 `knowledge_json.memory_ids` 对应照片 `photo_info.exif_time` 的中位时间四等分分层。排除该参与者所有 session 的 `answer_shown.methods.*.cited_knowledge_ids`。抽样种子与结果写进日志。抽样池取决于 D1。
2. 人物命名。抽中的 pattern 里出现的人脸聚类，每个出示几张代表人脸，参与者填称呼或跳过。现状：`context_visual_units` 的人脸行有 `bbox_json`，`image_url` 为空，也没有裁剪接口。需要新增按 bbox 裁剪人脸的媒体接口。
3. 显示替换。把「人物#N」换成称呼，没起称呼的换成「某位常出现的人」。要处理简写，例如「人物#5、#6、#7」里的「#6」。
4. 打分页（如 `/study/k/<id>`）。逐条出示正文，不标来源，随机顺序，符合 1–5。指导语：「这句话说的情况是否符合你的实际。不必核对具体数字，按你记得的情况判断。」
5. 日志与导出。沿用只追加 jsonl 的做法。导出 `knowledge_ratings.csv`：participant_id、knowledge_id、source（pattern / omniquery）、subtype、time_quartile、显示文本、score、rate_ms。
6. 单盲测试：参与者接口的响应里不出现 `pattern`、`omniquery`、`knowledge_type`、`source`。

**G6 RQ3 指标计算脚本**（已完成并验收：`8eaf435` spec、`124df38` 实现、`e93fff4` 修订。修订内容：判定不了的一律留空并单独计数；占比分母只含可判定条目；来源种子与种子集合取交集；汇总加参与者间均值与范围；题型取值统一为 direct / aggregation / knowledge / other）

- 离线脚本（如 `scripts/analyze_rq3.py`），输入导出的 session jsonl 与各 run 目录，输出每题一行的 CSV。
- 时段：`mgx/mining/segments.py` 的 `auto_segments(graph.db)`（读节点 payload 的 `time.absolute`，无 EXIF 的照片不计入，另报张数）。
- 跨窗：用 `baseline.db` 的 `photo_info` 经 `mgx/baseline/memories.py` 的 `info_to_memory`、`sort_memories` 复原时间顺序，按 G3 记录的窗口参数调用 `iter_windows`。
- 线索归类：边表 → 五类上下文。`time_day_edge`、`ai_time_edge` → 时间；`address_edge` → 地点；`person_edge` → 人物；`ai_event_edge`、`environment_edge` → 照片描述；`object_edge` → 物件。主线索取 `via` 中权重最高的一条。开放的线索由 `plan` 决定（`domain_queries`、`time_range`、`people`）。
- 输出列：对比指标（引用时段覆盖、引用 Jaccard、各自独有张数、是否有联想独有引用）与图谱统计（联想记忆数、纯联想数、被采用数、独有数、跨经历数、跨窗数、主线索、线索种数、开放的线索）。按 `research/DRAFTS.md`「RQ3 细化」的定义实现，并在脚本开头注明对应关系。

**G9 问答回放 HTML（离线单文件）**（已完成并验收：`501b188` spec、`b4c3b7c` 实现。复用接口在 `mgx/study/offline_html.py`；真实日志导出待试点时验证）

- 现状：`/study/replay/<id>` 是研究者用的单步事件回放，显示方法名，照片从本地服务 `/media/<run_id>/photo/<id>` 加载，离开服务就看不到图。
- 要做：按参与者导出一个 HTML 文件（如 `scripts/export_study_replay.py --participant <id>`，或控制台按钮），覆盖该参与者的 prompt 与 free session，练习 session 可选。
  - 左侧是问题列表（session、题号、问题、跳过与否）。点开后按参与者当时看到的样子重现两栏：回答按 Markdown 渲染，`[P..]` 芯片可点；默认只显示引用照片，可展开全部检索照片；点缩略图看大图（时间、地点）；下方是当时打的 UPA、UPC、偏好和备注。
  - 参与者版：只有 A/B，数据取 `answer_shown.display` 与 `ratings`。文件全文不得出现 `graph`、`baseline`、`omniquery`、`knowledge_type`、`method`、`expanded`、`via`，与参与者页的单盲测试同口径。
  - 研究者版：另外显示每栏方法、联想记忆及 `via`、知识条目、拆解结果。
  - 照片以压缩后的 JPEG base64 内嵌：缩略图长边约 256，大图长边约 1024。来源用 run 的 `cache/jpeg/`。
  - 复用 `web/vendor` 的 marked、DOMPurify 与 `web/markdown.js`，内联进文件。
- 验收：断网、不开服务时双击能打开；参与者版通过单盲断言；与参与者页同一题的显示一致。

**G10 知识回放 HTML（离线单文件）**（已完成并验收：`178458b` spec、`8425a2e` 实现、`e29da21` wiki。`scripts/export_study_replay.py --kind knowledge`）

- 依赖 G5 的知识打分日志。
- 要做：按参与者导出一个 HTML，按当时的出示顺序列出知识句子（替换后的显示文本）和所打的分。参与者版不显示来源；研究者版另外显示来源、类型（频率 / 条件 / 演变 / OmniQuery）、知识 id、替换前原文、所涉照片的时间。
- 验收：同 G9；参与者版全文不出现 `pattern`、`omniquery`、`source`、`knowledge_type`。

**G11 pattern 正文去工程词（D3）**（已实现并验收代码：`18e491a` spec、`28c20ba` 实现、`e53e5a8` 文档即 G12。run `5ae021a8` 只读检查命中 19/75 条，库未改；要等下次挖掘才生效，真实重跑需调用付费模型，先问用户。半年代号 `2025_H1` 确定性改写为「2025年上半年」已完成并验收：`23e1858`）

- 现状：run `5ae021a8` 的 75 条 pattern 中 19 条含 `ai_event`、「标签」、`alias` 等词。情境 agent 的提示词已禁止「种子」「seed」等内部术语（`ContextualPatternMiningAgent/prompts.py`），稳定与演变 agent 没有同类约束；演变 agent 的输出示例本身就带 `compare_segments(ai_event)`。
- 要做：
  1. 稳定、情境、演变三个 agent 的提示词统一加约束：`title`、`summary` 只用日常说法，不出现字段名、工具名、「标签」「种子」等内部词；数字照留。`evidence` 字段不受限，它不给参与者看。
  2. 必要时加一个改写步骤：对已保存的 pattern 做检查，命中工程词时用文本模型改写 `title`、`summary`，只改措辞，不改结论、数字和人物编号。原文保存在 `knowledge_json`（如 `original_title`、`original_summary`），改写记录可追溯。
- 这是方法改动：每位参与者的挖掘都要在新提示词下跑，试点前完成。
- 验收：在一个已有 run 上重跑挖掘，pattern 正文里工程词的命中数为 0；改写前后的数字一致。

**G12 文档与代码对齐**

- `.claude/wikis/local-memory_graph_experiment/systems/omniquery-baseline.md` 仍写 `ENABLE_MERGE=true`，改为与代码一致（不合并，且强制关闭）。`systems/knowledge-mining.md` 写的「三窗合并」也要删掉。

### P1：试点前完成

**G7 分析脚本（RQ1、RQ2、RQ4）**（已完成并验收：`bb15bbf` spec、`d11c546` 实现。环境有 scipy、pandas、sklearn，无 statsmodels，敏感性模型未运行，待用户决定是否安装）

- 输入：`ratings.csv`、`knowledge_ratings.csv`、题型编码 CSV（session_id、turn、type、coder）。
- 输出：参与者层面平均差、Wilcoxon 符号秩检验、匹配秩二列相关；RQ2 按题型分析并做 Holm 校正；OmniQuery 表 2、表 3 格式的题级表（含 ACC = UPA≥4）；编码者间 κ；跳过与失败计数；回答字数分布（检查 150 字截断）。
- 敏感性分析只用 Python（用户规则，2026-12-03）：`statsmodels` 的 `MixedLM`（参与者随机截距）为主，`OrderedModel` 序数 logit 为稳健性检查。

### P2：试点中需要

**G8 流水线阶段耗时**（已完成并验收：`91df533` spec、`7e9e838` 实现。挖掘整段一条，不拆子步骤；准备统一走 Pipeline 页签）

- 现状：`progress.json` 只有阶段和百分比，不记耗时；各 run 也没有统一的耗时报告。
- 要做：每个阶段记开始、结束时间，写进 run 报告。用于估计每位参与者的准备时间。

## 未提交改动（2026-12-03 盘点，已处理）

处理结果：A1–A3、A4（用户确认用 pro，本机 `.env` 也是 pro）、B 分组提交（`96f79a3`、`bdfa1a9`、`e575769`、`a116d68`、`3aa426e`）；C 已撤回；D 撤回 `.gitignore` 的 `research` 一行，研究档案纳入 git（`68e3f63`）。提交前 `pytest` 335 passed。新 agent 从干净的工作区开始。

| 组 | 文件 | 改了什么 | 建议 |
| --- | --- | --- | --- |
| A1 OmniQuery 不合并 | `mgx/baseline/topic_extractor.py`、`tests/test_omniquery_topic.py` | `ENABLE_MERGE` 默认 false；`extract_topics` 强制 `enable_merge=False`；合并调用抛 `RuntimeError` 时保留原窗口结果 | 保留（与 D1 一致），单独提交 |
| A2 图谱滑窗不合并 | `mgx/mining/knowledge/baseline.py`、`tests/test_mining_baseline_unit.py` | 删掉三窗合并及其提示词，只保留窗口级知识，`merged_knowledge_generated` 恒为 0 | 保留（与 A1 对称），单独提交 |
| A3 情境 pattern agent | `mgx/mining/agents/ContextualPatternMiningAgent/prompts.py`、`tools.py`、`tests/test_pattern_yield.py` | `get_raw_findings` 改为分页，每次最多 8 个 seed，只给精简字段；保存时同名标题去重 | 保留，单独提交。会影响 pattern 产出，正式实验要用这一版 |
| A4 模型配置 | `.env.example` | `ANTHROPIC_DEFAULT_HAIKU_MODEL` 从 `deepseek-v4-flash` 改为 `deepseek-v4-pro` | 确认实际 `.env` 用的是哪个。会影响 pattern agent 的小模型调用，正式实验前要固定 |
| B 文档 | wiki 的 `metadata.yaml`、`overview.md`、`systems/retrieval.md`、`systems/web-api.md`；specs `2026-10-16-photo-qa-chatbot-design.md`、`2026-11-06-ask-sse-progress-design.md`；未跟踪的 `2026-11-06-ask-latency-design.md` 与对应 plan | 补照片问答相关说明、知识检索阈值、SSE 进度与照片说明 | 保留，作为文档提交 |
| C 空白噪声 | `mgx/{api,ask,baseline,graph,media,mining,pipeline,study,vlm}/__init__.py`、`mgx/{media,mining,vlm}/.gitkeep` | 只是空文件多了一个空行 | 撤回 |
| D 忽略研究档案 | `.gitignore` | 新增一行 `research`，`research/` 整个目录不进 git | 待定。若要用 commit 冻结方案，应该纳入 git；若想保持私有，就保留忽略 |

## 不需要改代码的部分

- 题目来源：G4 之前可以先用 `note` 约定。
- 练习：单独一个 session。
- 图谱栏引用照片通常更多：这是方法本身的差别，不处理，作为盲法限制写明，并在访谈 Q7 检查。
- 访谈：录音与转写在系统外进行，访谈时用 G9、G10 的参与者版回放。知情同意书要加录音条款。

## 建议的开发顺序

1. D1–D4 已定（2026-12-03）。
2. 一个 agent 做 G11、G12（去工程词需要重跑挖掘，越早越好）。
3. 一个 agent 做 G1–G4：改动小，集中在 `mgx/ask/`、`mgx/study/`、`mgx/baseline/runner.py`、`web/study/participant.js`。
4. 一个 agent 做 G5 与 G10，单独写 spec（知识打分和它的回放共用同一份日志格式）。
5. 一个 agent 做 G9，可与第 4 步并行。依赖 G4 的 `phase`。
6. 一个 agent 做 G6、G7，可以先用作者本人的试点数据调试。
7. G8 随试点准备一起做。
