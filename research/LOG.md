# 探究日志

只追加。实质性探究记一条；一句能答完的事实不记。

## 2026-12-03 — 对照 OmniQuery 评测，起草记忆图谱实验方案

- **问题**：怎样用可行的用户实验检验本仓的贡献：多线索记忆图谱比 OmniQuery 的时间滑窗更能聚合不相邻的记忆片段，并得到更准确、更完整的个人知识回答。
- **做法**：读本仓问答与 study 规格、图谱检索与知识类型、OmniQuery 论文第 7–8 节的评测设计与数字。方案写入 `research/DRAFTS.md`，未写入 `PURPOSE.md` / `FRAMING.md`。
- **证据**：
  - OmniQuery 用户评测：10 人、137 题、参与者盲、左右随机；UPA/UPC 1–5；准确 = UPA≥4；两边 UPA 都 ≤2 为 both bad，否则比 UPA 再比 UPC。全文准确率 71.5% 对 43.1%；直接内容题 baseline 已有 62.5%，差距主要在情境过滤与混合题（69.0% 对 38.9%）。来源：https://ar5iv.labs.arxiv.org/html/2409.08250 第 7–8 节，表 2、表 3。论文滑窗是 7 天、步长 4 天（第 5 节）。
  - 本仓 baseline 按照片张数切窗：`TOPIC_WINDOW_SIZE=7`、`TOPIC_WINDOW_STEP=2`（`mgx/baseline/topic_extractor.py`）。
  - 图谱问答比 baseline 多了边扩展，知识类型是 `pattern` 加图谱滑窗 `baseline`；baseline 只用 `omniquery`（`docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md` 第 5–6 节）。回答提示词全文不超过 150 字（`mgx/ask/answer.py`）。
  - 参与者界面是单盲，知识芯片不可点（`docs/superpowers/specs/2026-11-11-study-session-design.md` 第 4 节）。`rule_outcome` 已与论文规则一致。
- **结论**：能说明现有界面可以直接承担与 OmniQuery 同口径的问答主实验，但自由提问的总分不能单独支撑「多线索联想」这一条；知识质量宜单独抽样打分。不能说明招募规模和每条流水线耗时，也不能在未改代码前把本仓滑窗说成论文里的按天窗口。
- **确定程度**：inferred（方案）；论文数字与代码位置为 verified。
- **请你定**：见 `research/DRAFTS.md` 末尾三项，以及是否采纳整份方案。

## 2026-12-03 — 出题不用配额；机制核对改成可计算指标

- **问题**：没有一个月日记时，题从哪里来才站得住；跨时段联想除了 UPA 之外能预先规定哪些自动指标。
- **做法**：对照 OmniQuery 第 3、7 节里日记和评测各自的用途，以及本仓 `answer_shown` 字段和 `auto_segments`。滑窗单位、图谱臂知识、150 字按用户当条原话记为已决定。更新 `research/DRAFTS.md` 与 `research/STATUS.md`，未写入 `FRAMING.md`。
- **证据**：
  - OmniQuery 日记要求只在有真实意图时记问题，明确不用头脑风暴编题（第 3 节，引用 Brandt 等人 2007、Sohn 等人 2008）。评测 137 题中 28 题来自日记，其余在 45 分钟当场提出；题型由研究者事后编码（第 7.3、8.1 节）。他们并用 Gray 的 20 queries：覆盖一组核心问题，而不是长尾随机（第 2 节，引用 Szalay 2008）。
  - 图谱日志里每张检索照片有 `expanded` 与 `via`（边表、来源照片、权重），引用 id 在 `cited_photo_ids`（`docs/superpowers/specs/2026-11-11-study-session-design.md` 第 5 节；`mgx/ask/graph_retrieve.py`）。时段切分是 `mgx/mining/segments.py` 的 `auto_segments`。
- **结论**：能说明「每类写满 4 题」没有这条文献链的支持；能说明自动指标可以用现有日志加 EXIF 时段来算。不能说明参与者勾选相关照片是否值得加界面，这项仍是提议。不能把 `segment_gain` 单独说成边扩展的效果，因为字段检索本身也会命中不同时段。
- **确定程度**：inferred（出题流程与指标读法）；论文章节与代码字段为 verified。
- **请你定**：是否按 `research/DRAFTS.md` 里「出题方式与机制指标」冻结；相关照片勾选是否进入下一版 spec。

## 2026-12-03 — 定方案前先列表对齐问题与指标

- **问题**：实验方案冻结前，研究问题、指标、收集方法和预期结果是否已经一一对应。
- **做法**：按用户原话把这条记入科研习惯（`profile.md` 与 `~/.cursor/rules/research-experiment.mdc`）。用已经讨论过的问答打分、自动机制量和知识抽评，起草五条研究问题的对照表，写入 `research/DRAFTS.md`。聚合题和知识题分开，避免一个总分同时代表两条贡献。未写入 `PURPOSE.md` / `FRAMING.md`。
- **证据**：用户 2026-12-03 要求在确定实验方案之前先明确目的、指标、对应关系、收集方法和预期结果，并建议用表表达。表中的指标定义沿用同日草稿和 `mgx/study/rubric.py`、`answer_shown` 字段。
- **结论**：能说明当前方案可以用四条研究问题加一张对照表来审，还不能说明表里的预期会被数据支持。相关照片勾选仍不在表内。
- **确定程度**：inferred（对照表）；用户原话与指标来源为 verified。
- **请你定**：这张表是否作为冻结方案前的版本；要增删哪些行。

## 2026-12-03 — 研究问题改为四条，并收紧联想指标

- **问题**：用户给出的四条研究问题下，segment_gain、nonlocal_cited、cues 怎样定义才对应「相关记忆联想」，而不是引用照片碰巧分散在多个时段。
- **做法**：按用户原话改 RQ。对照 `auto_segments` 和问答实际会走的七种边（`mgx/ask/graph_retrieve.py` 的 `_DOMAIN_EDGES`）重写三个指标。更新 `research/DRAFTS.md` 与 `research/STATUS.md`。未写入 `FRAMING.md`。
- **证据**：扩展结果带 `expanded` 与 `via`（边表、`from_photo_id`、权重）。`time_day_edge` 由年月日相似度得到（`mgx/graph/edge_builders.py` 的 `build_time_edges`），不是相邻照片。`auto_segments` 按 EXIF 大间隔切开，短段也留在返回值里；`segment_report` 才丢掉少于 3 张的段。
- **结论**：能说明只把两边引用时段数相减，不能代表边联想。能说明现在的三个定义都要求「引用了扩展照片，且边的两端不在同一时段」。不能说明这个定义会被用户接受，也不能说明它和 UPA 会一起升高。
- **确定程度**：inferred（公式是否对准研究问题）；代码位置为 verified。
- **请你定**：RQ3 这三个公式是否采用。

## 2026-12-03 — RQ3 拆成两边对比指标和图谱自身统计

