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

## 2026-12-03 — 规则：本机数据分析用 Python

- **用户规则**：「本机数据分析使用python」。已写入 `research-assistant/profile.md` 与 `~/.cursor/rules/data-analysis-python.mdc`。
- **影响**：分析计划的敏感性模型从 R `ordinal::clmm` 改为 `statsmodels` 的 `MixedLM`（主）与 `OrderedModel`（稳健性），`EXPERIMENT_PLAN.md` 第 10 节与交接清单 G7 已改，并通知 G7 agent。
- **结果（同日）**：A4 用 pro（本机 `.env` 一致）。按组提交 6 次（`96f79a3`…`68e3f63`），撤回空白改动和 `.gitignore` 的 `research` 一行，研究档案纳入 git。`pytest` 335 passed，工作区干净。
