# 对照对话与打分

问答流程已实现（`mgx/ask/`，规格 `docs/superpowers/specs/2026-10-16-photo-qa-chatbot-design.md`）。参与者单盲打分已实现（`mgx/study/`，规格 `docs/superpowers/specs/2026-11-11-study-session-design.md`）。知识打分已实现（规格 `docs/superpowers/specs/2026-12-03-knowledge-rating-design.md`）。检索指标尚未实现。

## Purpose

用 memory graph 和 OmniQuery baseline 两种方法，对同一批个人照片做记忆提取和知识挖掘，再接到问答里比较效果。问答流程见 [照片问答](photo-qa.md)。还没做的是同一批问题上的检索指标。

## 已经有的

| 步骤 | memory graph | OmniQuery baseline |
| --- | --- | --- |
| 信息提取 | EXIF、高德、人脸、四次 VLM（`cache/vlm/`），写入 `run.db` 与 `graph.db` 节点 | 不调用模型，读图谱的 `cache/vlm/` 和 `run.db`，写入 `baseline.db` 的 `photo_info` |
| 图谱构建 | 节点与边 | 无 |
| 知识挖掘 | 标签、巩固、三阶段 pattern、滑窗知识，`knowledge_type` 为 `pattern` 或 `baseline` | 滑窗 composite 与 semantic knowledge，`knowledge_type='omniquery'` |
| 检索 | `mgx/ask/graph_retrieve.py`（字段域 + 交叉选片 + 边扩展 + pattern/图谱滑窗知识） | `mgx/ask/baseline_retrieve.py`（photo_info 字段域 + 交叉选片 + omniquery 知识） |

图谱证据的每张照片带 `in_pool`：是否在交叉选片候选池里，即被 `main` 命中，或被至少两个其他域命中（`mgx/retrieve/nl.py` 的 `cross_select_pool`）。扩展照片的 `matched_domains` 与选中照片同一口径。`in_pool` 为 false 的扩展照片是纯联想，true 是没排进名额的补位。滑窗检索没有边扩展，不加 `in_pool`。这两个字段不进参与者接口；`ask_log.jsonl` 仍只记 `photo_id` 与 `expanded`。

Web Ask 页签左右两栏，`POST /api/runs/<run_id>/ask`，每次提问追加 `data/runs/<run_id>/ask_log.jsonl`。`ask()` 可传入 `slots` 指定左右；不传时由 `mgx/ask/log.py` 的 `assign_slots` 决定（固定左图谱右 baseline）。检索向量在 `graph.db` 的 `context_text_units`（新增 `environment`、`ocr`）与 `knowledge_embeddings`、`baseline.db` 的 `photo_field_embeddings` 与 `knowledge_embeddings`，大 run 先跑 `scripts/build_ask_index.py`。

现有 Flask 页有 Select、Pipeline、Intermediates、Graph、Knowledge、Retrieve、Ask。Retrieve 不生成对话。

## 参与者实验

研究者为参与者跑完流水线、OmniQuery baseline 和问答索引后，在 `/study/admin` 选 run、填参与者编号，并选择阶段（`practice` 练习、`prompt` 情境提示、`free` 自由提问）建 session，打开参与者页 `/study/s/<session_id>` 交给参与者。`phase` 写在 `session_created` 里，折进 state；旧日志没有该字段时为 null。`ratings.csv` 在 `run_id` 之后有 `phase` 列。参与者接口不返回 `phase`。

- 参与者自由提问。每题两份回答标为「回答 A」「回答 B」，方法名隐藏。左右每两题一组相反，组序由 session 的 `seed` 决定（`mgx/study/assign.py`）
- 每份回答打 UPA（准确度，论文原刻度）和 UPC（完整性，只看该说的有没有说全），再选「A 更好 / 差不多 / B 更好」。可跳过一题并注明原因
- 参与者接口不返回方法名，两栏照片的时间地点都取 `run.db`。展开按钮写「查看全部检索照片」，不显示每栏张数
- 日志 `data/study_sessions/<session_id>.jsonl` 只追加，状态、导出、回放都从它算出。`answer_shown` 记下两种方法的完整回答、prompt、模型原始输出、全部照片和知识，以及参与者实际看到的两栏。`environment.retrieval` 另记 `seed_count`、两边的 `domain_limit`、`address_edge_min_weight` 和生效的 `edge_min_weight`（`MGX_ASK_EDGE_MIN_WEIGHT`）。`environment.baseline_meta` 读 `baseline.db` 的单行建库配置（窗口、步长、实际生效的 `enable_merge`、合并窗口、文本模型、建库时间、照片数）；库里没有这张表时为 null
- 导出：每个 session 的 `log.jsonl`、`ratings.csv`，或 `/api/study/export.zip`。`rule_outcome` 按 OmniQuery 论文：两边 UPA 都 ≤2 为 `both_bad`，否则比 UPA，再比 UPC
- 回放 `/study/replay/<session_id>` 逐事件单步查看；也可拖入导出的 jsonl