- **问题**：怎样同时用「两种方法的对比」和「图谱自身的联想统计」回答 RQ3。
- **做法**：读两边检索代码，确认滑窗栏有没有扩展、图谱联想数的上限、人物线索怎样触发。写入 `research/DRAFTS.md`「RQ3 细化」。
- **证据**：`mgx/ask/baseline_retrieve.py` 只有字段检索加交叉选片，无扩展；`mgx/ask/graph_retrieve.py` 的 `SEED_COUNT=5`、`expand_by_edges`、`_DOMAIN_EDGES`、`people_hits`；`mgx/ask/service.py` 的 `photo_limit=8`、`expand_limit=4`；`mgx/ask/plan.py` 每题都有 `main`。
- **结论**：能说明「联想照片数」只适合作图谱自身的描述，两边对比必须用同一公式的结果指标；能说明没有主人的相关判断，就无法区分拉得多和拉得对。能说明人物线索在现有实现中基本不会被激活。不能说明相关判断网格的负担是否可接受，要等试点。
- **确定程度**：代码事实 verified；指标读法 inferred。
- **请你定**：是否加相关判断网格；人物线索如何处理。
- **更正（同日）**：问题里只要提到人，扩展就会沿 `person_edge` 进行（`hits` 里有 `people` 键即可，命中为空也算）。原记「人物边不会被用到」有误，只有问题没提到人时才不用人物边。
- **用户决定**：不加相关判断网格。人物线索：提议从检索到的照片出发，始终沿同一人物关联，已记为方法改动待定。RQ3 指标已按无相关判断改写。

## 2026-12-03 — 定义「联想」并分层

- **问题**：RQ3 里「联想」怎样定义，才既对应人的记忆联想，又能在日志里判定，并能说明滑窗为什么做不到。
- **做法**：以「一条记忆作为线索唤起另一条」为概念依据，按扩展机制写操作定义，再分纯联想 / 补位、被采用、独有、跨窗 / 跨时段四层。删去每题直接 / 联想张数（受上限控制）。写入 `research/DRAFTS.md`。
- **证据**：`mgx/ask/graph_retrieve.py` 中扩展照片 `matched_domains` 固定为 `{}`，`domain_hits` 只存每域计数；`mgx/ask/select.py`；`mgx/baseline/memories.py` 的 `sort_memories` 与 `mgx/baseline/windows.py` 的 `iter_windows` 可精确复原窗口。
- **结论**：能说明除「纯联想 / 补位」外，各层都能由现有日志和 `baseline.db` 算出；「纯联想 / 补位」需要补一处日志。文献依据（Brown & Schopflocher 1998；Mace 等 2010）尚未核对原文。
- **确定程度**：代码事实 verified；定义是否被接受 inferred；文献 unverified。
- **请你定**：联想定义与四层是否采用；是否同意为扩展照片补记直接命中。

## 2026-12-03 — 联想的概念依据与计算定义

- **问题**：用户要求按「一条记忆唤起另一条」定义联想，并说明在我们的计算方法里联想是什么。
- **做法**：核对三篇文献；按 `mgx/ask/graph_retrieve.py` 的 `expand_by_edges` 写出联想分公式；把边类别归到第三章的五类上下文。改写 `research/DRAFTS.md` 的「联想」一节，分层里新增同一经历 / 跨经历。
- **证据**：
  - Brown & Schopflocher 1998，事件线索法；原文表 1：同一人物约 50%、同一地点 43%–52%、同一活动 35%–39%；77% 的配对同簇；同簇配对时间中位差 2 天，不同簇 317 天。来源：https://sites.ualberta.ca/~nrbrown/pubs/BrownSchopflocher1998a.pdf
  - Mace, Clevinger & Martin 2010（doi:10.1080/09658211.2010.514271）与 Mace, Clevinger & Bernas 2013（doi:10.1080/09658211.2012.726359）摘要：概念联想（共享人物、主题）比一般事件联想（同一段延续经历）更常见，更持久，在长链中更易继续唤起同类记忆。
  - Collins & Loftus 1975（doi:10.1037/0033-295X.82.6.407）：激活沿连接扩散、随强度衰减，多源激活在交汇处叠加。
  - 代码：每个 (边表, 种子, 邻居) 取最大权重，再对所有边表和种子求和，排除已选照片，取前 `expand_limit`；阈值地点 0.85，其余 `MGX_ASK_EDGE_MIN_WEIGHT`（默认 0.8）。
- **结论**：能说明联想可以按「种子经共享上下文一步唤起记忆」定义，并且公式与扩散激活的「多源叠加」一致；能说明「跨经历」对应概念联想，这是滑窗机制上难以覆盖的部分。不能说明自动时段等同于心理学里的「一段经历」，它只是近似。Mace 两篇只核对了摘要。
- **确定程度**：文献与代码 verified（Mace 两篇为摘要级）；对应关系 inferred。
- **请你定**：概念—计算对应表与公式写法是否采用；「同一经历 / 跨经历」是否作为 RQ3 的主要分层。

## 2026-12-03 — 写入 framing，起草实验方案

- **问题**：RQ 与指标确认后，参与者从交照片到导出数据怎样走，开收数据前缺什么。
- **做法**：用户确认 RQ 与指标后写入 `research/FRAMING.md`。查单题耗时、现有 `/study` 能力、知识库内容，起草「实验方案」到 `research/DRAFTS.md`。
- **证据**：
  - `outputs/ask_e2e_report.md`：拆解 16–20 秒，检索 1.5–10.4 秒，回答 35–81 秒。
  - `web/study/` 与 `mgx/api/study.py` 没有知识打分页，也没有题目来源字段。
  - run `5ae021a8`：pattern 75 条（contextual 47、stable 16、evolving 12），其中 17 条含「人物#N」；OmniQuery 知识 2508 条，`stage` 全为 `window`。pattern 正文常带统计数字，OmniQuery 正文多以「用户……」开头。
  - 图谱栏检索最多 12 张（8 + 4），滑窗栏 8 张，参与者页的「查看全部检索照片（n）」会显示这个数。
  - progress.json 不记各阶段耗时，一个人的准备时间未知。
- **结论**：能说明问答部分用现有界面加「分两个 session」即可，不改代码；知识打分、纯联想日志、RQ3 计算、隐藏照片数要新做。知识打分的盲法做不严，只能作为限制写明并在访谈里检查。不能说明流水线耗时与 45 分钟内的题数，要等试点。
- **确定程度**：代码与数据事实 verified；流程与时长估计 inferred。
- **请你定**：方案是否采纳；人物边改动；参与者人数与补偿；是否需要伦理审批。

## 2026-12-03 — 实验方案对照代码的实现差距

- **问题**：按定稿方案收数据，现有代码缺什么。
- **做法**：逐项对照 `mgx/ask/`、`mgx/study/`、`mgx/baseline/`、`web/study/` 与 run `5ae021a8` 的数据库；跑离线测试。结果写入 `research/IMPLEMENTATION_GAPS.md`。
- **证据**：335 passed（`MGX_SKIP_EMBEDDING=1`）。未提交改动在 `mgx/baseline/topic_extractor.py` 写死 `config.enable_merge = False`；omniquery 知识 2508 条全为 window。19/75 条 pattern 含工程词。`participant.js:352` 显示检索照片总数。人脸单元有 bbox、无图片地址，也没有裁剪接口。快照不记 `SEED_COUNT`、边阈值、baseline 窗口参数。
- **结论**：能说明问答主流程可以直接用；需要补 8 项开发，以及 4 个阻塞决定（合并开关、人物边、工程词、未提交改动）。合并开关会改变 RQ4 对比是否公平。
- **确定程度**：verified（代码与数据）；优先级排序 inferred。
- **请你定**：D1–D4。

## 2026-12-03 — 去掉访谈

- **用户决定**：会话末尾的访谈去掉，会话约 75 分钟。
- **影响**：RQ3 不再有参与者对联想记忆是否有用的定性补充，只靠日志指标和同题 UPA、UPC。盲法也不再在会话中检查，知识打分与照片数的盲法问题只作为限制写明。
- **核对**：OmniQuery 第 7.3 节写了出声思考和会后简短访谈，第 8.3 节报告了定性反馈。这不改变本次决定，只是写论文时不要说对方没有访谈。来源：https://ar5iv.labs.arxiv.org/html/2409.08250

