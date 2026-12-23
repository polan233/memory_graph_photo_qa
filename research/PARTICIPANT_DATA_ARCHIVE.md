# 参与者数据导出最小集

日期：2026-12-23。状态：与 Google Doc 和招募海报同步的设计稿。

## 1. 目的与边界

每位参与者只导出支持以下工作所必需的数据：

- RQ1：UPA、UPC、规则胜负和失败/跳过分析。
- RQ2：按题型比较 UPA、UPC 和规则胜负；题型标签在后续编码阶段生成。
- RQ3：纯联想采用率、联想独有引用题比例、引用时段覆盖差，以及有无联想独有引用时的准确性、完整性差。
- RQ4：对系统挖掘知识进行后续开放编码，比较知识抽象层级分布和个人知识主题覆盖。
- 参与者版和研究者版对话回放，以及数据完整性核验。

**开放编码、题型编码、抽象层级派生和统计报告属于后续数据处理，不进入参与者导出最小集。** 为支持后续开放编码，必须保留尚未标注的原始知识文本；这与导出编码标签不同。

## 2. 目录结构

```text
<participant_id>/
├── README.md
├── manifest.json
├── sessions/
│   ├── <practice_session_id>.jsonl
│   └── <free_session_id>.jsonl
├── ratings.csv
├── photo_metadata.csv
├── knowledge.jsonl
├── run_manifest.json
├── analysis_environment.json
├── qa_replay_participant.html
└── qa_replay_researcher.html
```

`README.md` 说明字段、阶段、使用方法、隐私限制和校验结果，不包含参与者联系方式。`manifest.json` 记录 schema 版本、run_id、session_id、文件清单、记录数、SHA-256 和导出时间。

## 3. 必需文件

| 文件 | 必需内容 | 支持的用途 |
| --- | --- | --- |
| `sessions/*.jsonl` | 原始、只追加的完整 session 事件，至少含 `session_created`、`question_submitted`、`answer_shown`、`turn_submitted`/`turn_skipped`。保留 `answer_shown` 中两栏回答、照片、实际引用、扩展标记、直接候选池标记、错误、左右分配和模型/检索环境 | RQ1–RQ3 重算、回放重建、盲法与环境核查 |
| `ratings.csv` | 使用现有导出列：session、participant、run、phase、turn、question、query_id、status、skip_reason、left_method、两栏 UPA/UPC、preference、rule_outcome、两栏失败标记、comment、asked_at、submitted_at、rate_ms | RQ1/RQ2 和 RQ3 的质量分层；不另建重复的问题表 |
| `photo_metadata.csv` | `photo_id`、`exif_time`、`auto_segment`、`baseline_window`、`source_order`；无 EXIF 时对应字段留空 | RQ3 的引用时段覆盖和时段相关核验；无需 graph.db/baseline.db |
| `knowledge.jsonl` | 三种来源的完整原始知识：图谱滑窗 `graph_baseline`、`pattern`、OmniQuery。每条含 knowledge_id、knowledge_type、subtype/source、title、summary、原始 `knowledge_json` 和证据照片/时间信息（库中已有则保留） | RQ4 后续开放编码；不含任何人工标签或编码结果 |
| `run_manifest.json` | run_id、照片数、照片 ID 清单、去重信息和输入来源；路径使用相对路径或参与者可理解的别名 | 检查照片覆盖、去重口径和 run 对应关系 |
| `analysis_environment.json` | schema 版本、导出时间、代码 commit、模型、检索参数、baseline 配置、run 知识数量、session 环境快照 | 保证分析与系统版本可追溯 |
| `qa_replay_participant.html` | 单文件、内嵌照片，按当时 A/B 展示问题、回答、评分和跳过原因，可离线打开 | 参与者回放与 debrief |
| `qa_replay_researcher.html` | 单文件、内嵌照片，另含方法名、实际扩展照片、来源边、知识条目和查询拆解，可离线打开 | 研究者分析与错误审阅 |

### `photo_metadata.csv` 字段约定

- `auto_segment` 使用与 `auto_segments` 相同的自动生成结果，不从完整数据库临时重算一个不同版本。
- `baseline_window` 保留 baseline 时间序窗口编号；没有对应窗口时留空。它只用于复核滑窗关系，当前四项 RQ3 指标不依赖该字段。
- `source_order` 保留 baseline 排序后的序号，确保窗口编号可复核。

### `knowledge.jsonl` 字段约定

每行至少包含：

```json
{
  "source": "graph_baseline | pattern | omniquery",
  "knowledge_id": "原数据库 rowid",
  "knowledge_type": "baseline | pattern | omniquery",
  "subtype": "stable | contextual | evolving | window（有则填）",
  "title": "原始标题",
  "summary": "原始正文",
  "knowledge_json": "原数据库完整 JSON 对象"
}
```

不得向该文件加入 `content_tags`、`abstraction_level`、`coder`、`codebook_version` 或任何开放编码结果。