问答回放可以另导出成一个离线 HTML，供访谈时打开，不依赖本机服务。命令是 `python scripts/export_study_replay.py --participant <participant_id> --mode participant|researcher`，默认写到 `data/study_exports/<participant_id>-qa-<mode>.html`（该目录不进 git）。同一参与者的情境提示和自由提问按阶段列在左侧；练习 session 默认不导出，加上 `--include-practice` 才包含。控制台 `/study/admin` 最下方的「离线回放」也可以下载，不必写这个目录：`GET /api/study/participants/<participant_id>/replay/qa?mode=participant|researcher&include_practice=0|1`，文件名与命令行默认相同。问答默认不含练习，页面上有「含练习」勾选。参与者编号从问答 session 和知识 session 汇总。人不存在时 404「参与者不存在」；去掉练习后没有题时 404「没有可导出的场次」；`mode` 非法 400。文件内嵌缩略图（长边 200，质量 55）。至少在一栏被引用的照片另有大图（长边 720，质量 60）；未被引用的只有缩略图，点开时用缩略图显示。文件里还有 marked、DOMPurify 和页面样式。照片文件与媒体路由一样：`jpeg_path` 非空就用它，否则用 `path`。参与者版只重现当时看到的两栏、打分和跳过原因。研究者版在每栏旁标出方法，并标出联想照片的 `via` 和 `in_pool`、知识条目和拆解。规格见 `docs/superpowers/specs/2026-12-03-qa-replay-html-design.md`。

RQ3 的对比指标和图谱联想统计用离线脚本计算，不进问答。`python scripts/analyze_rq3.py` 读 `data/study_sessions/`，并只读各 run 的 `graph.db` 与 `baseline.db`。默认跳过练习 session，写出 `data/study_exports/rq3_questions.csv` 与 `rq3_associations.csv`（该目录不进 git）。`--participant` 可重复，`--include-practice` 纳入练习，`--codes` 合并题型编码（多位编码者时优先空的 `coder`，否则取文件中的第一条），`--out-dir` 改输出目录。定义见 `docs/superpowers/specs/2026-12-03-rq3-metrics-design.md`。

## 知识打分

问答结束后，研究者在 `/study/admin` 对同一 run、同一参与者建知识打分，打开 `/study/k/<session_id>`。日志在 `data/knowledge_sessions/<session_id>.jsonl`，不进问答的 `study_sessions`，所以问答的列表、fold、回放和 `ratings.csv` 不会读到它。若同一秒的 id 已被问答 session 占用，知识场顺延到下一秒。

每人 12 条 pattern（`stable` / `contextual` / `evolving` 尽量各 4 条，不足时按这个顺序用剩余补）和 12 条 OmniQuery 知识。滑窗知识分成五层：有 EXIF 时间的按中位时间名次四等分，没有时间的单独一层；12 个名额按各层条数用最大余数法分配。该参与者在这个 run 上任何问答 session 里被引用过的知识不抽。抽样 seed 和结果写在 `session_created`（`sampler` 为 `v2`）。

知识回放是离线单文件：`python scripts/export_study_replay.py --participant <id> --mode participant|researcher --kind knowledge`，默认写到 `data/study_exports/<id>-knowledge-<mode>.html`。同一张「离线回放」卡片里的「知识回放」按钮走 `GET /api/study/participants/<participant_id>/replay/knowledge?mode=participant|researcher`，文件名与命令行默认相同。按出示顺序列出替换后的句子、分数和用时，并把裁剪后的人脸压到长边 200 后嵌进文件。参与者版不显示来源；研究者版另外显示来源、类型、时间层、知识 id、原文和各来源平均分。规格见 `docs/superpowers/specs/2026-12-03-knowledge-replay-html-design.md`。

pattern 正文里的「人物#N」、顿号简写「、#N」和「至 #N」会对应到人脸聚类。每个聚类最多 4 张代表人脸，经 `GET /media/<run_id>/face/<unit_id>` 按检测时的 JPEG 像素框外扩后裁出。参与者能认的就填称呼，留空则整段里写成「某位常出现的人」；同一段里有两个及以上没起称呼的人时，按出现顺序加（甲）（乙）。称呼不写回图谱。

24 条打乱后逐条打「符合」1–5。刻度在 `mgx/study/rubric.py` 的 `fit`。参与者接口和页面脚本不出现方法名、来源和知识 id，只用出示序号。导出 `knowledge_ratings.csv`，并放进 `/api/study/export.zip`。

## 还要做的

1. 用同一批问题和照片比较检索性能。指标在开做前写进 spec，不要先造界面再补定义。

## 先不要做

- 不要把 Personalized Memory Agent 的 RemiMate 对话页面搬进本仓当作评测界面。
- 不要为了评测去改地点边的层级权重，那是另一件事。
- 不要在没有 spec 时新增对话路由或打分表。