## 2026-12-03 — 恢复访谈并写大纲

- **用户决定**：加回访谈，要求大纲明确。
- **做法**：在 `research/DRAFTS.md`「实验方案」加「访谈」一节：形式、准备、访谈者守则、8 题大纲（主问题、追问、对应 RQ）、分析方法。会话约 85 分钟。交接清单补了访谈的无代码事项。
- **结论**：访谈给 RQ3 补上参与者本人对联想是否有用的定性证据，Q7 检查盲法。不能替代定量指标；主题分析的出处（Braun & Clarke 2006）尚未核对。
- **确定程度**：inferred（大纲设计）。
- **请你定**：大纲题目与顺序是否采用。

## 2026-12-03 — 方案落盘，加两种离线回放

- **用户要求**：导出打分后要有可交互回放问答界面的 HTML，以及回放看过的 pattern 的 HTML；研究方案落盘；接下来改代码实现实验平台。
- **做法**：写 `research/PURPOSE.md`、`research/EXPERIMENT_PLAN.md`，更新 `FRAMING.md`。`IMPLEMENTATION_GAPS.md` 加 G9、G10，访谈准备改为用回放的参与者版。
- **证据**：现有 `web/study/replay.js` 显示方法名（第 94 行），照片从 `/media/...` 加载（第 88 行），离开本地服务看不到图。
- **结论**：两种回放各做参与者版（单盲，访谈用）和研究者版（分析用），都是离线单文件，内嵌照片。开发前仍要用户定 D1–D4。
- **确定程度**：verified（现有回放行为）；回放设计 inferred。

## 2026-12-03 — D1–D3 决定，盘点未提交改动

- **用户决定**：OmniQuery 知识合并不开；人物边不改；pattern 工程词改提示词，必要时加过滤改写 agent。
- **做法**：`git status` 与 `git diff` 逐文件核对，分组写入 `IMPLEMENTATION_GAPS.md`「未提交改动」。新增 G11（去工程词）、G12（wiki 与代码对齐）。更新 `EXPERIMENT_PLAN.md` 第 14 节与 `FRAMING.md`。
- **证据**：27 个已跟踪文件有改动，另有 2 个未跟踪 spec/plan。图谱滑窗知识的三窗合并也被删除（`mgx/mining/knowledge/baseline.py`）。`.gitignore` 新增 `research`，研究档案目前不进 git。wiki `omniquery-baseline.md` 仍写 `ENABLE_MERGE=true`。
- **结论**：方法相关改动（A1–A3）与已做决定一致，建议保留并分开提交；9 个空白改动建议撤回；`.env.example` 的模型改动和 `.gitignore` 忽略研究档案需要用户确认。
- **确定程度**：verified。
- **请你定**：A4 模型、D `.gitignore` 两组；其余按建议处理是否可以。

## 2026-12-03 — 调度 Grok agent 实现实验平台并验收

- **做法**：分三批派 grok-4.7-xhigh 子 agent：G11/G12、G1–G4、G8 并行；G9、G5 并行；G6、G5 修订与 G10、G7。每批读 diff、跑测试、抽查盲法后再派下一批。
- **验收中改动的决定**：半年代号确定性改写；OmniQuery 抽样加「无时间」层（255/1068 张照片无 EXIF）；RQ3 判定不了一律留空、分母只含可判定条目、来源种子与种子集合取交集；符合分第 3 档恢复用户措辞（agent 曾按旧指令改回）。
- **结论**：G1–G12 完成，全量 449 passed。真实数据端到端（问答日志、重跑挖掘）尚未做，要等试点或用户同意付费调用。
- **确定程度**：verified（测试与 diff）；真实数据行为 unverified。

## 2026-12-03 — 试点：作者练习 session（pilot01，5 题）

- **证据**：`data/study_sessions/pilot01-20261203-165744.jsonl`，run `5ae021a8`（照片 2025-04-27 至 2025-12-02）。
- **结果**：偏好图谱 4/5 题。每题提问到出回答约 5 秒（answer_ms 1.3–2.1 秒），打分 30–137 秒。
- **发现**：
  1. 「6月份我做了些什么」被拆成 time_range 2026-06-01 至 2026-06-30（拆解只知道今天 2026-12-03，不知道相册时间范围），两边都无照片、都答「无法确定」。共用组件的缺陷，会让时间类问题失效。
  2. 联想 4/5 题发生，共 14 张，被引用 1 张（日本题，地点边）。采用率很低，RQ3 风险。
  3. 生成远快于方案估计（原估 1–1.5 分钟/题），45 分钟可能 30 多题，需重新定问答时长或题数。
  4. 「户外活动」题两边都 0 张照片引用，只引用知识。
  5. 图谱滑窗知识（knowledge_type='baseline'）有 128 条标题带 `stable：`、`contextual：` 等前缀；参与者不可见，暂不影响。
- **确定程度**：verified（日志）；原因推断 inferred。

## 2026-12-03 — 日期修复与回答提示词放宽后的真实数据测试

- **做法**：`45253ed`（日期对齐相册）、`87eb7fd`（回答上限 500 字、逐项列举）后，直接调用 `ask()` 在 run `5ae021a8` 上问 5 题（不进 study session）。
- **结果**：「6月份」解析为 2025-06（模型按提示词自行解析，未触发兜底平移）。图谱联想照片被引用 4/4、4/4、4/4、1/4、4/4（练习时 14 张只引用 1 张）。回答字数图谱 410–737，滑窗 262–547。
- **新问题**：滑窗栏常写 `[P102, P110, P111]`，现行解析只认单个编号，日本题正文 8 张只识别 3 张，对滑窗不公平；图谱栏回答照抄知识里的「人物#4、#5…」，参与者看不懂且只出现在图谱栏，暴露来源。已交给 agent 修复。
- **结论**：放宽回答约束后联想记忆开始进入回答，说明此前采用率低主要来自提示词限制，而非检索。
- **确定程度**：verified（单次真实调用）；「主要来自提示词」为 inferred。

## 2026-12-04 — 作者试点结束：回答了什么、还缺什么

- **数据**：只有练习 session（pilot01，5 题，旧回答提示词与日期解析下完成）。情境提示、自由提问、知识打分、访谈未做。另有两轮直接调用 `ask()` 的真实数据测试（各 5 题，新提示词）。
- **已回答的试点问题**：
  - 150 字上限：确实压低完整性与联想采用；已放宽到约 500 字，放宽后图谱联想照片被引用 4/4、3/4、4/4、0/4、4/4。
  - 联想是否发生：旧提示词下 4/5 题发生、采用率 1/12；`analyze_rq3.py` 在真实日志上运行正常，`via` 指向非种子为 0。
  - 生成耗时：约 5 秒/题，远快于原估计；打分 30–137 秒/题。
  - 发现并修复：日期按今年解析（已对齐相册范围）、多编号引用漏识别、回答泄露「人物#N」、照片按引用顺序、回放过大、控制台无回放入口。
- **未回答、留给下一位（非作者）试点**：准备耗时（本 run 早于计时功能）；45 分钟实际题数与是否需要缩短；新提示语能否问出聚合题与知识题；500 字回答的阅读负担；知识打分时长与人物替换可读性；回放在访谈中是否好用；参与者能否分辨两栏；访谈大纲是否顺。
- **确定程度**：verified（日志与脚本输出）；对下一步的判断 inferred。

## 2026-12-03 — 规则：本机数据分析用 Python

