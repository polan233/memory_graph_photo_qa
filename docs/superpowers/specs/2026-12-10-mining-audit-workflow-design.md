# 挖掘审计 Workflow 设计（2026-12-10）

## 定位

开发期 QA：由 agent 按固定 workflow 审查某个 run 的 pattern 与高层知识挖掘结果，发现挖掘 pipeline 的问题（漏挖、错挖、prompt 缺陷），供迭代改进。不做论文指标，不做用户端门禁。

**首个对象**：run `9d3c14b7-0fc7-4a81-a559-9265d1df2a45`（mydtest，1041 张照片，52 条 pattern：stable 12 / contextual 28 / evolving 12）。

**执行方式**：不新增仓库代码。agent 在本会话内执行：SQL 直查 `run.db`/`graph.db`（只读），需要看图时通过现成 `mgx` 模块一次性调用 VLM。所有数字只从 SQL 出，不心算；每条 pattern 必有 verdict，漏查标红。

## 与既有决定的对应

| 决定 | 取值 |
| --- | --- |
| 用途 | 开发期 QA |
| 范围 | pattern 为主，发现问题沿 evidence 下追到标签/合并/时段层定位根因 |
| agent 的"眼睛" | 文本为主 + 按需 VLM 抽查（每条 ≤3 张照片，全程 ≤20 次） |
| 形态 | 自动化 workflow，最终出报告给人看 |
| 附加目标 | 诊断「挖掘充分性」：1041 张只出 52 条，是被阈值压住还是确实只有这些 |

## 阶段

### P0 事实快照（SQL）

采集底数，产出显著切片清单（**≥10 张**为显著，约占总库 1%）：

- 照片总数、EXIF 时间跨度
- 自动时段列表（`list_time_segments`）及每段照片数
- 人脸聚类分布（`photo_persons` 口径）
- time/location/event 标签分布（`photo_tags` 口径，合并后规范名）
- objects 聚类（二级种子）
- 交叉网格：location×时段、person×时段等

### P1 准确性（52 条逐条）

抽取 title/summary 中的可核验断言：数字（N 张、占比%）、日期/时段、地点、人物。

- count 精确比对；占比容差 ±0.5pp
- 日期/时段对 EXIF 与时段表
- 地点对标签计数与统一行政区字典口径
- 评级：accurate / 部分准确（warning）/ 错误（error）

### P2 覆盖性

显著切片 × 52 条 pattern 做主题映射，列出未被任何 pattern 覆盖的切片，区分「值得挖」/「可忽略」（琐碎切片）。

### P3 充分性（能不能挖更多）

重放种子闸门，统计每个闸门「进 → 出」计数：

- 一级种子（人脸聚类、三类标签）与二级种子（objects 聚类）总数
- 被 `max_seed_coverage_ratio` 压掉的数量
- 照片群种子配对过滤、Evolving 时段过滤（最少 3 张等）
- 各 source 的产出/种子比（stable 12、contextual 28、evolving 12）

输出：哪个闸门卡产出、松哪个参数、预计多挖的量级。

### P4 合理性（52 条逐条）

- 粒度：过碎（不值一提）/ 过泛（显然事实）
- 重复：多条 pattern 语义重叠
- 推理跳跃：summary 结论是否超出 evidence 与底层数据支持（与 P1 不同：P1 查数字对错，这里查结论是否成立）
- 存疑条目 VLM 抽查：抽该 pattern 涉及的 ≤3 张照片，问 VLM「这张照片是否支持说法 X」，记录 photo_id 与问答原文；全程 ≤20 次调用

### P5 报告

写到 `data/runs/<run_id>/reports/`：

- `audit_report.md`：总览表 → error 详情 → 覆盖缺口 → 充分性调参建议 → 附录（全量 verdict 表）
- `audit.jsonl`：每 pattern 一行 `{pattern_id, title, accuracy, reasonableness, severity, root_cause_layer, notes}`，外加覆盖性与充分性全局记录

严重级：error（事实错误）/ warning（部分不准、粒度问题、推理跳跃）/ info（风格建议）。

## 执行纪律

1. 数字只从 SQL 出；占比统一用 `photos` 表实际总数重算。
2. 每条 pattern 必须有 verdict 行，无法核查的写 `notes: "unverifiable: 原因"`。
3. VLM 抽查记录 photo_id、问题、回答原文。
4. 全程只读数据库与缓存；不修改 `graph.db`、`run.db`。