## 4. 最小性说明

- 不另设 `questions.csv`：问题原文、状态和时间已在 `ratings.csv` 与原始日志中。
- 不另存 `ask_log.jsonl`：回答与引用已在 session 的 `answer_shown` 中。
- 不导出原始照片：两种回放已经内嵌所需照片。
- 不导出完整 `run.db`、`graph.db`、`baseline.db`：时段、窗口和知识文本已分别拆成最小输入。
- 不导出向量、检索矩阵、VLM 缓存、模型原始响应或中间流水线产物：当前分析和回放不依赖它们。

## 5. 明确排除的后续处理数据

| 排除内容 | 原因 |
| --- | --- |
| `codes.csv`、题型编码本、第二编码者标签 | RQ2 后续编码产物 |
| `codebook.md`、`coding_all.csv`、抽象层级、独有主题表、编码分歧记录 | RQ4 后续开放编码产物 |
| RQ1–RQ4 分析报告、统计检验表、图表 | 由最小集重新生成，避免把旧结果当原始数据 |
| 知识符合度 session、`knowledge_ratings.csv`、知识回放 | 当前实验已取消参与者知识打分 |
| 完整数据库、向量、检索矩阵、原始照片和 VLM 缓存 | 不属于最小重算与回放需求 |

## 6. 覆盖检查

| 工作 | 最小集中的充分输入 |
| --- | --- |
| RQ1 | `ratings.csv`；失败和跳过原因由原始日志复核 |
| RQ2 | `ratings.csv` 中的问题原文；后续只追加题型标签 |
| RQ3 纯联想采用率 | 原始日志中的扩展标记、直接候选池标记和实际引用 |
| RQ3 联想独有引用题比例 | 图谱实际引用与滑窗本题检索照片集合 |
| RQ3 引用时段覆盖差 | 实际引用 + `photo_metadata.csv` 的 EXIF 与 `auto_segment` |
| RQ3 质量差 | RQ3 判定结果 + `ratings.csv` |
| RQ4 抽象层级与主题覆盖 | `knowledge.jsonl` 中三种来源的未编码全文 |
| 参与者回放 | `qa_replay_participant.html` |
| 研究者回放与错误审阅 | `qa_replay_researcher.html` |
| 版本与完整性 | `analysis_environment.json`、`run_manifest.json`、`manifest.json` |

现有 `scripts/analyze_rq3.py` 直接读取 graph.db 和 baseline.db。要让同一分析流程在最小集上运行，读取端需支持以 `photo_metadata.csv` 替代数据库中的时段和滑窗信息；不能声称缺少这些文件时现有脚本可以原样运行。该适配不改变指标定义。

## 7. 已实现入口（2026-12-23）

- 参与者在 Ask 界面点击「结束实验」后，`POST /api/study/sessions/<sid>/finish` 先追加 `session_ended`，再调用 `mgx.study.participant_export.build_participant_export` 生成 ZIP。
- 保存路径：`data/study_exports/participants/<participant_id>/participant_export.zip`。同一参与者多个 run 的派生文件均带 `run_id`，导出时只读打开数据库生成最小输入。
- 下载路由：`GET /api/study/participants/<participant_id>/export.zip`，结束页显示下载链接。管理员通过 `/end` 结束时不自动生成。
- 实现与单测：`mgx/study/participant_export.py`、`tests/test_participant_export.py`、`tests/test_study_api.py`。全量测试为 544 passed。
- 真实 `yrd-pilot` 导出已验证：144.36 MB、1796 条照片元数据、3308 条未编码知识（graph_baseline 733、pattern 76、omniquery 2499），manifest 哈希全部通过，回放包含练习，参与者版不含方法名或 run_id，ZIP 内无数据库或开放编码产物；多 run 的元数据与知识记录全部保留，manifest 含 participant、session_ids 和 exported_at。
- `photo_metadata.csv` 已在导出时生成，因此最小集不携带数据库；离线分析读取适配仍是后续工作，未在本实现中完成。

## 7. 验收规则

1. **日志完整**：session fold 无错误；`answer_shown.query_id` 与提交/跳过记录一致，practice/free 阶段明确。
2. **评分一致**：`ratings.csv` 的提交数、跳过数与原始日志一致；练习不进入正式统计。
3. **RQ3 可重算**：不打开任何数据库，仅凭 session 和 `photo_metadata.csv` 重算四项 RQ3 指标。
4. **RQ4 可编码**：三种来源的知识记录数和数据库一致，标题/正文无截断，且没有开放编码字段。
5. **回放可用**：两个 HTML 离线打开均有全部预期题目和内嵌照片；参与者版不含方法名、run_id 或来源字段。
6. **版本可追溯**：`analysis_environment.json` 的 commit、模型和检索参数与 session 一致，正式 session 要求 `git_dirty=false`。
7. **文件可信**：`manifest.json` 中的文件数、记录数和 SHA-256 全部通过校验。