- **用户规则**：「本机数据分析使用python」。已写入 `research-assistant/profile.md` 与 `~/.cursor/rules/data-analysis-python.mdc`。
- **影响**：分析计划的敏感性模型从 R `ordinal::clmm` 改为 `statsmodels` 的 `MixedLM`（主）与 `OrderedModel`（稳健性），`EXPERIMENT_PLAN.md` 第 10 节与交接清单 G7 已改，并通知 G7 agent。
- **结果（同日）**：A4 用 pro（本机 `.env` 一致）。按组提交 6 次（`96f79a3`…`68e3f63`），撤回空白改动和 `.gitignore` 的 `research` 一行，研究档案纳入 git。`pytest` 335 passed，工作区干净。

## 2026-12-14 — wxxtest 远程 pilot 日志拉取与描述分析

- **问题**：非作者参与者 wxxtest 做完远程 pilot 后，图谱相对滑窗在 UPA/UPC/规则胜负上的表现如何。
- **做法**：`scripts/pull_study_logs.sh` 拉回 `wxxtest-20261214-145512.jsonl`；导出 `ratings.csv`；探索性单人题型编码；跑 `scripts/analyze_study.py`；另写题级表与 `pilot_summary.md`。
- **证据**：`data/study_sessions/wxxtest-20261214-145512.jsonl`；`data/study_exports/wxxtest_pilot/`（含 `analysis/analysis_report.md`）。提交 15、跳过 1。图谱/滑窗 UPA 均值 3.00/2.40（Δ+0.60），UPC 3.13/2.33（Δ+0.80）；规则胜 9/2/3/1；偏好 10/2/3。UPA≥4 两边都是 6.7%。knowledge 题均 ΔUPA 仅 +0.33，且滑窗规则胜 2 题。
- **结论**：能说明这一人上图谱在完整度与规则胜负领先，准确度整体偏低。不能作跨人推断；题型编码非正式。未做知识打分与 RQ3。
- **确定程度**：verified（导出与脚本数字）；题型分层为 exploratory。


## 2026-12-16 — wxxtest 逐题回答的好坏原因审阅

- **问题**：wxxtest 问了什么；图谱与滑窗回答得好或不好，具体好在哪里、坏在哪里。
- **做法**：逐题对照 16 次提问（15 次计分、1 次跳过）的问题、共享拆解、两边回答、UPA/UPC/偏好、引用照片、知识及扩展边；对关键题回查原始照片描述与检索池。评分没有文字评语，因此原因是对回答和证据的研究者解释。
- **证据**：`data/study_sessions/wxxtest-20261214-145512.jsonl`；`data/study_exports/wxxtest_pilot/item_table.md`。9 道图谱规则胜题中 7 道引用了至少一张扩展照片。元旦题两边 `time_range` 都有 5 个命中，但滑窗前 8 张没有当日照片；图谱从 P977 沿 `time_day_edge` 补入 P199/P281/P374/P731。天堂寨题图谱以扩展照片 P869 补上问题要求的奇石。最近旅游题图谱以扩展照片 P273 找到 10 月六安，滑窗停在 6 月安吉。
- **结论**：相对好的回答主要靠更多且更贴近问题的直接照片证据、较全的活动/类别覆盖，以及在证据不足时保留不确定性。唯一双满分是“游泳 33 次怎么看出”的来源追问，两边都直接引用 P96；其余计分题 UPA 都不超过 3。主要失败是人物误认与无关照片（表情题滑窗引用派大星和遮脸自拍）、把出现场景过度推成参与/偏好/稳定习惯（运动、饮食、男性朋友）、聚合遗漏（吃饭对象、电影）、时间与近期性错误（最近旅游、端午）。端午题共享 plan 错为 2026-06-14 至 16，官方假期为 6 月 19 至 21 日；图谱最终选中 6 月 20 日安吉，滑窗又答成 2024 年，并把实际为 2024-08-24 的 P510 写成 2024-06-20。
- **确定程度**：回答、分数、引用与日期为 verified；评分原因与机制归纳为 inferred。n=1，不能作跨人推断。


## 2026-12-16 — wxxtest 后续优化方案建议（待确认）

- **问题**：怎样针对逐题审阅发现的失败做优化，同时保持两种方法的对照公平。
- **做法**：按共享正确性、任务型回答、图谱机制三层排序；对照 `mgx/ask/select.py` 与 `EXPERIMENT_PLAN.md` 的试点后一次修订、再冻结要求。
- **证据**：端午共享 plan 日期错误；元旦两边都有 5 个日期命中但滑窗最终未选入；`select_photos` 共用交叉选片只按域命中数和主分数排序，没有把 `time_range` 当硬约束。表情、运动、饮食题出现身份误认和过度归纳；知识检索有重复聚餐条目挤占名额。
- **结论**：建议第一轮修共享日期/近期性、明确日期选片、回答证据约束和用户证据资格；第二轮做事件级聚合、知识多样性与覆盖检查；第三轮才评估扩展边噪声和知识挖掘阈值。共享修复可能减少图谱在部分题上的现有优势，但这是公平对照所需。保留 7 张/步长 2、知识合并开关和人物边设定。
- **确定程度**：问题与代码事实 verified；方案效果 unverified，优先级 inferred。
- **请你定**：是否按上述顺序写一个试点后修订 spec，并用 wxxtest 的 16 次提问做回归检查后再冻结。


## 2026-12-16 — Ask 完整候选的分批与并发时延回归

- **问题**：问答检索优化保留全部候选后是否变得过慢；在不减少照片的前提下，批次并发和批大小能把时延降到什么水平。
- **做法**：用同一 `wxxtest` 16 题与 `mydtest` 13 题、历史 plan 和数据库，对比旧 8 张版、完整候选 24 张串行、24 张并发 2、48 张并发 2。指标是每题双栏关键路径 `max(retrieve_ms + answer_ms)` 的 mean/p50/p90/max、分阶段耗时、实际回放墙钟；同时检查照片序列、错误和批次完整性。用户确认后依次运行 29 题全量真实模型复测。
- **证据**：`outputs/ask_regression/baseline-*.jsonl`、`final-*.jsonl`、`parallel2-*.jsonl`、`batch48-*.jsonl`；`outputs/ask_latency_regression.md`；`scripts/analyze_ask_latency.py`。完整单测 531 passed。
- **结果**：旧版关键路径平均 3.55s、p90 5.00s；24 张串行 15.03s、21.62s；24 张并发 2 为 11.57s、18.62s；48 张并发 2 为 8.90s、14.43s。48 张配置实际墙钟（另含查询向量）平均 9.39s、p90 15.35s、最大 24.08s。两种并发配置与串行照片序列完全一致，无错误或批次遗漏。
- **结论**：采用 48 张/批、每栏并发 2，默认可用 `MGX_ASK_ANSWER_BATCH_CONCURRENCY=1` 回退串行。并发主要改善回答阶段，检索均值仍约 0.34–0.36s。完整候选仍比旧 8 张版慢，不能把本轮结果表述为已恢复旧时延；最慢长回答题仍超过 20s。
- **确定程度**：verified（同题真实回放、脚本输出与单测）；对参与者体感的判断未测。


## 2026-12-16 — Qwen / DeepSeek 与单批流水线时延质量对照

- **问题**：在完整候选基础上，回答模型、批大小和混合模型流水线哪一种更接近多数 5–10 秒，同时保持回答质量。
- **做法**：六类代表题以相同 plan、检索证据和 Prompt 对比 Qwen 48、DeepSeek 48、DeepSeek 分批加 Qwen 汇总、Qwen 96；随后用 Qwen 96 和简单 500 字/复杂 1000 字口径跑 29 题全量。指标为关键路径 mean/p50/p90/max、照片序列、批次完整性及关键回答人工审阅。
- **证据**：`outputs/ask_regression/qwen48-current-*`、`ds48-*`、`hybrid48-*`、`qwen96-complex-*`、`qwen96-full-*`；`outputs/ask_latency_regression.md`；`docs/superpowers/specs/2026-12-16-ask-latency-optimization-design.md`。
- **结果**：代表题 Qwen 48 平均/中位 11.66/11.51s，DeepSeek 48 为 9.91/7.18s，混合模型为 8.84/9.63s；Qwen 96 复杂长度口径为 5.90/6.33s，最大 8.62s。全量 Qwen 96 平均 6.52s、p50 5.33s、p90 11.24s、最大 23.95s，58 个结果无错误、无批次遗漏，照片序列与 48 一致。
- **结论**：采用 Qwen 96、每栏并发 2 作为默认；不切换 DeepSeek 默认，也不引入混合模型。DeepSeek 多数题比 Qwen 48 快，但有元话语、排除项冗余、过度质疑和慢响应离群值。Qwen 96 的收益主要来自 57/58 个面板可单次回答、避免汇总调用。最慢 3632 字长答仍需作为长尾披露。
- **确定程度**：verified（同题真实回放、完整性检查、人工抽查与 113 项 Ask 测试）；参与者体感未测。


## 2026-12-18 — yrdtest 远程 pilot 回放与描述分析

- **问题**：拉取 yrdtest pilot 数据，建立可查看的问答回放，并分析两种方法的表现与失败原因。
- **做法**：从远端 `study_sessions` 拉回 `yrd-pilot-20261217-135930.jsonl`（note 为 yrdtest pilot）；导出研究者版离线 HTML，并在浏览器验证题目导航、双栏回答和照片。导出 `ratings.csv`，做探索性题型编码并运行 `scripts/analyze_study.py`；逐题审阅回答、评分、评语、引用与扩展边。
- **证据**：`data/study_sessions/yrd-pilot-20261217-135930.jsonl`；`data/study_exports/yrd-pilot-qa-researcher.html`；`data/study_exports/yrdtest_pilot/`。14 提交、2 跳过（均 unrelated）。图谱/滑窗 UPA 4.07/3.71，UPC 4.14/3.79，UPA≥4 为 71.4%/57.1%；规则胜 8/2/3/1，偏好 8/5/1。回放包含 16 题、1796 张照片，浏览器实际渲染正常，无缺图，约 100 MB。
- **结论**：这一人上图谱在准确度、完整度和规则胜负上领先。8 道图谱胜题中 4 道引用扩展照片，人物边对高频同伴题、物件边对课程题较有帮助；爱好题的主要优势来自直接检索覆盖游戏、电脑 DIY 与篆刻。共同失败是戴贝雷帽女生身份题（两边 2/1）：当天 22 张照片已命中，但文本无帽子属性且无法跨照片确认同一人并关联姓名。时间线题图谱约 11498 字、引用 1678 张，UPC 高但输出过长。疫情题图谱虽 5/5，仍把实际为 2022-04-03 的 P1087–P1091 错写为 2021-11-09。
- **确定程度**：文件、评分、引用、字数和浏览器验证为 verified；除第 1 题有参与者评语外，其余质量原因解释为 inferred。n=1，题型为 exploratory，不作跨人推断；未做 RQ3/RQ4。


## 2026-12-18 — yrdtest 结合原图的 good / bad case 审阅

- **问题**：只读回答和 caption 是否会误判系统能力；代表性好坏案例在原图上究竟说明什么。
- **做法**：对 T1/T3/T4/T7/T8/T10/T15/T16 核对原图、EXIF、VLM cache、人脸 bbox、回答与评分；制作带照片编号的案例对照图。身份题覆盖当天 22 张照片，并标注 P261 的 InsightFace 检测框。
- **证据**：`data/study_exports/yrdtest_pilot/case_review.md` 与 `case_photos/`。T15 原图分别支持游戏、电脑 DIY 和篆刻。T3 的 P1190/P952、P1192/P949 是同一拍立得的重复翻拍。T8 的 P261 清楚显示贝雷帽女生，`objects` 含“鸭舌帽”，但 caption 无帽子，且唯一人脸框在右侧男性；plan `people=[]`。T4 的 P1087–P1091 原图与 EXIF 都是 2022-04-03。
- **结论**：T15 的多类别覆盖是图谱的真实优势，核心证据来自直接检索；T3 的人物边能识别拍立得内人脸，但翻拍不能算作独立社交事件。T7 滑窗以课程和实验原图提供更直接的学习证据。T8 是目标属性、人脸单元和回答证据之间的断链，不是照片未命中；“同人追踪”和“姓名识别”要分开。T1 需要事件去重与统计口径，T10 需要代表证据分层，T4 说明高分仍需日期一致性校验。
- **更正**：前一条“文本无帽子属性”应细化为 caption 无帽子、`objects` 有近似的“鸭舌帽”，但该列表未进入回答证据。
- **确定程度**：原图、EXIF、cache、bbox 与日志为 verified；评分原因和优化启示为 inferred。


## 2026-12-18 — 照片 embedding 去重是否失效

- **问题**：pipeline 开头有照片 embedding 相似度去重，为什么 yrdtest 仍有连拍和拍立得重复翻拍。
- **做法**：追踪 `scan_photos → create_run → ingest_run → build_vision_edge`，对照 OmniQuery / 生产仓 `ImagePreprocessor` 的默认 0.95 阈值与贪心删除逻辑；直接读取 yrdtest 的 1796 个视觉向量，复算案例相似度和全库去重结果。
- **证据**：当前实验仓 `mgx/photo_io/ingest.py:30` 对每张照片计算 embedding，`mgx/graph/edge_builders.py:132` 只用于 `vision_edge`；扫描、manifest 和入库没有相似删图调用。1796 张均有向量、1796 个 SHA-256 均不同。P266/P267=0.97213、P266/P269=0.958293、P268/P269=0.963218；P1190/P952=0.866267、P1192/P949=0.875959。按 0.95 对当前向量复算会删除 99 张（0.97 为 32、0.98 为 9、0.99 为 1）。
- **结论**：当前实验 pipeline 没有接入原预处理的相似删图步骤，不是 embedding 缺失或相似度判断失效。当前 yrdtest 数据也不符合默认 0.95 已执行后的结果；历史上是否用更高阈值做过目录预处理，缺少阈值和删除日志，不能判定。拍立得翻拍低于 0.95，原本就会保留；连拍也有很多低于阈值，因此照片级去重不能替代事件级去重。
- **确定程度**：当前代码、向量与复算 verified；历史目录预处理 unverified。


## 2026-12-18 — 后续 run 接入 0.9 照片近重复去重

- **问题**：将视觉 embedding 去重接入后续 Memory Graph 与 OmniQuery baseline，连拍/近重复每组只让最早保留的代表图进入后续 pipeline。
- **做法**：按批准的 spec 与 plan，在 `ingest_run` 复用现有 embedding 结果，新增贪心去重纯函数；同步过滤 `run.db` 与 manifest，写 `dedup.json` 和 manifest `deduplication` 摘要。TDD 覆盖纯函数、入库、重复入库审计和 baseline 下游。
- **证据**：`mgx/photo_io/dedup.py`、`mgx/photo_io/ingest.py`、`mgx/photo_io/manifest.py`、`tests/test_photo_dedup.py`、`tests/test_ingest_smoke.py`、`tests/test_omniquery_runner.py`；spec `docs/superpowers/specs/2026-12-18-photo-embedding-dedup-design.md`。全量 `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q` 为 542 passed。yrdtest 1796 个既有向量只读复算：1479 保留、317 判重，与独立贪心参考一致。
- **结论**：后续新 run 的两条 pipeline 只会读取各近重复组的代表图。阈值使用 `>=0.9`，只与已保留代表比较；无向量保留，源图不删，已有 run 不迁移。CLI 对旧返回结构缺省 `duplicate_count=0` 保持兼容。
- **确定程度**：代码、测试和只读复算 verified；真实新 run 的模型在线入库未执行。

- **收尾结果（同日）**：复审后提交 `a72c255`（`feat: 入库按 0.9 视觉相似度去重`），仅含本任务 12 个文件；共享文件只提交去重 hunk，其他 agent 改动未纳入。以 `HEAD + 暂存 diff` 的干净快照运行全量测试，532 passed。


## 2026-12-18 — 实验流程保留知识打分，人物命名前置

- **用户决定**：保留独立知识打分、独立符合评分、`knowledge_ratings.csv` 和知识回放；人物命名放进知识打分作为前置要求，不作为独立环节；移除情境提示，其余按已修改表格。
- **做法**：更新 `EXPERIMENT_PLAN.md` 会话表为自由提问 → 休息 → 知识打分（含人物命名）→ 访谈；第 6 节明确先命名后评分，命名只用于显示替换、不回写图谱、不影响问答。删除情境提示文本，保留出题依据。流程约 85 分钟。
- **确定程度**：verified（用户原话与当前文档）。


## 2026-12-18 — 未提交改动全量收尾审阅

- **问题**：整理并提交实验流程修订、baseline 容错与进度、准备页、独立问答部署和既有研究记录。
- **做法**：按主题审阅全部未提交 diff；保留知识打分并将人物命名前置；移除情境提示；检查 baseline 缺字段容错、逐窗口进度、准备状态 API、部署 run 参数和 `.env` 排除。运行全量测试、部署脚本语法检查与真实准备页/API 验收。
- **证据**：`MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q` 为 542 passed；`bash -n scripts/deploy_pilot_remote.sh` 通过；`git diff --check` 通过。真实 `/preparation/9c54f47f-34b0-471d-a8cb-791ee291e895` 返回 `ready`，页面显示 1796 photo_info、2499 knowledge、15 matrices。
- **结论**：改动按 baseline 与准备进度、独立问答部署、实验流程与研究记录三组提交。最终实验流程为自由提问 → 休息 → 知识打分（人物命名前置）→ 访谈。
- **确定程度**：测试、API 和浏览器渲染 verified。


## 2026-12-22 — 三次 pilot 盘点与 RQ4 开放编码讨论

- **问题**：整理 mydtest、wxxtest、yrdtest 三次 pilot，并讨论取消知识符合度打分，改为对「图谱滑窗知识 + pattern」与纯 OmniQuery 知识做开放编码。
- **做法**：核对三份 session 的 `session_created.environment`、导出评分和既有汇总；用 `mgx.study.export.rating_rows` 重算 mydtest 的 13 道提交题。知识开放编码仅形成讨论提案，未改动已确认的 RQ 与指标。
- **证据**：`data/study_sessions/pilot-20261211-021650.jsonl`、`wxxtest-20261214-145512.jsonl`、`yrd-pilot-20261217-135930.jsonl`；后两者的 `data/study_exports/*_pilot/pilot_summary.md`。mydtest 的旧版 session `pilot-20261211-021549` 只有创建事件，不计分。
- **结果**：mydtest（1041 张，13 题）图谱/滑窗 UPA 4.00/3.46、UPC 4.08/3.69，规则胜 7/4/2/0；wxxtest（1000 张，15 题）为 3.00/2.40、3.13/2.33，规则胜 9/2/3/1；yrdtest（1796 张，14 题）为 4.07/3.71、4.14/3.79，规则胜 8/2/3/1。三次合计 42 道有效题、3 道跳过，两边生成失败均为 0。mydtest/wxxtest 使用旧 8 张回答配置，yrdtest 使用完整候选、96 张/批；wxxtest 为 prompt 阶段，其余为 free，不能直接合并作推断。
- **结论**：三次 pilot 都出现图谱均分领先，但样本、题型与系统版本不同，只作流程和案例证据。用户明确知识比较对象应为「图谱滑窗知识 + pattern」对纯 OmniQuery，并将 pattern 的新增 tag 视为知识类型覆盖增量的证据。开放编码可取代知识符合度评分，但只能支持知识类型覆盖与结构差异，不能单独证明回答推理效果或知识正确性。
- **确定程度**：评分、照片数、配置与知识数为 verified；RQ4 的抽样、编码和分析设计为 inferred，待用户确认。
- **请你定**：RQ4 是否改为「pattern 是否在滑窗知识之外带来新增知识类型，以及图谱整体的知识类型覆盖是否更广」；正式编码采用等量抽样还是只做少数 run 的定性内容分析。


## 2026-12-22 — 三次 pilot 对四个 RQ 的探索性回答与知识开放编码

- **问题**：RQ3 能否只依赖日志，不依赖访谈；现有 mydtest、wxxtest、yrdtest 能在多大程度上回答四个 RQ；开放编码能否检验「图谱滑窗知识 + pattern」的知识覆盖。
- **做法**：用 `scripts/analyze_rq3.py` 只读计算三份指定 session 的 45 道题（42 提交、3 跳过），合并探索性单人题型编码；按每种 pilot、每个来源 40 条抽取图谱滑窗、pattern、OmniQuery 共 360 条知识，先做 90 条开发样本开放编码，再逐条编码并做全库候选文本回查。mydtest 使用与 session 一致的 `graph.db.bak-v2-112`。用户反馈后，将「数量与分布」改为个人历史知识类型 `frequency_rhythm`（行为频率与生活节律），并将其余形式标签统一改为用户历史导向。
- **证据**：RQ3 输出 `data/study_exports/pilot_all/rq3/` 与 `rq3_by_pilot.csv`；码本和过程 `research/knowledge_coding/codebook.md`、`procedure.md`；逐条编码与汇总 `data/study_exports/pilot_knowledge_coding/`；校验与汇总脚本 `research/knowledge_coding/analyze_coding.py`（360 样本键与编码一一对应，运行通过）。
- **RQ1 结果**：42 道提交题上，图谱/滑窗 UPA 3.667/3.167（Δ+0.500），UPC 3.762/3.238（Δ+0.524）；UPA≥4 为 47.6%/38.1%，规则胜图/窗/平/双差为 24/8/8/2。三个 pilot 分开看也都是图谱均分更高。
- **RQ2 结果**：直接查找 8 题 ΔUPA/ΔUPC 为 +0.750/+0.875；跨时间聚合 12 题为 +0.583/+0.750；个人知识 21 题为 +0.381/+0.286。现有描述结果不支持「聚合与知识题差值一定更大、直接查找差值更小」的预期，直接查找差值反而最大；题型仅探索性单人编码。
- **RQ3 结果**：39/45 题发生联想；174 张纯联想中 65 张被采用（37.4%），12 张补位中 8 张被采用（66.7%）；24/45 题至少有一张联想独有引用。聚合题引用时段差的中位数为 +1（三个 pilot 分别 +1、+1.5、+1.5），均值 +12.69 被 yrdtest 时间线题的 +138 拉高，去掉该题均值 +2.25。聚合题引用 Jaccard 均值 0.320，直接查找题 0.519（直接题仅 myd/wxx）。提交题中，有联想独有引用 21 题的 ΔUPA/ΔUPC 为 +0.905/+0.905，无独有引用 21 题为 +0.095/+0.143；三个 pilot 分开看方向一致。该关联不是因果证明，也不等同于人工相关性判断，但结合相册主人 UPA/UPC，可在不做访谈的情况下回答系统侧联想是否被采用及是否伴随更好回答。
- **RQ3 数据问题**：yrdtest 有 120 条 via 指向分析定义之外的种子，myd/wxx 为 0。当前问答使用两组 top-5 种子，而分析只取日志非扩展照片前 5 张；因此 yrd 的跨经历/跨窗及相应汇总是初步值。正式冻结前应记录实际扩展种子或统一分析口径。时段覆盖、发生、采用、独有引用不受该种子问题影响。
- **RQ4 结果**：三个 pilot 的 40 对 40 样本中，`frequency_rhythm` 都只出现在 pattern；pattern 的情境行为模式与生活阶段变化条数也更多，但具体经历、经历概括、身份能力和偏好评价主要出现在滑窗知识。全库候选回查发现：myd 图谱滑窗已有「宠物陪伴占比较高」，wxx 两类滑窗已有 B 站学习时长/排名与消费构成，所以频率与节律不是三个 pilot 一致的 pattern 全库独有类型；图谱整体相对 OmniQuery 的该标签新增只在 myd、yrd 候选回查后保留。myd 的社交/健康、yrd 的财务行政等内容新增均在 OmniQuery 全库找到。yrd 的 `life_change` 经 53 条候选审阅暂未找到同义的 OmniQuery 条目，仍需正式人工复核。
- **结论**：现有 pilot 可以分别给出四个 RQ 的探索性结果，不能作正式跨人推断。RQ3 可改成纯日志 + 问答评分设计，不再依赖访谈；RQ4 当前最稳妥的表述是 pattern 增加个人历史组织方式的表达密度，并在部分相册补充频率/节律和阶段变化知识，而不是所有内容主题都更全面。
- **确定程度**：日志、评分、样本编码、候选回查和脚本输出为 verified；编码有效性、机制解释与 RQ 结论为 inferred。开放编码是单编码者、来源可见的探索性草稿，无编码者间信度。
- **请你定**：RQ3 是否正式改成「图谱边扩展能否引入跨时段照片，并伴随更高 UPA/UPC」；RQ4 是否采用 v0.3 的个人历史知识类型码本，以及正式双人编码的抽样量。


## 2026-12-22 — RQ2 题型轴与 RQ4 知识抽象层级

- **问题**：RQ2 的直接查找/跨时间聚合/个人知识三分类是否合理、应如何编码；RQ4 能否体现图谱发现相对更高层、更全面的个人知识。
- **做法**：对照 `EXPERIMENT_PLAN.md` 第 9 节与三次 pilot 的实际问题/标签，检查分类维度。将 v0.3 知识类型按证据整合与抽象程度派生为 L1 具体事实、L2 跨事件概括与稳定特征、L3 行为频率/情境关系、L4 生活阶段变化；每条知识按最高层级归类，计算 L3/L4 条目比例及其内容主题覆盖。
- **证据**：`data/study_exports/pilot_all/codes.csv`；`data/study_exports/pilot_knowledge_coding/abstraction_by_item.csv`、`abstraction_summary.csv`。
- **RQ2 发现**：三类可保留用于主分析，但单维定义混合了证据范围和推理要求。「打得最多的游戏」是跨事件统计，「主要爱好」需要从多次经历抽象偏好；「平时和谁吃饭多」也同时包含聚合与个人知识。建议先独立编码证据范围（单次/多次）和推理要求（查找/描述性聚合/个人抽象），再派生三类，记录混合与次要标签；双编码者分别报告两轴及主标签一致性。
- **RQ4 结果**：pattern 的 L3/L4 比例三人均为 100%。完整图谱 40 条混合样本（20 条滑窗 + 20 条 pattern）的 L3/L4 比例为 myd 65%、wxx 55%、yrd 72.5%，OmniQuery 分别为 10%、20%、12.5%。完整图谱高层知识的内容主题数为 12/14/13，OmniQuery 为 7/10/11。pattern 单独的高层主题数为 12/14/12，图谱滑窗为 8/7/13；因此完整方法是主要比较口径，pattern 单独并非每个相册都比图谱滑窗覆盖更多主题。
- **结论**：RQ4 可以把「高层」操作化为跨事件规律/关系与跨时期变化，把「全面」操作化为这些高层知识覆盖的内容主题数。现有结果支持完整图谱产生更多高层知识且高层主题覆盖更广，同时保留部分具体经历与稳定特征。该结果来自同一码本的探索性派生分析，混合样本中 pattern 占一半是设计性抽样，比例不能直接估计全库占比。
- **确定程度**：分类计算 verified；抽象层级构念、RQ2 两轴方案与理论解释 inferred，待用户确认。
- **请你定**：是否采用 RQ2 两轴编码后派生三类；是否将 RQ4 的高层指标定为 L3/L4 条目比例与高层内容主题覆盖，而非仅比较新增 tag。


## 2026-12-22 — 实验计划与 pilot 数据沉淀到 Google Doc

- **问题**：将讨论确认的正式实验方法与三次 pilot 数据整理为《毕业论文第一部分实验计划》。
- **做法**：正文分两部分：正式实验方法（RQ1–RQ4、参与者、60 分钟会话、RQ2 两轴编码、RQ3 纯日志、RQ4 开放编码与抽象层级、分析和冻结）与 pilot 结果及修订依据。使用独立 `gws` OAuth 将 HTML 转换为 Google Doc，写入指定文件夹；再导出纯文本和 PDF 回读验证。
- **证据**：文档 https://docs.google.com/document/d/1YsyNZK40WJyN_CkYCtRAICqPT2QrM4c1GJN7BJ5dC_M/edit 。Drive 返回 mimeType 为 `application/vnd.google-apps.document`；回读纯文本 334 行，PDF 10 页。抽查首页、RQ/pilot 数据表和末页排版正常，关键数值（42 题、ΔUPA/UPC、RQ3 独有引用差值、RQ4 高层比例与主题覆盖）均在。
- **结论**：文档已创建并验证，目标文件夹中保留这一份正式版本。早期浏览器创建的空白文档不在该文件夹中，无需清理。
- **确定程度**：verified（Drive 创建结果、回读文本、PDF 渲染和文件夹列表）。


## 2026-12-22 — Google Doc 排版修订

- **用户反馈**：字体与其他论文文档不一致，分割线过多。
- **做法**：对照同文件夹《文献调研》和开题报告的排版，将正文改为宋体、标题改为黑体，缩小表格字号与单元格间距，去掉章节横线和提示框竖线，仅保留部分间分页。通过 `gws drive files update` 在原文档 ID 上更新。
- **验证**：重新导出 PDF 共 10 页，抽查首页、pilot 数据页与末页；分割线已移除，表格与标题正常，RQ 和 pilot 关键数值仍在。
- **确定程度**：verified（回读文本与 PDF 渲染）。


## 2026-12-22 — 实验文档内容层级调整

- **用户反馈**：研究方法部分不展开编码本和详细编码方法，只说明如何验证 RQ；pilot 部分可以汇报码本和主要结论。
- **做法**：第一部分压缩为验证设计、指标和分析方法；第二部分新增 RQ2 题型编码本、RQ4 内容主题与抽象层级码本，并保留结果和全库回查。会话末段已改为 Debrief / QA。
- **验证**：Drive 回读确认结构，PDF 缩为 9 页；码本仅出现在 pilot 部分，关键数据和排版正常。
- **确定程度**：verified。


## 2026-12-23 — polan 加入 pilot 与四人数据归档

- **问题**：将 polan 纳入 pilot 名单，并把此前三位 pilot 与 polan 的交互日志、回放和分析所需数据按参与者集中保存。
- **做法**：以 `polan-20261223-112158` 为 polan 主 session（14 题，13 道有效、1 道跳过），另存 `pilot01-20261203-165744` 练习（5 题）；误选 mydtest 的 `polan-20261223-111501` 仅放入排除目录。为 polan、myd、wxx、yrd 分别复制原始 JSONL、生成参与者版和研究者版离线回放，整理评分、题型编码、RQ3 数据、知识开放编码和既有分析，并复制对应 run 的 manifest、run.db、graph.db、baseline.db、Ask 日志、矩阵、报告和缓存。myd 额外保留开放编码指定的 `graph.db.bak-v2-112`。此前三人的合并结果保存在 `_combined_previous/`，未将 polan 重算进去。
- **证据**：归档 `data/study_exports/pilot_participants/`，名单 `research/PARTICIPANTS.md`，说明与各目录 manifest。四种回放（含 polan 练习）题数均通过 JSON 解析验证，照片均内嵌；polan/myd/wxx/yrd 主评分为 14/13/16/16 行；三人的知识样本与编码各 120 行；四个 run 的 run.db、graph.db、baseline.db `quick_check` 均为 ok，rsync 比较无内容差异，myd 指定备份逐字节一致。
- **结论**：四位 pilot 的分析数据已按人集中归档，polan 的正式 session、练习和误选 session 已明确区分。当前实验已取消参与者知识打分，因此归档不要求知识打分 session、`knowledge_ratings.csv` 或知识回放；`knowledge_coding/` 保存的是研究者的知识开放编码，不是参与者评分。
- **确定程度**：文件存在性、回放结构、评分行数、数据库检查与复制一致性 verified。


## 2026-12-23 — 同步实验方案并设计参与者导出最小集

- **问题**：使本地研究约束与招募海报、Google Doc 一致，并定义能支持 RQ1–RQ4 与对话回放的参与者数据导出最小集，排除会后开放编码产物。
- **做法**：对照 `poster/recruitment_poster.html` 与线上文档，修订 `PURPOSE.md`、`FRAMING.md`、`EXPERIMENT_PLAN.md`、`STATUS.md`、`SCREENING_QUESTIONNAIRE.md`，并在 `DRAFTS.md`、`IMPLEMENTATION_GAPS.md` 标注历史方案已废止。线上参与者照片范围也同步为约 1000–2000 张。新建 `research/PARTICIPANT_DATA_ARCHIVE.md`。
- **同步内容**：RQ2 为证据范围 × 推理要求两轴；RQ3 仅保留纯联想采用率、联想独有引用题比例、引用时段覆盖差、有无独有引用时的准确性/完整性差；RQ4 为知识抽象层级分布和主题覆盖；取消参与者知识打分、研究访谈和录音；会话约 60 分钟，末尾 Debrief / QA；招募为约 1000–2000 张、至少三个月。删除固定前 5 种子/最多 4 张扩展和 150 字旧设定。
- **导出设计**：最小集包含原始 session JSONL、ratings、photo_metadata（EXIF/自动时段/滑窗）、未编码 knowledge JSONL、run manifest、分析环境、参与者/研究者离线 HTML、README 与哈希 manifest。明确排除题型/知识编码本、编码标签、抽象层级、分析报告、知识评分、完整数据库、矩阵和原图。
- **证据**：实际 `answer_shown` 含两栏回答、扩展/候选池标记和实际引用；`auto_segments` 可导出；`akb_knowledge` 含原始标题、正文和 `knowledge_json`。线上回读确认两处照片范围均为约 1000–2000 张。
- **结论**：当前最小集可以覆盖所有 RQ 的输入和两种回放，但现有 `scripts/analyze_rq3.py` 直接读数据库，需按规范增加 `photo_metadata.csv` 读取适配，不能声称无数据库时原脚本可原样运行。
- **确定程度**：方案与数据字段 verified；最小集读取适配尚未实现，标为设计待办。


## 2026-12-23 — 定时核对线上实验计划

- **问题**：检查 Google Doc 与本地已确认方案是否一致，若有不一致则最小修改。
- **做法**：读取线上最新 revision，逐项对照 RQ1–RQ4、参与者会话、pilot 图表、单人编码与 L1–L4 quote、Heading 3 和照片范围，并导出文本与 PDF。
- **证据**：线上 RQ2 两轴、RQ3 四项日志指标、RQ4 抽象层级与主题覆盖均符合；无参与者知识打分或访谈；会话约 60 分钟且末尾 Debrief / QA；四个小节均为 HEADING_3；照片范围为约 1000–2000 张、至少三个月；PDF 共 8 页。
- **结论**：线上与已确认方案一致，本次没有写入或覆盖任何内容。
- **确定程度**：verified（线上 JSON、回读文本和 PDF）。


## 2026-12-23 — 参与者结束时自动生成最小导出 ZIP

- **问题**：参与者点击 Ask 结束按钮后，自动生成符合最小集规范的数据压缩包并保存到 data 目录。
- **做法**：新增 `mgx/study/participant_export.py`，从原始 session、run manifest 和只读数据库生成 sessions、ratings、photo_metadata、knowledge、run/analysis 环境、两种回放和 manifest；在 `mgx/api/study.py` 的 participant finish 流程调用，管理员 end 不触发。结束页和 `GET /api/study/participants/<participant_id>/export.zip` 提供下载。
- **验证**：新增导出与结束流程测试；全量 `MGX_SKIP_EMBEDDING=1 conda run -n remiassist pytest tests/ -q` 为 544 passed。真实 `yrd-pilot` 包 144.36 MB，含 1796 条照片元数据、3308 条未编码知识，manifest 哈希全部通过；多 run 的元数据与知识记录全部保留，参与者回放无方法来源和 run_id，研究者回放含扩展信息，ZIP 无数据库、编码本或分析报告。
- **结论**：参与者结束后可自动获得支持 RQ1–RQ4 和回放的压缩包。`analyze_rq3.py` 直接读取最小集 `photo_metadata.csv` 的离线适配尚未实现，已在规范中明确列为后续工作。
- **确定程度**：代码、测试和真实 ZIP 均 verified。


## 2026-12-23 — 四类 pilot 参与者数据导出存档

- **问题**：为 mydtest、wxxtest、yrdtest、polantest 全部生成最小数据导出包，并排除误选 session。
- **做法**：调用 `build_participant_export` 批量生成，随后按四类名字归档。`build_participant_export` 新增 `exclude_session_ids`，polan 排除 `polan-20261223-111501`；额外生成的 pilot01 包已删除。
- **证据**：mydtest 17.05 MB（2 session、2 run、6701 条知识）；wxxtest 10.97 MB（2 session、2632 条）；yrdtest 144.32 MB（1 session、3308 条）；polantest 56.75 MB（112158 与 120949 两个有效 session、3784 条）。四包 manifest 哈希全部通过，误选 111501 未出现。
- **结论**：四类 pilot 数据均已保存到 `data/study_exports/participants/<name>/participant_export.zip`。排除功能的回归测试通过，全量测试 545 passed。
- **确定程度**：verified（ZIP、manifest、session 列表和哈希）。


## 2026-12-23 — pilot 名单记录导出链接

- **做法**：在 `research/PARTICIPANTS.md` 的 pilot 表格中增加「数据链接」列，分别指向 mydtest、wxxtest、yrdtest、polantest 的 `participant_export.zip`。
- **结论**：参与者名单现在可以直接定位四类最小数据导出包。
- **确定程度**：verified。
